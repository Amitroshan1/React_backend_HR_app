"""Assigned-manager review of emergency changes to dated attendance plans."""

from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError

from .manager_paging import manager_page
from . import db
from .datetime_utils import IST, utc_now
from .leave_proxy_service import LeaveProxyError, create_proxy_leave_application
from .leave_two_step import approver_levels, l1_admin_id, l2_admin_id
from .models.Admin_models import Admin
from .models.attendance import AttendanceChangeRequest, LeaveApplication, LeaveBalance, Punch, WorkFromHomeApplication
from .models.notification import Notification
from .models.query import Query
from .tenant_context import current_admin, tenant_admin_ids, tenant_id_for_admin

attendance_changes = Blueprint("attendance_changes", __name__)
OPEN = ("Pending", "L1 Approved")
LEAVE_STATES = (*OPEN, "Approved")
LEAVE_TYPES = ("Casual Leave", "Privilege Leave", "Half Day Leave")
KEEP = "Keep leave"
CANCEL = "Cancel leave"
CORRECTION = "Correct punch times"
REVIEW_WORK = "Choose a leave outcome"


def _fail(message, status=400):
    raise LeaveProxyError(message, status)


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        _fail("Send a JSON object.")
    return data


def _text(data, field, minimum=1):
    value = data.get(field)
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= 255:
        _fail(f"{field.capitalize()} must contain {minimum}–255 characters.")
    return value.strip()


def _day(data):
    value = data.get("day")
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        _fail("Enter a valid attendance date.")


def lock_attendance_employee(admin_id):
    """Serialize changes to the employee's attendance plans on the same DB connection."""
    return Admin.query.filter_by(id=admin_id).with_for_update().populate_existing().one()


def _source(kind, source_id, admin_id, *, lock=False):
    model = WorkFromHomeApplication if kind == "wfh" else LeaveApplication
    query = model.query.filter_by(id=source_id, admin_id=admin_id)
    if lock:
        query = query.with_for_update().populate_existing()
    return query.first()


def _snapshot(row):
    fields = ("status", "leave_type", "reason", "deducted_days", "extra_days",
              "requested_deducted_days", "sandwich_pl_days", "applied_by_admin_id",
              "applied_on_behalf", "final_approved_at")
    result = {field: getattr(row, field, None) for field in fields}
    if result["final_approved_at"]:
        result["final_approved_at"] = result["final_approved_at"].isoformat()
    return {**result, "start_date": row.start_date.isoformat(), "end_date": row.end_date.isoformat()}


def _punch(admin_id, day):
    return Punch.query.filter_by(admin_id=admin_id, punch_date=day).first()


def _notify(admin_id, item, title, body):
    if admin_id:
        db.session.add(Notification(
            recipient_admin_id=admin_id, notif_type="attendance_change",
            title=title, body=body, entity_type="attendance_change", entity_id=item.id,
        ))


def _manager(employee, second=False):
    admin_id = (l2_admin_id if second else l1_admin_id)(employee)
    person = db.session.get(Admin, admin_id) if admin_id else None
    if (
        person and person.id != employee.id and person.is_active and not person.is_exited
        and tenant_id_for_admin(person) == tenant_id_for_admin(employee)
    ):
        return person
    return None


def _name(person):
    return " ".join(filter(None, [person.first_name, getattr(person, "last_name", None)])) or person.email


def _refer_to_hr(item, message):
    from .query import _create_notifications_for_admins, _department_recipients

    title = f"Attendance change #{item.id} for {item.day.isoformat()}"
    description = f"{message}\nRequested outcome: {item.leave_type}.\nReason: {item.reason}"
    if item.proposed_times:
        description += (
            f"\nProposed punch in: {item.proposed_times['punch_in']} IST"
            f"\nProposed punch out: {item.proposed_times['punch_out']} IST"
            f"\nOriginal punch in: {item.original.get('punch_in') or 'Missing'}"
            f"\nOriginal punch out: {item.original.get('punch_out') or 'Missing'}"
        )
    elif item.source_id:
        description += f"\nReference: {item.kind} #{item.source_id}."
    ticket = Query(admin_id=item.admin_id, title=title, department="Human Resource", query_text=description)
    db.session.add(ticket)
    db.session.flush()
    item.support_query_id = ticket.id
    recipients = _department_recipients("Human Resource", exclude_admin_id=item.admin_id,
                                        tenant_id=tenant_id_for_admin(db.session.get(Admin, item.admin_id)))
    _create_notifications_for_admins(recipients, title, message, ticket.id)


