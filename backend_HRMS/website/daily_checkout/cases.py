"""Company rules and independent review of loan changes."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO

from flask import jsonify, request, send_file
from sqlalchemy.orm.exc import StaleDataError

from .. import company_settings, db
from ..datetime_utils import utc_now, isoformat_api
from ..models.daily_checkout import DailyCheckoutRequest, DailyUnitHold
from ..models.loan_case import LoanCase
from ..models.it_models import ITAssetUnit
from ..models.seperation import Resignation
from ..notification_service import record_notification
from ..tenant_context import current_admin, get_current_tenant_id, tenant_admin_query
from ..itam.tenancy import it_get
from . import service as svc
from .service import DailyCheckoutError as Error

DEFAULTS = dict(max_days=30, max_open=0, extensions=True, extension_days=7, max_extensions=2,
                purpose_required=False, evidence_required=False)
LIMITS = dict(max_days=(1,30), max_open=(0,100), extension_days=(1,30), max_extensions=(1,10))
OPEN = ("pending","investigating","finance")
INCIDENTS = ("lost","stolen","damage","fault","dispute")


def policy(tenant=None):
    saved = company_settings.stored_settings("asset_loans", tenant or get_current_tenant_id()) or {}
    return {**DEFAULTS, **saved}


def save_policy(data, actor):
    if not isinstance(data, dict) or set(data) != set(DEFAULTS):
        raise Error("Submit all loan settings.")
    for key, value in data.items():
        if key in LIMITS:
            low, high = LIMITS[key]
            if type(value) is not int or not low <= value <= high:
                raise Error(f"Enter {low} to {high} for {key.replace('_',' ')}.")
        elif type(value) is not bool:
            raise Error("Choose a valid policy option.")
    company_settings.save_settings("asset_loans", get_current_tenant_id(), data, admin_id=actor.id)


def lock_employee(uid):
    from ..models.Admin_models import Admin
    return db.session.query(Admin).filter_by(id=uid).with_for_update().one()


def exit_date(uid):
    last = Resignation.query.filter_by(admin_id=uid).order_by(Resignation.id.desc()).first()
    return last.resignation_date if last and last.status.lower() in ("approved","completed") else None


def eligible(uid, due, *, issuing=False):
    person = lock_employee(uid)
    end = exit_date(uid)
    if person.is_exited or person.is_active is False or (end and issuing):
        raise Error("New loans are unavailable during approved separation or after exit.",409)
    for day in (end, person.exit_date):
        if day and (due + timedelta(hours=5, minutes=30)).date() > day:
            raise Error("The due date exceeds the employee's last working day.",409)


def check_new(admin, due, notes):
    eligible(admin.id, due, issuing=True)
    rules = policy()
    if due > utc_now()+timedelta(days=rules["max_days"]):
        raise Error("Return date exceeds the company loan period.")
    if rules["purpose_required"] and not notes:
        raise Error("Enter the business purpose of the loan.")
    if rules["max_open"] and DailyCheckoutRequest.query.filter_by(requester_admin_id=admin.id).filter(
            DailyCheckoutRequest.status.in_(tuple(svc.OPEN_STATUSES))).count() >= rules["max_open"]:
        raise Error("The maximum number of open loans has been reached.",409)


def clearance(uid, *, lock=False):
    if lock:
        lock_employee(uid)
    rows = DailyCheckoutRequest.query.filter_by(requester_admin_id=uid).all()
    if not rows:
        return []
    ids = [r.id for r in rows]
    holds = DailyUnitHold.query.filter(DailyUnitHold.request_id.in_(ids)).all()
    pending = LoanCase.query.filter(LoanCase.request_id.in_(ids), LoanCase.kind != "extension",
                                    LoanCase.status.in_(OPEN)).all()
    result = []
    for r in rows:
        units = [h.asset_unit_id for h in holds if h.request_id == r.id]
        cases = [c.kind for c in pending if c.request_id == r.id]
        if units or cases or r.status in ("assigned","overdue","return_requested"):
            result.append(dict(id=r.id, code=r.request_code, units=units, incidents=cases,
                               status=r.status, due=isoformat_api(r.expected_return_at)))
    return result


def block_message(items):
    return "Resolve outstanding loan assets or incidents first. " + ", ".join(x["code"] for x in items)


def notify_owner(row, title, event):
    record_notification(row.requester_admin_id, "daily_checkout", title, row.request_code,
                        row.id, event=event, entity_type="loan_borrower")


def cancel_extensions(row, reason):
    for case in row.cases:
        if case.kind == "extension" and case.status=="pending":
            change(case,"cancelled",None,reason)
            notify_owner(row,"Loan extension cancelled",f"cancel_extension_{case.id}")


def separation(uid, actor):
    lock_employee(uid)
    for row in DailyCheckoutRequest.query.filter_by(requester_admin_id=uid).filter(
            DailyCheckoutRequest.status.in_(tuple(svc.OPEN_STATUSES))).with_for_update().all():
        cancel_extensions(row,"Approved separation")
        if row.status in ("requested","approved"):
            prior = row.status
            row.status, row.cancelled_reason = "cancelled","Approved separation"
            svc._release_employee_hold(row)
            svc._resolve_loan_reminders(row.id,"requested")
            svc._add_event(row.id,"CANCELLED_ON_EXIT",actor=actor,role="system",
                           from_status=prior,to_status="cancelled")
            notify_owner(row,"Unissued loan cancelled for separation","exit_cancel")
        else:
            svc.notify_it_staff("Exit clearance requires loan return",row.request_code,row.id,event="exit_return")
            notify_owner(row,"Return loan devices before exit","exit_return_owner")


def serialize(case):
    return dict(id=case.id, kind=case.kind, unit_id=case.unit_id, status=case.status, version=case.version,
                reason=case.reason, created_at=isoformat_api(case.created_at), history=case.history,
                requested_due=isoformat_api(case.requested_due), prior_due=isoformat_api(case.prior_due),
                recovery=str(case.recovery) if case.recovery is not None else None, evidence=case.has_evidence)


def change(case, status, actor, reason):
    case.status = status
    case.history = [*case.history, dict(status=status, actor=actor.id if actor else None,
                    reason=reason, at=isoformat_api(utc_now()))]
    svc._add_event(case.request_id,"LOAN_CASE_"+status.upper(),actor=actor,
                   role=actor.emp_type if actor else "system",payload=dict(case_id=case.id,kind=case.kind))


def evidence_bytes(file):
    if not file:
        return None
    from PIL import Image
    try:
        raw = file.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:
            raise ValueError
        with Image.open(BytesIO(raw)) as source:
            if source.format not in ("PNG","JPEG") or source.width*source.height>10000000:
                raise ValueError
            source.thumbnail((1800,1800))
            out=BytesIO()
            source.convert("RGB").save(out,"JPEG",quality=85)
            return out.getvalue()
    except (ValueError,OSError,Image.DecompressionBombError) as exc:
        raise Error("Attach a valid PNG or JPEG up to 2 MB.") from exc


def check_extension(row, due):
    rules=policy()
    eligible(row.requester_admin_id,due)
    if row.status!="assigned" or row.expected_return_at<=utc_now() or not rules["extensions"]:
        raise Error("Only active loans before their due time may be extended.",409)
    if not row.assignment or not any(doc.doc_type=="acceptance" for doc in row.documents):
        raise Error("Acknowledge the loan first.",409)
    if any(c.kind!="extension" and c.status in OPEN for c in row.cases):
        raise Error("Resolve open incidents first.",409)
    if sum(c.kind=="extension" and c.status=="approved" for c in row.cases)>=rules["max_extensions"]:
        raise Error("Extension limit reached.",409)
    if not row.expected_return_at < due <= row.expected_return_at+timedelta(days=rules["extension_days"]):
        raise Error(f"Choose a later time within {rules['extension_days']} days of the current deadline.")


def confirm_extension(case, actor):
    from reportlab.pdfgen.canvas import Canvas
    row=case.loan
    check_extension(row,case.requested_due)
    if case.prior_due != row.expected_return_at:
        raise Error("The due date has changed.",409)
    units = DailyUnitHold.query.filter_by(request_id=row.id).all()
    if not units:
        raise Error("No outstanding units.",409)
    row.expected_return_at=row.assignment.expected_return_at=case.requested_due
    out=BytesIO()
    pdf=Canvas(out)
    pdf.setFont("Helvetica-Bold",16)
    pdf.drawString(45,790,"Loan extension confirmation")
    import textwrap
    y=750
    for line in [row.request_code, f"Borrower: {row.requester_name_snapshot} ({row.requester_emp_id_snapshot})",
                 "Outstanding unit IDs: "+", ".join(str(h.asset_unit_id) for h in units),
                 "Previous deadline: "+isoformat_api(case.prior_due), "New deadline: "+isoformat_api(case.requested_due),
                 "Approved by: "+(actor.first_name or str(actor.id))+" · "+isoformat_api(utc_now()),"Reason: "+case.reason]:
        for part in textwrap.wrap(line,80):
            if y<60:
                pdf.showPage()
                y=780
            pdf.setFont("Helvetica",11)
            pdf.drawString(45,y,part)
            y-=18
    pdf.save()
    case.confirmation=out.getvalue()


def open_case(row,actor,data,reason,staff):
    kind=data.get("kind")
    if not isinstance(kind, str):
        raise Error("Choose a valid case type.")
    if row.status not in ("assigned","overdue","return_requested"):
        raise Error("Only outstanding loans can be changed.",409)
    own=actor.id==row.requester_admin_id
    if not own and (not staff or kind=="extension"):
        raise Error("Only the borrower may request an extension.",403)
    case=LoanCase(request_id=row.id,tenant_id=get_current_tenant_id(),kind=kind,opened_by=actor.id,
                  reason=reason,history=[],status="pending")
    if kind=="extension":
        if any(c.kind=="extension" and c.status=="pending" for c in row.cases):
            raise Error("An extension is already pending.",409)
        due=svc.parse_expected_return_at(data.get("due"), extension=True)
        if not due:
            raise Error("Enter a new deadline.")
        check_extension(row,due)
        case.prior_due,case.requested_due=row.expected_return_at,due
    elif kind in INCIDENTS:
        try:
            uid=int(data.get("unit_id"))
        except (TypeError,ValueError):
            raise Error("Select an outstanding unit.")
        if not DailyUnitHold.query.filter_by(request_id=row.id,asset_unit_id=uid).first():
            raise Error("This device is no longer outstanding.",409)
        if any(c.unit_id==uid and c.status in OPEN for c in row.cases):
            raise Error("An investigation is already open for that device.",409)
        case.unit_id=uid
        case.evidence=evidence_bytes(request.files.get("evidence"))
        case.has_evidence=bool(case.evidence)
        if policy()["evidence_required"] and not case.has_evidence:
            raise Error("This company requires a photo for incidents.")
        cancel_extensions(row,"Incident reported")
    else:
        raise Error("Choose a valid case type.")
    db.session.add(case)
    db.session.flush()
    change(case,"pending",actor,reason)
    svc.notify_it_staff("Loan "+kind+" reported",row.request_code,row.id,event=f"case_{case.id}")
    if not own:
        notify_owner(row,"Officer reported a loan incident",f"reported_{case.id}")
    return case


def write_off(case,actor,reason,confirmed):
    from ..it import _recalc_inventory_counts
    from ..itam.lifecycle_service import apply_unit_lifecycle
    row=case.loan
    hold=DailyUnitHold.query.filter_by(request_id=row.id,asset_unit_id=case.unit_id).with_for_update().first()
    unit=it_get(ITAssetUnit,case.unit_id,for_update=True)
    if not hold or not unit or unit.status!="daily_out":
        raise Error("Review actual custody before recording a loss.",409)
    unit.status="retired"
    unit.is_daily_pool=False
    apply_unit_lifecycle(unit,lifecycle_status="Lost",custody_type="NONE",
                         actor_admin_id=actor.id,dual_write_legacy=False)
    db.session.delete(hold)
    db.session.flush()
    _recalc_inventory_counts(unit.inventory_item_id)
    details=dict(row.assignment.fulfillment_json or {})
    inspections=dict(details.get("inspections",{}))
    inspections[str(unit.id)]=dict(condition="written_off",received_by=actor.id,
                                  received_at=isoformat_api(utc_now()),remarks=reason)
    details["inspections"]=inspections
    row.assignment.fulfillment_json=details
    if not DailyUnitHold.query.filter_by(request_id=row.id).first():
        if details.get("accessories"):
            if not confirmed:
                raise Error("Confirm all accessories have been accounted for.")
            details["accessories_accounted_for"] = True
            row.assignment.fulfillment_json = dict(details)
        row.status="closed_loss"
        svc._resolve_loan_reminders(row.id,"requested","overdue","return_requested","exit_return")
    change(case,"written_off",actor,reason)


def decide(case,actor,action,reason,data,finance):
    row=case.loan
    if actor.id==row.requester_admin_id:
        if action=="respond" and case.kind in INCIDENTS and case.status in OPEN and not finance:
            change(case,"investigating",actor,reason)
            svc.notify_it_staff("Borrower responded",row.request_code,row.id,event=f"respond_{case.id}_{case.version}")
            return
        raise Error("You cannot decide your own loan.",403)
    if finance:
        if case.status!="finance" or actor.id in (case.proposed_by,case.opened_by):
            raise Error("An independent Finance reviewer is required.",409)
        if action=="decline":
            change(case,"investigating",actor,reason)
        elif action=="authorize":
            if case.kind in ("lost","stolen"):
                write_off(case,actor,reason,data.get("accessories_confirmed") == "yes")
            else:
                change(case,"reviewed",actor,reason)
        else:
            raise Error("Choose a Finance decision.")
        svc.notify_it_staff("Finance reviewed loan case",row.request_code,row.id,event=f"finance_{case.id}_{case.version}")
    elif case.kind=="extension" and case.status=="pending" and action in ("approve","reject"):
        from ..plan_features import can_access_it_panel
        from ..module_access import operation_allowed
        if not can_access_it_panel() or not operation_allowed("it",protected=True):
            raise Error("IT approval is required for extensions.",403)
        if action=="approve":
            confirm_extension(case,actor)
        change(case,"approved" if action=="approve" else "rejected",actor,reason)
    elif case.kind in INCIDENTS and case.status in ("pending","investigating"):
        if action=="investigate":
            change(case,"investigating",actor,reason)
        elif action=="resolve":
            change(case,"resolved",actor,reason)
        elif action=="propose" and case.status=="investigating":
            try:
                amount=Decimal(str(data.get("amount")))
                if not amount.is_finite() or not 0<=amount<=999999999 or amount!=amount.quantize(Decimal(".01")):
                    raise InvalidOperation
            except InvalidOperation:
                raise Error("Enter a valid assessed amount with up to two decimal places.")
            held=DailyUnitHold.query.filter_by(request_id=row.id,asset_unit_id=case.unit_id).first()
            if bool(held)!=(case.kind in ("lost","stolen")):
                raise Error("Verify physical receipt or resolve the recovered device first.",409)
            case.recovery=amount
            case.proposed_by=actor.id
            change(case,"finance",actor,reason)
            from ..plan_features import is_finance_department
            for person in tenant_admin_query().filter_by(is_active=True).all():
                if is_finance_department(person.emp_type):
                    record_notification(person.id,"daily_checkout","Review asset loan recovery",row.request_code,
                                        case.id,event=f"proposal_{case.version}",entity_type="loan_finance")
        else:
            raise Error("Start the investigation before proposing recovery.",409)
    else:
        raise Error("This decision is no longer available.",409)
    notify_owner(row,"Loan "+case.kind+" · "+case.status,f"decision_{case.id}_{case.version}")


def finance_review_page(cases, actor):
    from sqlalchemy.orm import contains_eager
    from ..tenant_context import tenant_admin_ids

    page = max(1, request.args.get("page", 1, type=int))
    selected = request.args.get("case", type=int)
    group = request.args.get("group", "all")
    photo = request.args.get("photo", "")
    search = request.args.get("q", "").strip()
    if group not in ("all", "writeoff", "recovery") or photo not in ("", "yes", "no"):
        raise Error("Choose a valid proposal type and photo filter.")
    loan = DailyCheckoutRequest
    cases = cases.filter_by(status="finance").join(LoanCase.loan).filter(
        loan.requester_admin_id.in_(tenant_admin_ids()))
    if selected:
        cases = cases.filter(LoanCase.id == selected)
    if photo:
        cases = cases.filter(LoanCase.has_evidence.is_(photo == "yes"))
    if search:
        matches = [field.icontains(search, autoescape=True) for field in (
            loan.requester_name_snapshot, loan.requester_emp_id_snapshot, loan.request_code)]
        number = search.lstrip("#")
        if number.isdecimal() and len(number) <= 10:
            matches.extend([LoanCase.id == int(number), LoanCase.unit_id == int(number)])
        cases = cases.filter(db.or_(*matches))

    loss = ("lost", "stolen")
    kinds = dict(cases.with_entities(LoanCase.kind, db.func.count()).group_by(LoanCase.kind).all())
    total = sum(kinds.values())
    writeoffs = sum(kinds.get(kind, 0) for kind in loss)
    counts = dict(all=total, writeoff=writeoffs, recovery=total-writeoffs)
    if group == "writeoff":
        cases = cases.filter(LoanCase.kind.in_(loss))
    elif group == "recovery":
        cases = cases.filter(LoanCase.kind.notin_(loss))
    size = 10
    rows = (cases.options(contains_eager(LoanCase.loan)).order_by(LoanCase.id)
            .offset((page-1)*size).limit(size).all())
    return jsonify(success=True, counts=counts, total=counts[group], page_size=size,
                   has_more=page*size < counts[group], items=[
                       dict(serialize(c), employee=c.loan.requester_name_snapshot,
                            code=c.loan.request_code, emp_id=c.loan.requester_emp_id_snapshot,
                            can_decide=actor.id not in (c.loan.requester_admin_id, c.opened_by, c.proposed_by))
                       for c in rows])


def handle(request_id=None,case_id=None,*,staff=False,finance=False,attachment=None):
    actor=current_admin()
    tenant=get_current_tenant_id()
    try:
        if not actor:
            raise Error("Sign in again.",401)
        cases=LoanCase.query.filter_by(tenant_id=tenant)
        if finance and not case_id:
            return finance_review_page(cases, actor)
        case=cases.filter_by(id=case_id).first() if case_id else None
        if case_id and not case:
            raise Error("Case not found.",404)
        rid=case.request_id if case else request_id
        loan=it_get(DailyCheckoutRequest,rid)
        if not loan:
            raise Error("Loan not found.",404)
        own=loan.requester_admin_id==actor.id
        if not (staff or finance or own):
            raise Error("Access denied.",403)
        if attachment:
            if finance and case.status!="finance":
                raise Error("Review closed.",409)
            if attachment=="evidence" and case.has_evidence:
                return send_file(BytesIO(case.evidence),mimetype="image/jpeg",download_name=f"incident-{case.id}.jpg",as_attachment=True)
            if attachment=="confirmation" and case.confirmation:
                return send_file(BytesIO(case.confirmation),mimetype="application/pdf",download_name=f"extension-{case.id}.pdf",as_attachment=True)
            raise Error("Document unavailable.",404)
        lock_employee(loan.requester_admin_id)
        loan=it_get(DailyCheckoutRequest,rid,for_update=True)
        data=request.get_json(silent=True) or request.form
        if not isinstance(data, dict):
            raise Error("Invalid case details.")
        reason=data.get("reason")
        if not isinstance(reason,str) or not 4<=len(reason.strip())<=600:
            raise Error("Enter a reason of 4 to 600 characters.")
        if case:
            db.session.refresh(case,with_for_update=True)
            if data.get("version")!=case.version:
                raise Error("The case has changed. Refresh before reviewing.",409)
            decide(case,actor,data.get("action"),reason.strip(),data,finance)
        else:
            case=open_case(loan,actor,data,reason.strip(),staff)
        db.session.commit()
        return jsonify(success=True,item=serialize(case))
    except (Error,StaleDataError) as exc:
        db.session.rollback()
        return jsonify(success=False,message=getattr(exc,"message","Case changed. Refresh.")),getattr(exc,"code",None) or 409
