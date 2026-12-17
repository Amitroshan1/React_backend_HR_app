"""Finance panel: payroll cost, tax queue counts, reimbursement payout, and F&F sign-off.

Accounts still edits CTC, uploads payslips, and uploads Form 16.
"""
from __future__ import annotations

import calendar
from datetime import datetime

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt, jwt_required
from sqlalchemy import func, or_

from . import db
from .finance_controls import FinanceEvent, record, events, fingerprint, check_review, batch_version, validate_members
from .datetime_utils import utc_now
from .models.Admin_models import Admin
from .models.attendance import LeaveApplication
from .models.expense import ExpenseClaimHeader, ExpenseLineItem
from .models.fnf_settlement import FnfSettlement
from .models.monthly_payroll import MonthlyPayroll
from .models.news_feed import PaySlip
from .payroll_lifecycle_service import update_fnf_settlement_status
from .plan_features import can_access_finance_panel, plan_forbidden_response
from .tenant_context import admin_id_in_tenant, admin_tenant_clause, current_admin, tenant_admin_ids, tenant_admin_query

finance_bp = Blueprint("finance", __name__)

FNF_CLOSED = frozenset({"paid", "settled", "completed"})
PAYOUT_ACTIONS = frozenset({"paid", "hold"})


@finance_bp.before_request
def _finance_guard():
    if request.method == "OPTIONS":
        return None
    try:
        from flask_jwt_extended import verify_jwt_in_request

        verify_jwt_in_request()
    except Exception:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    claims = get_jwt() or {}
    if can_access_finance_panel(claims):
        from .module_access import is_protected_operation, is_read_request, module_denied, operation_allowed
        from .kyb_gates import finance_path_needs_kyb, kyb_forbidden_response, tenant_kyb_allows_statutory

        if not operation_allowed("finance", protected=not is_read_request() or is_protected_operation()):
            return module_denied("finance")
        if finance_path_needs_kyb(request.path or "") and not tenant_kyb_allows_statutory():
            return kyb_forbidden_response()
        return None
    from .plan_features import has_feature, is_finance_role, is_org_admin

    if not is_org_admin(claims) and not has_feature("finance_panel"):
        return plan_forbidden_response("finance_panel")
    if not is_finance_role(claims):
        return jsonify({"success": False, "message": "Finance access required"}), 403
    return plan_forbidden_response("finance_panel")


def _viewer():
    admin = current_admin()
    if not admin:
        return None, (jsonify({"success": False, "message": "Unauthorized user"}), 401)
    return admin, None


def claim_is_fully_approved(items) -> bool:
    if not items:
        return False
    return {str(item.status or "Pending") for item in items} == {"Approved"}


def apply_claim_payout(header, action: str, actor_id: int) -> None:
    """Mark a fully approved claim paid or on hold. Paid claims stay paid."""
    action = (action or "").strip().lower()
    if action not in PAYOUT_ACTIONS:
        raise ValueError("action must be paid or hold")
    current = (header.payout_status or "").strip().lower()
    if current == "paid":
        raise ValueError("This claim is already marked paid.")
    items = list(header.expenses or [])
    if getattr(header, "admin_id", None) == actor_id:
        raise ValueError("You cannot pay or hold your own claim.")
    if not claim_is_fully_approved(items):
        raise ValueError("Only claims a manager has fully approved can be paid or held.")
    header.payout_status = action
    header.payout_at = utc_now()
    header.payout_by_admin_id = actor_id


def _month_bounds(year: int, month: int):
    start = datetime(year, month, 1)
    last = calendar.monthrange(year, month)[1]
    return start.date(), datetime(year, month, last).date()


def _extra_payment_count(year: int, month: int) -> int:
    month_start, month_end = _month_bounds(year, month)
    rows = LeaveApplication.query.filter(
        LeaveApplication.admin_id.in_(tenant_admin_ids()),
        LeaveApplication.status == "Approved",
        LeaveApplication.final_approved_at.isnot(None),
        LeaveApplication.end_date < month_start,
    ).all()
    count = 0
    for row in rows:
        stamp = row.final_approved_at
        stamp_date = stamp.date() if isinstance(stamp, datetime) else stamp
        if month_start <= stamp_date <= month_end:
            count += 1
    return count