def _active(admin_id, day, *, correction=False):
    prefix = "punch:" if correction else ""
    return f"{prefix}{admin_id}:{day.isoformat()}"


def _find_active(key):
    item = AttendanceChangeRequest.query.filter_by(active_key=key).first()
    if item and item.status == "Needs HR" and item.support_query_id:
        ticket = db.session.get(Query, item.support_query_id)
        if ticket and str(ticket.status or "").lower() == "closed":
            item.active_key = None
            db.session.flush()
            return None
    return item


def source_has_open_change(kind, source_id):
    return AttendanceChangeRequest.query.filter_by(kind=kind, source_id=source_id).filter(
        AttendanceChangeRequest.status.in_(OPEN)
    ).first() is not None


def retire_open_source_changes(kind, source_id):
    for item in AttendanceChangeRequest.query.filter_by(kind=kind, source_id=source_id).filter(
        AttendanceChangeRequest.status.in_(OPEN)
    ):
        item.status = "Outdated"
        item.active_key = None
        item.revision += 1


def _stage(employee, kind, source, day, leave_type, reason):
    key = _active(employee.id, day)
    existing = _find_active(key)
    if existing:
        if existing.kind == kind and existing.source_id == source.id and existing.leave_type == leave_type:
            return existing
        _fail("A change is already awaiting review for this date.", 409)
    item = AttendanceChangeRequest(
        admin_id=employee.id, day=day, kind=kind, source_id=source.id,
        original=_snapshot(source), leave_type=leave_type, reason=reason, active_key=key,
    )
    db.session.add(item)
    db.session.flush()
    _notify_assignment(employee, item)
    return item


def _notify_assignment(employee, item):
    manager = _manager(employee)
    if manager:
        _notify(manager.id, item, "Attendance change to review", f"{_name(employee)} · {item.day.isoformat()}")
    else:
        _refer_to_hr(item, "Assign an L1 reporting manager so this request can be reviewed.")


def stage_worked_during_leave(admin_id, day, reason):
    """Stage a single review with the punch, while keeping the punch usable if staging fails."""
    try:
        source = LeaveApplication.query.filter(
            LeaveApplication.admin_id == admin_id,
            LeaveApplication.status.in_(LEAVE_STATES),
            LeaveApplication.leave_type != "Half Day Leave",
            LeaveApplication.start_date <= day, LeaveApplication.end_date >= day,
        ).order_by(LeaveApplication.id).first()
        if not source:
            return
        with db.session.begin_nested():
            employee = db.session.get(Admin, admin_id)
            if not employee or AttendanceChangeRequest.query.filter_by(
                admin_id=admin_id, day=day, kind="leave", source_id=source.id,
            ).filter(AttendanceChangeRequest.status.notin_(("Withdrawn", "Returned", "Outdated"))).first():
                return
            if not _find_active(_active(admin_id, day)):
                proposed = KEEP if source.status == "Approved" else REVIEW_WORK
                _stage(employee, "leave", source, day, proposed, (reason or "Work was recorded during leave.")[:255])
    except Exception:
        from flask import current_app
        current_app.logger.exception("Could not queue attendance review for employee %s on %s", admin_id, day)


def _proposed(kind, leave_type):
    allowed = LEAVE_TYPES if kind == "wfh" else (*LEAVE_TYPES, KEEP, CANCEL)
    if leave_type not in allowed:
        _fail("Choose one of the available leave outcomes.")
    return leave_type


def _ranges(row, day):
    if row.start_date < day:
        yield row.start_date, day - timedelta(days=1)
    if day < row.end_date:
        yield day + timedelta(days=1), row.end_date