def _ytd_claim_amount(year: int) -> float:
    total = db.session.query(func.coalesce(func.sum(ExpenseLineItem.amount), 0)).join(
        ExpenseClaimHeader, ExpenseLineItem.claim_id == ExpenseClaimHeader.id
    ).filter(
        func.extract("year", ExpenseLineItem.date) == year,
        ExpenseClaimHeader.admin_id.in_(tenant_admin_ids()),
    ).scalar()
    return _rupee(total)


def _rupee(value) -> float:
    return round(float(value or 0), 2)


def _ctc_pending_count() -> int:
    try:
        from .ctc_approval_service import pending_count
        return pending_count()
    except Exception:
        return None


def _payroll_batch_pending_count() -> int:
    try:
        from .payroll_batch_service import pending_finance_count
        return pending_finance_count()
    except Exception:
        return None


@finance_bp.route("/summary", methods=["GET"])
@jwt_required()
def finance_summary():
    viewer, err = _viewer()
    if err:
        return err
    now = datetime.now()
    month_name = now.strftime("%B")
    year = str(now.year)
    month_num = now.month

    active_employees = tenant_admin_query().filter(
        db.func.coalesce(Admin.is_exited, False) == False,
        db.func.coalesce(Admin.is_active, True) == True,
    ).count()
    payslips = PaySlip.query.filter(
        PaySlip.month == month_name,
        PaySlip.year == year,
        PaySlip.admin_id.in_(tenant_admin_ids()),
    ).count()

    from .payroll_finance_facts import month_department_totals
    from .tenant_context import get_current_tenant_id

    dept_rows = month_department_totals(get_current_tenant_id(), year, month_num)
    payroll_rows = sum(int(d.get("employees") or 0) for d in dept_rows)
    gross = sum(float(d.get("gross") or 0) for d in dept_rows)
    net = sum(float(d.get("net") or 0) for d in dept_rows)

    claims = ExpenseClaimHeader.query.filter(ExpenseClaimHeader.admin_id.in_(tenant_admin_ids()))
    approved = claims.filter(ExpenseClaimHeader.expenses.any(),
                             ~ExpenseClaimHeader.expenses.any(func.coalesce(ExpenseLineItem.status, "Pending") != "Approved"))
    to_pay = approved.filter(func.coalesce(ExpenseClaimHeader.payout_status, "") != "paid",
                             func.coalesce(ExpenseClaimHeader.payout_status, "") != "hold").count()
    on_hold = approved.filter(ExpenseClaimHeader.payout_status == "hold").count()

    tax_pending = 0
    try:
        from .models.employee_tax_declaration import EmployeeTaxDeclaration

        tax_pending = EmployeeTaxDeclaration.query.filter(
            EmployeeTaxDeclaration.admin_id.in_(tenant_admin_ids()),
            or_(
                EmployeeTaxDeclaration.status == "verified",
                func.lower(func.coalesce(EmployeeTaxDeclaration.final_proof_status, "")) == "verified",
            ),
        ).count()
    except Exception:
        tax_pending = None

    claims_pending_review = claims.filter(ExpenseClaimHeader.expenses.any(
        func.coalesce(ExpenseLineItem.status, "Pending") == "Pending")).count()

    fnf_open = FnfSettlement.query.filter(
        FnfSettlement.admin_id.in_(tenant_admin_ids()),
        FnfSettlement.status.notin_(tuple(FNF_CLOSED | {"superseded"})),
    ).count()

    purchase_pending = 0
    purchase_waiting_manager = 0
    try:
        from .models.inventory_purchase_request import InventoryPurchaseRequest
        from .tenant_context import get_current_tenant_id

        purchase_pending = InventoryPurchaseRequest.query.filter(
            InventoryPurchaseRequest.tenant_id == get_current_tenant_id(),
            InventoryPurchaseRequest.status == "pending_finance",
        ).count()
        purchase_waiting_manager = InventoryPurchaseRequest.query.filter(
            InventoryPurchaseRequest.tenant_id == get_current_tenant_id(),
            InventoryPurchaseRequest.status == "pending_manager",
        ).count()
    except Exception:
        purchase_pending = None
        purchase_waiting_manager = 0

    return jsonify({
        "success": True,
        "data": {
            "month": month_name,
            "year": int(year),
            "active_employees": active_employees,
            "payslips_generated": payslips,
            "payslips_pending": max(0, active_employees - payslips),
            "payroll_rows": int(payroll_rows or 0),
            "gross": _rupee(gross),
            "net": _rupee(net),
            "claims_to_pay": to_pay,
            "claims_on_hold": on_hold,
            "claims_pending_review": claims_pending_review,
            "claims_open": claims_pending_review + to_pay + on_hold,
            "ytd_expenses": _ytd_claim_amount(now.year),
            "tax_pending": tax_pending,
            "fnf_open": fnf_open,
            "purchase_pending": purchase_pending,
            "purchase_waiting_manager": purchase_waiting_manager,
            "ctc_pending": _ctc_pending_count(),
            "payroll_batch_pending": _payroll_batch_pending_count(),
            "extra_payments": _extra_payment_count(now.year, month_num),
        },
    }), 200