def _replace_source(item, source, employee):
    from .Human_resource import _payroll_lock_error_for_leave_range, _reverse_approved_leave_effect

    day = item.day
    proposed = item.leave_type
    if proposed == KEEP:
        if source.status != "Approved":
            _fail("Use the original leave request to approve the full pending request.", 409)
        return "Approved"
    lock_start, lock_end = (day, day) if item.kind == "wfh" else (source.start_date, source.end_date)
    if _payroll_lock_error_for_leave_range(employee.id, lock_start, lock_end):
        _refer_to_hr(item, "The manager approved this change. Payroll is locked. Review and reconcile the affected period.")
        return "Needs HR"
    punch = _punch(employee.id, day)
    if punch and punch.punch_in and proposed in ("Casual Leave", "Privilege Leave"):
        _fail("Work is recorded for this date. Choose half-day leave or another applicable outcome.", 409)
    if punch and punch.punch_in and not punch.punch_out:
        _fail("Wait until the employee punches out before changing leave for this date.", 409)
    if punch and punch.punch_out and proposed == "Half Day Leave":
        from .attendance_engine import FULL_DAY_WORK_SECONDS, punch_work_seconds

        if punch_work_seconds(punch) >= FULL_DAY_WORK_SECONDS:
            _fail("A full workday is recorded. Choose an outcome without a new leave deduction.", 409)

    if item.kind == "leave":
        legacy_casual = (
            source.leave_type == "Casual Leave" and (source.deducted_days or 0) > 0
            and not source.requested_deducted_days and not source.sandwich_pl_days
        )
        needs_credit_review = source.status == "Approved" and (
            source.leave_type not in LEAVE_TYPES[:2] or legacy_casual
        )
        needs_range_review = source.start_date != source.end_date and source.leave_type not in LEAVE_TYPES[:2]
        if needs_credit_review or needs_range_review:
            _refer_to_hr(item, "The manager approved this change. HR must reconcile the original leave balance and any credits.")
            return "Needs HR"

    if item.kind == "wfh" and proposed == "Half Day Leave":
        # The same day's WFH authorization still covers the working portion.
        create_proxy_leave_application(
            admin_id=employee.id, leave_type=proposed, start_date=day, end_date=day,
            reason=item.reason, status="Approved", ignore_wfh_id=source.id,
        )[0].final_approved_at = utc_now()
        return "Approved"

    ranges = list(_ranges(source, day))
    replacement_sources = []
    before_status = source.status
    source.status = "Cancelled"
    if item.kind == "wfh":
        for start, end in ranges:
            new_source = WorkFromHomeApplication(
                admin_id=employee.id, start_date=start, end_date=end, reason=source.reason,
                status="Approved", final_approved_at=source.final_approved_at,
                created_at=source.created_at,
            )
            db.session.add(new_source)
            replacement_sources.append(new_source)
    else:
        balance = LeaveBalance.query.filter_by(admin_id=employee.id).with_for_update().populate_existing().first()
        if not balance:
            _fail("Leave balance is unavailable for this employee.", 409)
        if before_status == "Approved":
            source.status = "Approved"
            _reverse_approved_leave_effect(source, balance)
            source.status = "Cancelled"
        from .circle_transfer_utils import circle_on_date
        from .leave_attendence import _compute_working_and_sandwich_days

        for start, end in ranges:
            working_days, _ = _compute_working_and_sandwich_days(
                emp_type=employee.emp_type or "", start_date=start, end_date=end,
                tenant_id=tenant_id_for_admin(employee), circle=circle_on_date(employee, start),
            )
            if working_days == 0:
                continue
            new_source, _, _ = create_proxy_leave_application(
                admin_id=employee.id, leave_type=source.leave_type, start_date=start, end_date=end,
                reason=source.reason, status="Approved" if before_status == "Approved" else "Pending",
                applied_by_admin_id=source.applied_by_admin_id, applied_on_behalf=source.applied_on_behalf,
            )
            new_source.final_approved_at = source.final_approved_at if before_status == "Approved" else None
            new_source.created_at = source.created_at
            replacement_sources.append(new_source)
    if proposed != CANCEL:
        new_leave, _, _ = create_proxy_leave_application(
            admin_id=employee.id, leave_type=proposed, start_date=day, end_date=day,
            reason=item.reason, status="Approved",
        )
        new_leave.final_approved_at = utc_now()
    _rebase_other_changes(item, replacement_sources)
    return "Approved"


def _rebase_other_changes(item, replacement_sources):
    db.session.flush()
    siblings = AttendanceChangeRequest.query.filter_by(kind=item.kind, source_id=item.source_id).filter(
        AttendanceChangeRequest.id != item.id, AttendanceChangeRequest.status.in_(OPEN),
    )
    for sibling in siblings:
        replacement = next(
            (row for row in replacement_sources if row.start_date <= sibling.day <= row.end_date), None,
        )
        if replacement:
            sibling.source_id = replacement.id
            sibling.original = _snapshot(replacement)
            sibling.status = "Pending"
            sibling.first_approver_id = None
        else:
            sibling.status = "Outdated"
            sibling.active_key = None
        sibling.revision += 1


def _second_step(item, employee):
    if item.status != "L1 Approved":
        return False
    l1 = _manager(employee)
    l2 = _manager(employee, second=True)
    return bool(l1 and l2 and l1.id != l2.id and item.first_approver_id == l1.id)


def _serialize(item, employee, actor):
    second = _second_step(item, employee)
    manager = _manager(employee, second=second) if item.status in OPEN else None
    punch = _punch(employee.id, item.day)
    ticket = db.session.get(Query, item.support_query_id) if item.support_query_id else None
    return {
        "id": item.id, "employee": _name(employee), "day": item.day.isoformat(),
        "kind": item.kind, "source_id": item.source_id, "original": item.original,
        "leave_type": item.leave_type, "reason": item.reason, "status": item.status,
        "revision": item.revision, "approver": _name(manager) if manager else None,
        "can_act": bool(manager and manager.id == actor.id),
        "can_amend": bool(manager and manager.id == actor.id and not second),
        "requires_outcome": item.leave_type == REVIEW_WORK,
        "date_fixed": bool(item.kind == "leave" and punch and punch.punch_in),
        "can_withdraw": item.status == "Pending" and not (
            item.kind == "leave" and item.original["status"] == "Approved" and punch and punch.punch_in
        ),
        "support_query_id": item.support_query_id, "support_status": ticket.status if ticket else None,
        "history": item.history,
        "proposed_times": item.proposed_times, **_punch_snapshot(punch),
    }


@attendance_changes.errorhandler(LeaveProxyError)
def _error(error):
    db.session.rollback()
    return jsonify(success=False, message=error.message), error.status_code


@attendance_changes.errorhandler(IntegrityError)
def _conflict(error):
    db.session.rollback()
    return jsonify(success=False, message="The request changed. Refresh and try again."), 409


def _actor():
    actor = current_admin()
    if not actor:
        _fail("Sign in to continue.", 401)
    return actor


@attendance_changes.route("/mine", methods=["GET", "POST"])
@jwt_required()
def mine():
    actor = _actor()
    if request.method == "GET":
        items = AttendanceChangeRequest.query.filter_by(admin_id=actor.id).order_by(
            AttendanceChangeRequest.id.desc()
        ).limit(100).all()
        return jsonify(success=True, requests=[_serialize(item, actor, actor) for item in items])

    actor = lock_attendance_employee(actor.id)
    data = _body()
    kind = data.get("kind")
    if kind not in ("wfh", "leave") or type(data.get("source_id")) is not int:
        _fail("Choose an existing leave or WFH request.")
    day = _day(data)
    source = _source(kind, data["source_id"], actor.id, lock=True)
    valid_states = ("Approved",) if kind == "wfh" else LEAVE_STATES
    if source is None or source.status not in valid_states or not source.start_date <= day <= source.end_date:
        _fail("The selected date is outside an eligible request.", 404)
    if kind == "leave" and source.status != "Approved" and data.get("leave_type") == KEEP:
        _fail("Use the original request to keep pending leave.")
    item = _stage(actor, kind, source, day, _proposed(kind, data.get("leave_type")), _text(data, "reason", 20))
    db.session.commit()
    return jsonify(success=True, request=_serialize(item, actor, actor)), 201


@attendance_changes.get("/mine/history")
@jwt_required()
def employee_history():
    actor = _actor()
    rows, page = manager_page(
        AttendanceChangeRequest.query.filter_by(admin_id=actor.id),
        AttendanceChangeRequest.id,
        lambda item: True,
        page_size=5,
    )
    return jsonify(success=True, requests=[_serialize(item, actor, actor) for item in rows], **page)


@attendance_changes.get("/mine/punch-preview")
@jwt_required()
def employee_punch_preview():
    actor = _actor()
    day = _day(request.args)
    return jsonify(success=True, punch=_punch_snapshot(_punch(actor.id, day)))


def _punch_snapshot(punch):
    return {
        "punch_in": punch.punch_in.isoformat() if punch and punch.punch_in else None,
        "punch_out": punch.punch_out.isoformat() if punch and punch.punch_out else None,
        "work_hours": str(punch.today_work or "") if punch else "",
    }