@finance_bp.route("/payroll", methods=["GET"])
@jwt_required()
def finance_payroll():
    viewer, err = _viewer()
    if err:
        return err
    now = datetime.now()
    year = str(now.year)
    month_num = now.month
    from .payroll_finance_facts import month_department_totals
    from .tenant_context import get_current_tenant_id

    grouped = {}
    for item in month_department_totals(get_current_tenant_id(), year, month_num):
        dept = item.get("department") or "Not assigned"
        bucket = grouped.setdefault(dept, {"department": dept, "employees": 0, "gross": 0.0, "net": 0.0})
        bucket["employees"] += int(item.get("employees") or 0)
        bucket["gross"] += float(item.get("gross") or 0)
        bucket["net"] += float(item.get("net") or 0)
    data = []
    for item in grouped.values():
        item["gross"] = _rupee(item["gross"])
        item["net"] = _rupee(item["net"])
        data.append(item)
    data.sort(key=lambda item: item["department"])
    return jsonify({
        "success": True,
        "month": now.strftime("%B"),
        "year": int(year),
        "departments": data,
    }), 200


def _claim_payload(row: ExpenseClaimHeader) -> dict:
    emp = row.admin
    items = list(row.expenses or [])
    total = sum(float(item.amount or 0) for item in items)
    return {
        "id": row.id,
        "employee_name": row.employee_name or (emp.first_name if emp else ""),
        "emp_id": row.emp_id or (emp.emp_id if emp else ""),
        "project_name": row.project_name,
        "travel_from_date": row.travel_from_date.isoformat() if row.travel_from_date else None,
        "travel_to_date": row.travel_to_date.isoformat() if row.travel_to_date else None,
        "total_amount": _rupee(total),
        "payout_status": (row.payout_status or "to_pay"),
        "line_count": len(items),
    }


@finance_bp.route("/expense-claims", methods=["GET"])
@jwt_required()
def finance_expense_claims():
    viewer, err = _viewer()
    if err:
        return err
    wanted = (request.args.get("payout") or "to_pay").strip().lower()
    rows = (
        ExpenseClaimHeader.query.filter(ExpenseClaimHeader.admin_id.in_(tenant_admin_ids()))
        .order_by(ExpenseClaimHeader.id.desc())
        .all()
    )
    claims = []
    for row in rows:
        if not claim_is_fully_approved(row.expenses or []):
            continue
        status = (row.payout_status or "to_pay").strip().lower() or "to_pay"
        if wanted != "all" and status != wanted:
            continue
        claims.append(_claim_payload(row))
    return jsonify({"success": True, "claims": claims}), 200