def _correction_times(data, day):
    try:
        start, end = (datetime.fromisoformat(data.get(field)) for field in ("punch_in", "punch_out"))
    except (TypeError, ValueError):
        _fail("Enter the actual punch-in and punch-out date and time.")
    if (
        start.tzinfo or end.tzinfo or start.date() != day
        or not timedelta(0) < end - start <= timedelta(hours=24)
        or end > datetime.now(IST).replace(tzinfo=None)
    ):
        _fail("Punch times must start on the affected date and form a completed session of up to 24 hours.")
    return {"punch_in": start.isoformat(), "punch_out": end.isoformat()}


@attendance_changes.post("/mine/punch-correction")
@jwt_required()
def request_punch_correction():
    actor = lock_attendance_employee(_actor().id)
    data = _body()
    day = _day(data)
    proposed = _correction_times(data, day)
    reason = _text(data, "reason", 20)
    punch = _punch(actor.id, day)
    original = _punch_snapshot(punch)
    if all(original[field] == proposed[field] for field in ("punch_in", "punch_out")):
        _fail("These times already match the attendance record.")
    key = _active(actor.id, day, correction=True)
    item = _find_active(key)
    if item and (item.proposed_times != proposed or item.reason != reason):
        _fail("A punch correction is already being reviewed for this date.", 409)
    if not item:
        item = AttendanceChangeRequest(
            admin_id=actor.id, kind="correction", source_id=punch.id if punch else 0,
            day=day, original=original, leave_type=CORRECTION, reason=reason,
            proposed_times=proposed, active_key=key,
        )
        db.session.add(item)
        db.session.flush()
        _notify_assignment(actor, item)
    db.session.commit()
    return jsonify(success=True, request=_serialize(item, actor, actor)), 201


@attendance_changes.patch("/mine/<int:change_id>")
@jwt_required()
def amend_mine(change_id):
    actor = lock_attendance_employee(_actor().id)
    item = AttendanceChangeRequest.query.filter_by(id=change_id, admin_id=actor.id).with_for_update().first()
    if not item:
        _fail("Request not found.", 404)
    data = _body()
    if item.status != "Pending" or type(data.get("revision")) is not int or item.revision != data["revision"]:
        _fail("This request has already changed. Refresh before amending it.", 409)
    if item.kind == "correction":
        _fail("Withdraw and resubmit to edit a punch correction.", 409)
    source = _source(item.kind, item.source_id, actor.id, lock=True)
    day = _day(data)
    if not source or _snapshot(source) != item.original or not source.start_date <= day <= source.end_date:
        _fail("The selected date must be within the unchanged original request.", 409)
    if item.kind == "leave" and day != item.day and _punch(actor.id, item.day):
        _fail("Keep the date on which the work was recorded.", 409)
    proposed = _proposed(item.kind, data.get("leave_type"))
    if proposed == KEEP and source.status != "Approved":
        _fail("Use the original request to keep pending leave.")
    previous = {"day": item.day.isoformat(), "leave_type": item.leave_type, "reason": item.reason}
    item.day = day
    item.active_key = _active(actor.id, day)
    item.leave_type = proposed
    item.reason = _text(data, "reason", 20)
    item.revision += 1
    item.history = [*item.history, {
        "actor": actor.id, "name": _name(actor), "action": "amend",
        "previous": previous, "day": day.isoformat(), "leave_type": proposed,
        "status": item.status, "at": utc_now().isoformat(),
    }]
    manager = _manager(actor)
    if manager:
        _notify(manager.id, item, "Attendance change amended", f"{_name(actor)} · {day.isoformat()}")
    db.session.commit()
    return jsonify(success=True, request=_serialize(item, actor, actor))


@attendance_changes.post("/mine/<int:change_id>/withdraw")
@jwt_required()
def withdraw(change_id):
    actor = lock_attendance_employee(_actor().id)
    item = AttendanceChangeRequest.query.filter_by(id=change_id, admin_id=actor.id).with_for_update().first()
    if not item:
        _fail("Request not found.", 404)
    if item.status != "Pending":
        _fail("Only requests awaiting the first manager decision can be withdrawn.", 409)
    punch = _punch(actor.id, item.day)
    if item.kind == "leave" and item.original["status"] == "Approved" and punch and punch.punch_in:
        _fail("The manager must review work already recorded during approved leave.", 409)
    item.status = "Withdrawn"
    item.active_key = None
    item.revision += 1
    db.session.commit()
    return jsonify(success=True)