@finance_bp.route("/expense-claims/<int:claim_id>/payout", methods=["POST"])
@jwt_required()
def finance_claim_payout(claim_id):
    viewer, err = _viewer()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    row = ExpenseClaimHeader.query.filter_by(id=claim_id).with_for_update().first()
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Claim not found"}), 404
    try:
        if data.get("action") not in ("paid", "hold"):
            raise ValueError("Choose paid or hold.")
        if row.payout_status == data["action"]:
            raise ValueError("This claim is already in that payment state.")
        apply_claim_payout(row, data.get("action"), viewer.id)
        if events("claim", row.id).filter(FinanceEvent.action.in_(("verified", "approve")), FinanceEvent.actor_id == viewer.id).first():
            raise ValueError("An independent Finance reviewer must record this payout.")
        if not events("claim", row.id).filter_by(action="verified").first():
            raise ValueError("Accounts must verify the approved claim before payment.")
        if row.payout_status == "paid":
            if len({line.currency for line in row.expenses}) != 1 or sum(line.amount for line in row.expenses) <= 0:
                raise ValueError("Resolve currency or amount discrepancies before payment.")
        record("claim", row.id, row.payout_status, viewer.id, data,
               payment=row.payout_status == "paid", reason_required=row.payout_status == "hold",
               earliest=max(line.date for line in row.expenses))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"success": False, "message": str(exc)}), 409
    return jsonify({"success": True, "claim": _claim_payload(row)}), 200


@finance_bp.route("/fnf", methods=["GET"])
@jwt_required()
def finance_fnf_list():
    viewer, err = _viewer()
    if err:
        return err
    from .payroll_lifecycle_service import settlement_page
    queue = request.args.get("queue", "all")
    if queue not in ("all", "pending", "drafts", "recovery", "history"):
        return jsonify(success=False, message="Choose a settlement queue."), 400
    year = request.args.get("financial_year", "")
    if year:
        from .tax_declaration_service import normalize_financial_year
        year = normalize_financial_year(year)
    return jsonify(settlement_page(request.args.get("page", 1, type=int), queue=queue,
                                   search=request.args.get("q", "").strip(), year=year)), 200


@finance_bp.route("/fnf/<int:settlement_id>/pdf", methods=["GET"])
@jwt_required()
def finance_fnf_pdf(settlement_id):
    _, err = _viewer()
    if err:
        return err
    from .fnf_settlement_pdf_service import generate_fnf_settlement_pdf

    row = FnfSettlement.query.filter(FnfSettlement.id == settlement_id,
                                     FnfSettlement.admin_id.in_(tenant_admin_ids()),
                                     FnfSettlement.status != "superseded").first()
    if not row:
        return jsonify(success=False, message="Settlement not found"), 404
    return send_file(generate_fnf_settlement_pdf(row.id), mimetype="application/pdf",
                     as_attachment=True, download_name=f"fnf-settlement-{row.id}.pdf")


@finance_bp.route("/fnf/<int:settlement_id>/paid", methods=["POST"])
@jwt_required()
def finance_fnf_paid(settlement_id):
    viewer, err = _viewer()
    if err:
        return err
    target = db.session.query(FnfSettlement.admin_id).filter_by(id=settlement_id).first()
    if not target or not admin_id_in_tenant(target.admin_id):
        return jsonify(success=False, message="Settlement not found"), 404
    tenant_admin_query().filter(Admin.id == target.admin_id).with_for_update().one()
    row = FnfSettlement.query.filter_by(id=settlement_id).with_for_update().first()
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Settlement not found"}), 404
    prev = (row.status or "").strip().lower()
    if prev in FNF_CLOSED:
        return jsonify({"success": False, "message": "This settlement is already closed."}), 409
    try:
        data = request.get_json(silent=True) or {}
        if viewer.id in (row.admin_id, row.created_by_admin_id) or events("settlement", row.id).filter_by(action="finalized", actor_id=viewer.id).first():
            raise ValueError("An independent Finance reviewer must confirm payment.")
        if FnfSettlement.query.filter_by(admin_id=row.admin_id, last_working_day=row.last_working_day).filter(
                FnfSettlement.id != row.id, FnfSettlement.status.in_(tuple(FNF_CLOSED))).with_for_update().first():
            raise ValueError("A payment for this exit has already been recorded.")
        if float(row.net_payable or 0) < 0:
            raise ValueError("Resolve the outstanding recovery before payment.")
        row = update_fnf_settlement_status(settlement_id, "paid")
        if row.net_payable == 0:
            from .datetime_utils import IST, ensure_utc
            if row.last_working_day > ensure_utc(utc_now()).astimezone(IST).date():
                raise ValueError("Wait until the last working day to close this settlement.")
            record("settlement", row.id, "closed_zero", viewer.id, data, reason_required=True)
            db.session.commit()
            return jsonify(success=True)
        record("settlement", row.id, "paid", viewer.id, data, payment=True, earliest=row.last_working_day)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"success": False, "message": str(exc)}), 400
    try:
        from .exit_interview_service import send_fnf_paid_documents_to_employee

        delivered = send_fnf_paid_documents_to_employee(settlement_id, created_by_admin_id=viewer.id)
        db.session.commit()
        if not delivered:
            return jsonify(success=True, warning="Payment recorded. Check employee document delivery."), 200
    except Exception:
        db.session.rollback()
        return jsonify(success=True, warning="Payment recorded. Employee documents could not be sent. Review delivery."), 200
    fresh = db.session.get(FnfSettlement, settlement_id)
    return jsonify({"success": True, "settlement": fresh.to_dict() if fresh else row.to_dict()}), 200


@finance_bp.route("/client-options", methods=["GET"])
@jwt_required()
def finance_client_options():
    viewer, err = _viewer()
    if err:
        return err
    results = db.session.query(Admin.emp_type, Admin.circle).filter(
        admin_tenant_clause(),
        Admin.is_active == True,
        or_(Admin.is_exited == False, Admin.is_exited.is_(None)),
    ).distinct().all()
    departments = set()
    circles = set()
    for emp_type, circle in results:
        if emp_type:
            departments.add(emp_type)
        if circle:
            circles.add(circle)
    return jsonify({
        "success": True,
        "departments": sorted(departments),
        "circles": sorted(circles),
    }), 200


@finance_bp.route("/extra-payments", methods=["GET"])
@jwt_required()
def finance_extra_payments():
    viewer, err = _viewer()
    if err:
        return err
    now = datetime.now()
    month_start, month_end = _month_bounds(now.year, now.month)
    rows = (
        LeaveApplication.query.join(Admin, LeaveApplication.admin_id == Admin.id)
        .filter(
            admin_tenant_clause(),
            LeaveApplication.status == "Approved",
            LeaveApplication.final_approved_at.isnot(None),
            LeaveApplication.end_date < month_start,
        )
        .all()
    )
    items = []
    for row in rows:
        stamp = row.final_approved_at
        stamp_date = stamp.date() if isinstance(stamp, datetime) else stamp
        if not (month_start <= stamp_date <= month_end):
            continue
        emp = row.admin
        days = float(row.deducted_days or 0) or float(row.requested_deducted_days or 0)
        if days <= 0 and row.start_date and row.end_date:
            days = (row.end_date - row.start_date).days + 1
        items.append({
            "id": row.id,
            "employee_name": emp.first_name if emp else "",
            "emp_id": emp.emp_id if emp else "",
            "leave_type": row.leave_type,
            "start_date": row.start_date.isoformat() if row.start_date else None,
            "end_date": row.end_date.isoformat() if row.end_date else None,
            "days": days,
            "approved_on": stamp_date.isoformat(),
        })
    return jsonify({"success": True, "items": items}), 200


@finance_bp.route("/ctc-approvals", methods=["GET"])
@jwt_required()
def finance_ctc_approvals():
    viewer, err = _viewer()
    if err:
        return err
    from .ctc_approval_service import list_queue

    status = (request.args.get("status") or "").strip() or None
    rows = list_queue(status)
    return jsonify({
        "success": True,
        "items": [dict(row.to_dict(), review_version=fingerprint(row.to_dict())) for row in rows],
    }), 200