@attendance_changes.get("/manager")
@jwt_required()
def manager_queue():
    actor = _actor()
    query = AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.admin_id.in_(tenant_admin_ids(tenant_id_for_admin(actor))),
        AttendanceChangeRequest.status.in_(OPEN),
    )
    views = {}

    def visible(item):
        employee = db.session.get(Admin, item.admin_id)
        if not approver_levels(actor, employee):
            return False
        view = _serialize(item, employee, actor)
        if not view["can_act"]:
            return False
        views[item.id] = view
        return True

    rows, page = manager_page(query, AttendanceChangeRequest.id, visible)
    return jsonify(success=True, requests=[views[row.id] for row in rows], **page)


@attendance_changes.post("/manager/<int:change_id>")
@jwt_required()
def decide(change_id):
    actor = _actor()
    item = AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.id == change_id,
        AttendanceChangeRequest.admin_id.in_(tenant_admin_ids(tenant_id_for_admin(actor))),
    ).first()
    if not item:
        _fail("Request not found.", 404)
    employee = lock_attendance_employee(item.admin_id)
    item = AttendanceChangeRequest.query.filter_by(id=change_id).with_for_update().populate_existing().one()
    second = _second_step(item, employee)
    manager = _manager(employee, second=second)
    if not manager or manager.id != actor.id:
        _fail("Only the assigned approver for this step can make this decision.", 403)
    data = _body()
    if item.status not in OPEN or type(data.get("revision")) is not int or item.revision != data["revision"]:
        _fail("The request has changed. Refresh before deciding.", 409)
    action = data.get("action")
    if action not in ("approve", "amend", "reject", "return"):
        _fail("Choose a valid decision.")
    if second and action == "amend":
        _fail("Return the request for L1 review to change the proposal.", 409)

    correction = item.kind == "correction"
    source = None if correction else _source(item.kind, item.source_id, employee.id, lock=True)
    current = _punch_snapshot(_punch(employee.id, item.day)) if correction else (_snapshot(source) if source else None)
    prior = {"day": item.day.isoformat(), "leave_type": item.leave_type, "status": item.status,
             "proposed_times": item.proposed_times}
    note = "" if action == "approve" else _text(data, "note")
    if current != item.original:
        item.status = "Outdated"
        note = "The underlying attendance record changed. Review it before submitting a new request."
    elif action == "reject":
        item.status = "Rejected"
    elif action == "return":
        item.status = "Returned"
    else:
        if item.leave_type == REVIEW_WORK and action == "approve":
            _fail("Choose Amend and approve to specify how the recorded work affects the leave.", 409)
        if action == "amend" and correction:
            item.proposed_times = _correction_times(data, item.day)
        elif action == "amend":
            item.leave_type = _proposed(item.kind, data.get("leave_type"))
            if "day" in data:
                day = _day(data)
                if not source.start_date <= day <= source.end_date:
                    _fail("The amended date must be within the original request.")
                if item.kind == "leave" and day != item.day and _punch(employee.id, item.day):
                    _fail("Review the date on which the work was recorded.")
                item.day = day
                item.active_key = _active(employee.id, day)
        l1 = _manager(employee)
        l2 = _manager(employee, second=True)
        configured_l2 = l2_admin_id(employee)
        if configured_l2 and configured_l2 != l1.id and not l2:
            _fail("The assigned second approver is unavailable. Ask HR to correct the assignment.", 409)
        if not second and l2 and l2.id != actor.id:
            item.status = "L1 Approved"
            item.first_approver_id = actor.id
            _notify(l2.id, item, "Attendance change awaiting final approval", f"{_name(employee)} · {item.day.isoformat()}")
        elif correction:
            _refer_to_hr(item, "The assigned manager approved these punch times for attendance correction.")
            item.status = "Needs HR"
        else:
            item.status = _replace_source(item, source, employee)

    if item.status not in (*OPEN, "Needs HR"):
        item.active_key = None
    item.revision += 1
    item.history = [*item.history, {
        "actor": actor.id, "name": _name(actor), "action": action, "note": note,
        "previous": prior, "day": item.day.isoformat(), "leave_type": item.leave_type,
        "proposed_times": item.proposed_times, "status": item.status, "at": utc_now().isoformat(),
    }]
    _notify(employee.id, item, f"Attendance change · {item.status}", note or item.day.isoformat())
    if item.status == "Approved":
        from .attendance_realtime.publisher import queue_attendance_updated

        queue_attendance_updated(employee_admin_id=employee.id, attendance_date=item.day, source="attendance_change")
    db.session.commit()
    return jsonify(success=True, request=_serialize(item, employee, actor))