@finance_bp.route("/ctc-approvals/<int:req_id>/decide", methods=["POST"])
@jwt_required()
def finance_ctc_decide(req_id):
    viewer, err = _viewer()
    if err:
        return err
    from .ctc_approval_service import decide
    from .models.ctc_change_request import CTCChangeRequest
    from .Accounts import _apply_approved_change_request
    from .tenant_context import tenant_column_clause

    requests = CTCChangeRequest.query.filter(
        CTCChangeRequest.id == req_id,
        tenant_column_clause(CTCChangeRequest.tenant_id),
    )
    target = requests.with_entities(CTCChangeRequest.admin_id).first()
    if target and target.admin_id is not None:
        # Use the same employee lock as Accounts submission before reading the revision.
        employee = tenant_admin_query().filter(Admin.id == target.admin_id).with_for_update().first()
        if not employee:
            return jsonify({"success": False, "message": "Request not found"}), 404
    req = requests.with_for_update().first()
    if not req:
        return jsonify({"success": False, "message": "Request not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        if data.get("action") not in ("approve", "reject"):
            raise ValueError("Choose approve or reject.")
        version = fingerprint(req.to_dict())
        req, apply_now = decide(
            req,
            actor=viewer,
            action=data["action"],
            reason=data.get("reason"),
            step="finance",
        )
        check_review(data, version)
        record("ctc", req.id, data["action"], viewer.id, data)
        if apply_now:
            _apply_approved_change_request(req, viewer.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 400
    return jsonify({"success": True, "request": req.to_dict()}), 200


@finance_bp.route("/payroll-batches", methods=["GET"])
@jwt_required()
def finance_payroll_batches():
    viewer, err = _viewer()
    if err:
        return err
    from .payroll_batch_service import batch_public_payload, list_pending_finance_batches

    rows = list_pending_finance_batches()
    return jsonify({
        "success": True,
        "items": [batch_public_payload(b) for b in rows],
    }), 200


@finance_bp.route("/payroll-batches/<int:batch_id>", methods=["GET"])
@jwt_required()
def finance_payroll_batch_detail(batch_id):
    viewer, err = _viewer()
    if err:
        return err
    from .models.monthly_payroll import MonthlyPayroll
    from .payroll_batch_service import PayrollBatch, batch_public_payload
    from .tenant_context import get_current_tenant_id

    batch = db.session.get(PayrollBatch, batch_id)
    if not batch or int(batch.tenant_id) != int(get_current_tenant_id()):
        return jsonify({"success": False, "message": "Batch not found"}), 404
    members = []
    try:
        included = validate_members(batch, check_roster=False)
    except ValueError as exc:
        return jsonify(success=False, message=str(exc)), 409
    for member in included:
        if not member.included:
            continue
        payroll = member.payroll or db.session.get(MonthlyPayroll, member.payroll_id)
        admin = db.session.get(Admin, member.admin_id)
        if not payroll:
            continue
        from .finance_controls import deduction_exceptions
        members.append({
            **payroll.to_dict(), "exceptions": deduction_exceptions(payroll),
            "name": getattr(admin, "first_name", None) if admin else None,
            "empId": getattr(admin, "emp_id", None) if admin else None,
        })
    return jsonify({
        "success": True,
        "batch": batch_public_payload(batch),
        "members": members,
        "review_version": batch_version(batch),
    }), 200


@finance_bp.route("/payroll-batches/<int:batch_id>/decide", methods=["POST"])
@jwt_required()
def finance_payroll_batch_decide(batch_id):
    viewer, err = _viewer()
    if err:
        return err
    from .email import send_payroll_batch_decision_email
    from .payroll_batch_service import PayrollBatch, batch_public_payload, decide_batch
    from .tenant_context import get_current_tenant_id

    batch = db.session.get(PayrollBatch, batch_id)
    if not batch or int(batch.tenant_id) != int(get_current_tenant_id()):
        return jsonify({"success": False, "message": "Batch not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        db.session.refresh(batch, with_for_update=True)
        if data.get("action") not in ("approve", "reject"):
            raise ValueError("Choose approve or reject.")
        validate_members(batch, check_roster=data["action"] == "approve")
        check_review(data, batch_version(batch))
        from .finance_controls import deduction_exceptions
        has_override = any(deduction_exceptions(m.payroll) for m in batch.members if m.included)
        if has_override and data["action"] == "approve" and data.get("acknowledge_overrides") is not True:
            raise ValueError("Explicitly acknowledge the deduction overrides and document the review.")
        record("payroll", batch.id, data["action"], viewer.id, data,
               reason_required=has_override or data["action"] == "reject")
        status = decide_batch(
            batch,
            action=data["action"],
            actor_admin_id=viewer.id,
            comment=data.get("reason") or data.get("comment"),
        )
        db.session.commit()
    except ValueError as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 409
    try:
        decided_on = batch.decided_at.date().isoformat() if batch.decided_at else ""
        send_payroll_batch_decision_email(
            circle=batch.circle,
            emp_type=batch.emp_type,
            month=batch.month,
            year=batch.year,
            decision=status,
            decided_on=decided_on,
        )
    except Exception:
        pass
    return jsonify({"success": True, "batch": batch_public_payload(batch)}), 200



@finance_bp.route("/history", methods=["GET"])
@jwt_required()
def finance_history():
    from .tenant_context import get_current_tenant_id

    viewer, err = _viewer()
    if err:
        return err
    page = max(1, request.args.get("page", 1, type=int))
    q = FinanceEvent.query.filter_by(tenant_id=get_current_tenant_id())
    if request.args.get("kind"):
        q = q.filter_by(kind=request.args["kind"])
    if request.args.get("reference"):
        q = q.filter_by(reference=request.args["reference"].strip().upper())
    rows = q.order_by(FinanceEvent.id.desc()).offset((page - 1) * 25).limit(26).all()
    return jsonify(success=True, items=[row.public() for row in rows[:25]], has_more=len(rows) > 25)



@finance_bp.route("/payroll/reconciliation", methods=["GET"])
@jwt_required()
def finance_payroll_reconciliation():
    """Current approved tax basis compared with the selected payroll run."""
    from .payroll_tds_service import compute_monthly_tds_for_payroll
    from .payroll_tax_basis import withholding
    from .payroll_batch_service import employee_paid_payroll_query

    viewer, err = _viewer()
    if err:
        return err
    try:
        period = datetime.strptime(request.args.get("month", ""), "%Y-%m")
    except ValueError:
        return jsonify(success=False, message="Choose a valid payroll month."), 400
    page = max(1, request.args.get("page", 1, type=int))
    rows = (db.session.query(MonthlyPayroll, Admin)
            .join(Admin, MonthlyPayroll.admin_id == Admin.id)
            .filter(admin_tenant_clause(), MonthlyPayroll.year == str(period.year),
                    MonthlyPayroll.month_num == period.month)
            .order_by(MonthlyPayroll.id).offset((page - 1) * 15).limit(16).all())
    items = []
    for row, employee in rows[:15]:
        item = dict(id=row.id, employee=employee.first_name, emp_id=employee.emp_id,
                    credited=employee_paid_payroll_query(row.admin_id).filter(MonthlyPayroll.id == row.id).first() is not None, payroll_tds=withholding(row),
                    computed=row.tds_computed)
        try:
            result = compute_monthly_tds_for_payroll(row.admin_id, period.year, period.month, current=row)
        except ValueError as exc:
            item["warning"] = str(exc)
        else:
            source = result["declaration_source"]
            item["basis"] = source.get("tds_basis") or source.get("label")
            if result.get("skipped"):
                item["warning"] = source.get("label")
            else:
                item["ytd_tds"] = result.get("ytd_tds")
                if result.get("missing_months"):
                    item["warning"] = "Incomplete payroll history: " + ", ".join(result["missing_months"])
                else:
                    for key in ("taxable_income", "deductions", "annual_tax", "remaining_tax", "excess_withheld"):
                        item[key] = result.get(key)
                item["previous_tds"] = result["inputs_used"]["previous_employer_tds"]
                item["proof"] = source.get("final_proof_status")
        items.append(item)
    return jsonify(success=True, items=items, has_more=len(rows) > 15)


@finance_bp.route("/payroll/openings", methods=["GET", "POST"])
@jwt_required()
def payroll_openings():
    from .opening_service import opening_queue
    return opening_queue(finance=True)


@finance_bp.route("/loan-reviews", methods=["GET"])
@finance_bp.route("/loan-reviews/<int:case_id>", methods=["POST"])
@finance_bp.route("/loan-reviews/<int:case_id>/evidence", methods=["GET"])
@jwt_required()
def loan_reviews(case_id=None):
    from .daily_checkout.cases import handle
    from .module_access import operation_allowed
    if not operation_allowed("finance", protected=True):
        return jsonify(success=False, message="Finance access required"), 403
    return handle(case_id=case_id, finance=True,
                  attachment="evidence" if case_id and request.method == "GET" else None)
