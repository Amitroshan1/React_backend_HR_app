"""Assigned-manager review of emergency changes to dated attendance plans."""

from calendar import monthrange
from datetime import date, datetime, timedelta

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import IntegrityError

from .manager_paging import manager_page
from . import db
from .datetime_utils import IST, utc_now
from .leave_proxy_service import LeaveProxyError, create_proxy_leave_application
from .manager_utils import resolve_manager_contact_for_employee
from .models.Admin_models import Admin
from .models.attendance import AttendanceChangeRequest, LeaveApplication, LeaveBalance, Punch, PunchSession, WorkFromHomeApplication
from .notification_service import record_notification, resolve_reminders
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


def _punch(admin_id, day, *, lock=False):
    query = Punch.query.filter_by(admin_id=admin_id, punch_date=day)
    return (query.with_for_update() if lock else query).first()


def _notify(admin_id, item, title, body, *, reminder=None):
    if admin_id:
        kind = "review" if reminder else "status"
        record_notification(admin_id, "attendance_change", title, body, item.id,
                            event=f"{kind}:{item.revision}", reminder=reminder)


def _resolve_review(item):
    resolve_reminders("attendance_change", item.id, ("review",), legacy_titles=(
        "Attendance change to review", "Attendance change amended",
    ))


def _assigned_managers(employee):
    contact = resolve_manager_contact_for_employee(employee)
    if not contact:
        return []
    manager_ids = dict.fromkeys((contact.l1_admin_id, contact.l2_admin_id, contact.l3_admin_id))
    tenant_id = tenant_id_for_admin(employee)
    managers = []
    for admin_id in manager_ids:
        if not admin_id or admin_id == employee.id:
            continue
        person = db.session.get(Admin, admin_id)
        if person and person.is_active and not person.is_exited and tenant_id_for_admin(person) == tenant_id:
            managers.append(person)
    return managers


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
        _resolve_review(item)


def _stage(employee, kind, source, day, leave_type, reason, end=None):
    end = end or day
    if leave_type == "Half Day Leave" and end != day:
        _fail("Half day leave can only cover one date.")
    key = _active(employee.id, day) if end == day else f"span:{employee.id}:{day.isoformat()}:{end.isoformat()}"
    existing = _find_active(key)
    if existing:
        if existing.kind == kind and existing.source_id == source.id and existing.leave_type == leave_type:
            return existing
        _fail("A change is already awaiting review for this date.", 409)
    overlap = AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.admin_id == employee.id,
        AttendanceChangeRequest.status.in_(OPEN),
        AttendanceChangeRequest.day <= end,
    ).all()
    if any(day <= (row.end_day or row.day) for row in overlap):
        _fail("A change is already awaiting review for this date.", 409)
    item = AttendanceChangeRequest(
        admin_id=employee.id, day=day, end_day=end, kind=kind, source_id=source.id,
        original=_snapshot(source), leave_type=leave_type, reason=reason, active_key=key,
    )
    db.session.add(item)
    db.session.flush()
    _notify_assignment(employee, item)
    _change_mail(item, employee, "submitted")
    return item


def _change_mail(item, employee, event, actor=None):
    """Tell the assigned managers, HR, and the employee."""
    try:
        from flask import current_app

        from .email import get_department_email, send_email_via_zeptomail

        start, end = _span(item)
        when = start.isoformat() if start == end else f"{start.isoformat()} to {end.isoformat()}"
        manager_emails = [manager.email for manager in _assigned_managers(employee) if manager.email]
        hr = get_department_email("Human Resource", tenant_id_for_admin(employee)) or ""
        subject = f"Attendance change {event} · {when}"
        detail = (
            f"<p><strong>{_name(employee)}</strong> · {item.leave_type}</p>"
            f"<p>Dates: {when}<br>Status: {item.status}<br>Reason: {item.reason}</p>"
        )
        if item.proposed_times:
            detail += (
                f"<p>Requested punch in: {item.proposed_times.get('punch_in')}<br>"
                f"Requested punch out: {item.proposed_times.get('punch_out')}</p>"
            )
        if actor:
            detail += f"<p>Decision by {_name(actor)}.</p>"
        sender = (current_app.config.get("ZEPTO_SENDER_EMAIL") or "").strip()
        if not sender:
            return
        if event == "submitted" and manager_emails:
            send_email_via_zeptomail(sender, subject, detail, manager_emails[0],
                                    cc_emails=[*manager_emails[1:], hr, employee.email])
        elif event == "decided" and employee.email:
            send_email_via_zeptomail(sender, subject, detail, employee.email, cc_emails=[hr, *manager_emails])
    except Exception:
        from flask import current_app
        current_app.logger.exception("Attendance change email failed for request %s", getattr(item, "id", None))


def _notify_assignment(employee, item):
    managers = _assigned_managers(employee)
    if not managers:
        _refer_to_hr(item, "Assign a reporting manager so this request can be reviewed.")
    for manager in managers:
        _notify(manager.id, item, "Attendance change to review", f"{_name(employee)} · {item.day.isoformat()}", reminder="review")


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


def _span(item):
    end = item.end_day or item.day
    return item.day, end


def _ranges(row, start, end=None):
    end = start if end is None else end
    if row.start_date < start:
        yield row.start_date, start - timedelta(days=1)
    if end < row.end_date:
        yield end + timedelta(days=1), row.end_date


def _replace_source(item, source, employee, actor, *, company=False):
    from .Human_resource import _payroll_lock_error_for_leave_range, _reverse_approved_leave_effect

    day, end = _span(item)
    proposed = item.leave_type
    if proposed == KEEP:
        if source.status != "Approved":
            _fail("Use the original leave request to approve the full pending request.", 409)
        return "Approved"
    lock_start, lock_end = (day, end) if item.kind == "wfh" else (source.start_date, source.end_date)
    payroll_lock = _payroll_lock_error_for_leave_range(employee.id, lock_start, lock_end)
    if payroll_lock:
        if company:
            _fail(payroll_lock, 409)
        _refer_to_hr(item, "The manager approved this change. Payroll is locked. Review and reconcile the affected period.")
        return "Needs HR"
    cursor = day
    while cursor <= end:
        punch = _punch(employee.id, cursor)
        if punch and punch.punch_in and proposed in ("Casual Leave", "Privilege Leave"):
            _fail("Work is recorded for this date. Choose half-day leave or another applicable outcome.", 409)
        if punch and punch.punch_in and not punch.punch_out:
            _fail("Wait until the employee punches out before changing leave for this date.", 409)
        if punch and punch.punch_out and proposed == "Half Day Leave" and cursor == day:
            from .attendance_engine import punch_work_seconds
            from .work_schedule import rules_on

            if punch_work_seconds(punch) >= rules_on(cursor, tenant_id_for_admin(employee))["full_hours"] * 3600:
                _fail("A full workday is recorded. Choose an outcome without a new leave deduction.", 409)
        cursor += timedelta(days=1)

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
            if not company:
                _refer_to_hr(item, "The manager approved this change. HR must reconcile the original leave balance and any credits.")
                return "Needs HR"
            # Company/HR path: proceed after the linked query / manual reconciliation.

    if item.kind == "wfh" and proposed == "Half Day Leave" and day == end:
        # The same day's WFH authorization still covers the working portion.
        new_leave, _, _ = create_proxy_leave_application(
            admin_id=employee.id, leave_type=proposed, start_date=day, end_date=day,
            reason=item.reason, status="Approved", ignore_wfh_id=source.id,
        )
        _record_converted_leave(item, new_leave, actor)
        return "Approved"

    ranges = list(_ranges(source, day, end))
    replacement_sources = []
    before_status = source.status
    source.status = "Cancelled"
    if item.kind == "wfh":
        for piece_start, piece_end in ranges:
            new_source = WorkFromHomeApplication(
                admin_id=employee.id, start_date=piece_start, end_date=piece_end, reason=source.reason,
                status="Approved", final_approved_at=source.final_approved_at,
                created_at=source.created_at, decision_history=source.decision_history,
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

        for piece_start, piece_end in ranges:
            working_days, _ = _compute_working_and_sandwich_days(
                emp_type=employee.emp_type or "", start_date=piece_start, end_date=piece_end,
                tenant_id=tenant_id_for_admin(employee), circle=circle_on_date(employee, piece_start),
                admin_id=employee.id,
            )
            if working_days == 0:
                continue
            new_source, _, _ = create_proxy_leave_application(
                admin_id=employee.id, leave_type=source.leave_type, start_date=piece_start, end_date=piece_end,
                reason=source.reason, status="Approved" if before_status == "Approved" else "Pending",
                applied_by_admin_id=source.applied_by_admin_id, applied_on_behalf=source.applied_on_behalf,
            )
            new_source.final_approved_at = source.final_approved_at if before_status == "Approved" else None
            new_source.created_at = source.created_at
            new_source.decision_history = source.decision_history
            replacement_sources.append(new_source)
    if proposed != CANCEL:
        new_leave, _, _ = create_proxy_leave_application(
            admin_id=employee.id, leave_type=proposed, start_date=day, end_date=end,
            reason=item.reason, status="Approved",
        )
        _record_converted_leave(item, new_leave, actor)
    _rebase_other_changes(item, replacement_sources)
    return "Approved"


def _record_converted_leave(item, new_leave, actor):
    from .leave_two_step import record_request_decision

    new_leave.final_approved_at = utc_now()
    record_request_decision(new_leave, actor, "approve", "Attendance change", stamp=new_leave.final_approved_at)
    db.session.flush()
    item.original = {**item.original, "result_leave_id": new_leave.id}


def _rebase_other_changes(item, replacement_sources):
    db.session.flush()
    siblings = AttendanceChangeRequest.query.filter_by(admin_id=item.admin_id, kind=item.kind, source_id=item.source_id).filter(
        AttendanceChangeRequest.id != item.id, AttendanceChangeRequest.status.in_(OPEN),
    )
    for sibling in siblings:
        replacement = next(
            (row for row in replacement_sources if row.start_date <= sibling.day <= row.end_date), None,
        )
        if replacement:
            original_source_id = sibling.original.get("original_source_id", sibling.source_id)
            sibling.source_id = replacement.id
            sibling.original = {**_snapshot(replacement), "original_source_id": original_source_id}
            sibling.status = "Pending"
            sibling.first_approver_id = None
        else:
            sibling.status = "Outdated"
            sibling.active_key = None
        sibling.revision += 1


def _correction_sessions(punch, *, lock=False):
    if punch is None:
        return []
    query = PunchSession.query.filter_by(punch_id=punch.id).order_by(PunchSession.clock_in, PunchSession.id)
    return (query.with_for_update() if lock else query).all()


def _validate_session_boundaries(sessions, start, end):
    intervals = [(start, end)]
    if len(sessions) > 1:
        first, last = sessions[0], sessions[-1]
        if (
            any(session.clock_out is None for session in sessions[:-1])
            or start >= first.clock_out
            or end <= last.clock_in
            or any(session.clock_out > end for session in sessions[:-1])
        ):
            _fail("The new times conflict with other recorded sessions. Ask HR to correct the individual sessions.")
        intervals = [(start, first.clock_out), (last.clock_in, end)]
    return intervals


def _neighbor_intervals(employee_id, neighbor):
    """Recorded (in, out) pairs that start on the neighbouring attendance date."""
    for punch in Punch.query.filter_by(admin_id=employee_id, punch_date=neighbor).all():
        sessions = _correction_sessions(punch)
        pairs = ([(s.clock_in, s.clock_out) for s in sessions] if sessions
                 else [(punch.punch_in, punch.punch_out)])
        for start, end in pairs:
            # Skip legacy rows whose punch-in belongs to another date.
            if start and start.date() == neighbor:
                yield start, end


def _validate_other_attendance_dates(employee_id, day, intervals):
    """Only overnight shifts can cross into the selected date, so check the adjacent days."""
    previous, following = day - timedelta(days=1), day + timedelta(days=1)
    conflicts = []
    for start, end in _neighbor_intervals(employee_id, previous):
        if end and any(start < clock_out and end > clock_in for clock_in, clock_out in intervals):
            conflicts.append((previous, start, end))
    overnight = [(clock_in, clock_out) for clock_in, clock_out in intervals if clock_out.date() > day]
    if overnight:
        for start, end in _neighbor_intervals(employee_id, following):
            if any(start < clock_out and (end is None or end > clock_in) for clock_in, clock_out in overnight):
                conflicts.append((following, start, end))
    if conflicts:
        conflict_day, conflict_in, conflict_out = min(conflicts, key=lambda row: row[1])
        out = f"{conflict_out:%d %b %Y %H:%M}" if conflict_out else "missing punch-out"
        _fail(f"The corrected times overlap the attendance record for {conflict_day:%d %b %Y} "
              f"({conflict_in:%d %b %Y %H:%M} to {out}, IST).")


def _apply_punch_correction(item, employee, *, closed_by="manager"):
    from .punch_aggregate import recompute_punch_aggregate
    from .punch_auto_close import SESSION_CAP_SEC

    punch = _punch(employee.id, item.day)
    sessions = _correction_sessions(punch, lock=True)
    times = _correction_proposal(item.proposed_times, item.day, employee.id, punch, sessions)
    if punch is None:
        punch = Punch(admin_id=employee.id, punch_date=item.day)
        db.session.add(punch)
        db.session.flush()
    if not sessions:
        session = PunchSession(punch_id=punch.id, clock_in=datetime.fromisoformat(times["punch_in"]))
        db.session.add(session)
        sessions = [session]

    if "sessions" in times:
        edits = zip(sessions, times["sessions"])
    elif len(sessions) == 1:
        edits = [(sessions[0], times)]
    else:
        edits = [
            (sessions[0], {**_session_snapshot(sessions[0]), "punch_in": times["punch_in"]}),
            (sessions[-1], {**_session_snapshot(sessions[-1]), "punch_out": times["punch_out"]}),
        ]
    for session, edit in edits:
        start, finish = (datetime.fromisoformat(edit[key]) for key in ("punch_in", "punch_out"))
        changed = (session.clock_in, session.clock_out) != (start, finish)
        if session.clock_out != finish:
            session.auto_punched_out = False
            session.closed_by = closed_by
        if changed:
            session.clock_in, session.clock_out = start, finish
            if (finish - start).total_seconds() > SESSION_CAP_SEC:
                session.extended_hours_reason = item.reason
    recompute_punch_aggregate(punch)


def _serialize(item, employee, actor, *, managers=None):
    if item.status not in OPEN:
        managers = []
    elif managers is None:
        managers = _assigned_managers(employee)
    can_act = any(manager.id == actor.id for manager in managers)
    punch = _punch(employee.id, item.day)
    ticket = db.session.get(Query, item.support_query_id) if item.support_query_id else None
    original = item.original if isinstance(item.original, dict) else {}
    return {
        "id": item.id, "employee": _name(employee), "day": item.day.isoformat(),
        "end_day": (item.end_day or item.day).isoformat(),
        "kind": item.kind, "source_id": item.source_id, "original": original,
        "leave_type": item.leave_type, "reason": item.reason, "status": item.status,
        "revision": item.revision, "approver": ", ".join(_name(manager) for manager in managers) or None,
        "can_act": can_act,
        "can_amend": can_act,
        "requires_outcome": item.leave_type == REVIEW_WORK,
        "date_fixed": bool(item.kind == "leave" and punch and punch.punch_in),
        "can_withdraw": item.status == "Pending" and not (
            item.kind == "leave" and original.get("status") == "Approved" and punch and punch.punch_in
        ),
        "support_query_id": item.support_query_id, "support_status": ticket.status if ticket else None,
        "history": item.history,
        "proposed_times": item.proposed_times, **_punch_snapshot(punch, _correction_sessions(punch) if item.kind == "correction" else None),
    }


IN_REVIEW = (*OPEN, "Needs HR")


def _page_limit():
    raw = request.args.get("limit")
    if raw in (None, "", "5"):
        return 5
    if raw == "10":
        return 10
    _fail("Load 5 or 10 requests at a time.")


def _month_bounds():
    today = date.today()
    raw_month, raw_year = request.args.get("month"), request.args.get("year")
    try:
        month = int(raw_month) if raw_month else today.month
        year = int(raw_year) if raw_year else today.year
    except (TypeError, ValueError):
        _fail("Choose a valid month and year.")
    if not 1 <= month <= 12 or not 2000 <= year <= 2100:
        _fail("Choose a valid month and year.")
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def _overlapping_month(query, start, end):
    span_end = db.func.coalesce(AttendanceChangeRequest.end_day, AttendanceChangeRequest.day)
    return query.filter(AttendanceChangeRequest.day <= end, span_end >= start)


def _status_filter(query, status):
    if status in (None, "", "all"):
        return query
    if status == "open":
        return query.filter(AttendanceChangeRequest.status.in_(IN_REVIEW))
    if status == "approved":
        return query.filter(AttendanceChangeRequest.status == "Approved")
    if status == "rejected":
        return query.filter(AttendanceChangeRequest.status == "Rejected")
    _fail("Choose a valid status.")


def _month_summary(query):
    grouped = query.order_by(None).with_entities(
        AttendanceChangeRequest.status, db.func.count(),
    ).group_by(AttendanceChangeRequest.status).all()
    counts = {status: int(count) for status, count in grouped}
    return {
        "all": sum(counts.values()),
        "open": sum(count for status, count in counts.items() if status in IN_REVIEW),
        "approved": counts.get("Approved", 0),
        "rejected": counts.get("Rejected", 0),
    }


def _paged(query, actor, *, company_queue=False):
    rows, page = manager_page(query, AttendanceChangeRequest.id, lambda item: True, page_size=_page_limit())
    serialized = []
    approval_role = _company_approval_role(actor) if company_queue else None
    for item in rows:
        employee = db.session.get(Admin, item.admin_id)
        if employee:
            row = _serialize(item, employee, actor)
            if company_queue and item.status in IN_REVIEW:
                block_reason = _company_decision_block(item, actor, approval_role)
                row["can_company_reject"] = block_reason is None
                row["can_company_approve"] = block_reason is None and item.leave_type != REVIEW_WORK
                row["company_decision_block"] = block_reason
                if block_reason is None and item.leave_type == REVIEW_WORK:
                    row["company_approval_block"] = "The assigned manager must select a leave outcome before approval."
            serialized.append(row)
    return serialized, page


def _company_approval_role(actor):
    from .module_access import operation_allowed, role_default
    from .plan_features import can_access_hr_operations, is_hr_department

    if not (
        can_access_hr_operations()
        and role_default(actor, "hr")
        and operation_allowed("hr", protected=True)
    ):
        return None
    return "HR" if is_hr_department(actor.emp_type) else "Admin"


def _company_decision_block(item, actor, role):
    if item.admin_id == actor.id:
        return "Another HR reviewer must decide your own request."
    if role is None:
        return "Your HR access is view-only for attendance decisions."
    # "Needs HR" is decidable by company HR (approve when unlocked / reject always).
    return None


@attendance_changes.get("/company")
@jwt_required()
def company_queue():
    from .plan_features import can_access_hr_operations

    actor = _actor()
    if not can_access_hr_operations():
        _fail("Only HR can view attendance change requests.", 403)
    tenant_id = tenant_id_for_admin(actor)
    start, end = _month_bounds()
    base = _overlapping_month(AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.admin_id.in_(tenant_admin_ids(tenant_id)),
    ), start, end)
    rows, page = _paged(_status_filter(base, request.args.get("status")), actor, company_queue=True)
    return jsonify(success=True, requests=rows, summary=_month_summary(base), **page)


@attendance_changes.errorhandler(LeaveProxyError)
def _error(error):
    db.session.rollback()
    return jsonify(success=False, message=error.message), error.status_code


@attendance_changes.errorhandler(IntegrityError)
def _conflict(error):
    db.session.rollback()
    return jsonify(success=False, message="The request changed. Refresh and try again."), 409


@attendance_changes.errorhandler(Exception)
def _unexpected(error):
    from werkzeug.exceptions import HTTPException

    if isinstance(error, HTTPException):
        return jsonify(success=False, message=error.description or "Request failed."), error.code
    db.session.rollback()
    current_app.logger.exception("attendance change request failed")
    return jsonify(success=False, message="Could not load attendance change requests. Refresh and try again."), 500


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
        query = AttendanceChangeRequest.query.filter_by(admin_id=actor.id)
        kind = request.args.get("kind")
        if kind in ("leave", "wfh"):
            query = query.filter_by(kind=kind)
        items = query.order_by(AttendanceChangeRequest.id.desc()).limit(7 if kind in ("leave", "wfh") else 100).all()
        return jsonify(success=True, requests=[_serialize(item, actor, actor) for item in items])

    actor = lock_attendance_employee(actor.id)
    data = _body()
    kind = data.get("kind")
    if kind not in ("wfh", "leave") or type(data.get("source_id")) is not int:
        _fail("Choose an existing leave or WFH request.")
    day = _day(data)
    source = _source(kind, data["source_id"], actor.id, lock=True)
    valid_states = ("Approved",) if kind == "wfh" else LEAVE_STATES
    end = _day({"day": data.get("end_day")}) if data.get("end_day") else day
    if end < day or source is None or source.status not in valid_states or not source.start_date <= day <= end <= source.end_date:
        _fail("The selected dates are outside an eligible request.", 404)
    if kind == "leave" and source.status != "Approved" and data.get("leave_type") == KEEP:
        _fail("Use the original request to keep pending leave.")
    item = _stage(actor, kind, source, day, _proposed(kind, data.get("leave_type")), _text(data, "reason"), end)
    db.session.commit()
    return jsonify(success=True, request=_serialize(item, actor, actor)), 201


@attendance_changes.get("/mine/history")
@jwt_required()
def employee_history():
    actor = _actor()
    start, end = _month_bounds()
    rows, page = manager_page(
        _overlapping_month(AttendanceChangeRequest.query.filter_by(admin_id=actor.id), start, end),
        AttendanceChangeRequest.id,
        lambda item: True,
        page_size=_page_limit(),
    )
    return jsonify(success=True, requests=[_serialize(item, actor, actor) for item in rows], **page)


@attendance_changes.get("/mine/punch-preview")
@jwt_required()
def employee_punch_preview():
    actor = _actor()
    day = _day(request.args)
    punch = _punch(actor.id, day)
    return jsonify(success=True, punch=_punch_snapshot(punch, _correction_sessions(punch)))


def _session_snapshot(session):
    return {"id": session.id, "punch_in": session.clock_in.isoformat(),
            "punch_out": session.clock_out.isoformat() if session.clock_out else None}


def _punch_snapshot(punch, sessions=None):
    return {
        "punch_in": punch.punch_in.isoformat() if punch and punch.punch_in else None,
        "punch_out": punch.punch_out.isoformat() if punch and punch.punch_out else None,
        "work_hours": str(punch.today_work or "") if punch else "",
        **({"sessions": [_session_snapshot(session) for session in sessions]} if sessions is not None else {}),
    }


def _correction_times(data, day, *, infer_overnight=True):
    try:
        values = [data.get(field) for field in ("punch_in", "punch_out")]
        if any(not isinstance(value, str) or "T" not in value for value in values):
            raise ValueError
        start, end = map(datetime.fromisoformat, values)
    except (TypeError, ValueError):
        _fail("Enter both actual punch times in IST.")
    if start.tzinfo is not None or end.tzinfo is not None:
        _fail("Enter local IST punch times without a timezone offset.")
    if start.date() != day:
        _fail("Punch-in must be on the affected attendance date. For an overnight shift, select the date you started.")
    if infer_overnight and end.date() == day and end < start and day < date.max:
        end += timedelta(days=1)
    if end <= start:
        _fail("Punch-out must be after punch-in.")
    if end > datetime.now(IST).replace(tzinfo=None):
        _fail("Punch times cannot be in the future. Check the punch-out date and time.")
    return {"punch_in": start.isoformat(), "punch_out": end.isoformat()}


def _correction_proposal(data, day, employee_id, punch, sessions):
    if "sessions" not in data:
        proposal = _correction_times(data, day)
        start, end = (datetime.fromisoformat(proposal[key]) for key in ("punch_in", "punch_out"))
        if (end.date() - day).days > 1:
            _fail("Punch-out must be on the affected date or the following day.")
        intervals = _validate_session_boundaries(sessions, start, end)
        _validate_other_attendance_dates(employee_id, day, intervals)
        return proposal

    proposed = data["sessions"]
    ids = [session.id for session in sessions] or [None]
    if not isinstance(proposed, list) or len(proposed) != len(ids) or any(
        not isinstance(row, dict) or "id" not in row or
        (row["id"] is not None and type(row["id"]) is not int) or row["id"] != expected_id
        for row, expected_id in zip(proposed, ids)
    ):
        _fail("The recorded sessions changed. Reload the affected date and try again.", 409)
    edits, intervals = [], []
    for index, row in enumerate(proposed):
        times = _correction_times(row, day, infer_overnight=False)
        start, end = (datetime.fromisoformat(times[key]) for key in ("punch_in", "punch_out"))
        if not sessions and not (punch and punch.punch_in) and end.date() != day:
            _fail("For a missing record, both punches must be on the affected date.")
        if (end.date() - day).days > 1:
            _fail("Punch-out must be on the affected date or the following day.")
        if intervals and start <= intervals[-1][1]:
            _fail(f"Session {index + 1} must start after session {index} ends.")
        edits.append({"id": row["id"], **times})
        intervals.append((start, end))
    _validate_other_attendance_dates(employee_id, day, intervals)
    from .punch_aggregate import seconds_to_hms_str

    return {
        "punch_in": edits[0]["punch_in"], "punch_out": edits[-1]["punch_out"],
        "sessions": edits,
        "work_hours": seconds_to_hms_str(sum(int((end - start).total_seconds()) for start, end in intervals)),
    }


@attendance_changes.post("/mine/punch-correction")
@jwt_required()
def request_punch_correction():
    actor = lock_attendance_employee(_actor().id)
    data = _body()
    day = _day(data)
    reason = _text(data, "reason")
    punch = _punch(actor.id, day, lock=True)
    sessions = _correction_sessions(punch, lock=True)
    proposed = _correction_proposal(data, day, actor.id, punch, sessions)
    original = _punch_snapshot(punch, sessions if "sessions" in proposed else None)
    unchanged = (
        original["sessions"] == proposed["sessions"] if sessions and "sessions" in proposed
        else all(original[field] == proposed[field] for field in ("punch_in", "punch_out"))
    )
    if unchanged:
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
        _change_mail(item, actor, "submitted")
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
    item.reason = _text(data, "reason")
    item.revision += 1
    item.history = [*item.history, {
        "actor": actor.id, "name": _name(actor), "action": "amend",
        "previous": previous, "day": day.isoformat(), "leave_type": proposed,
        "status": item.status, "at": utc_now().isoformat(),
    }]
    _resolve_review(item)
    for manager in _assigned_managers(actor):
        _notify(manager.id, item, "Attendance change amended", f"{_name(actor)} · {day.isoformat()}", reminder="review")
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
    _resolve_review(item)
    db.session.commit()
    return jsonify(success=True)


def _manager_change_query(actor):
    return AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.admin_id.in_(tenant_admin_ids(tenant_id_for_admin(actor))),
    )


def count_pending_attendance_changes(actor):
    employee_id = AttendanceChangeRequest.admin_id
    pending_by_employee = _manager_change_query(actor).filter(
        AttendanceChangeRequest.status.in_(OPEN),
    ).with_entities(employee_id, db.func.count()).group_by(employee_id)
    return sum(
        count for admin_id, count in pending_by_employee
        if any(manager.id == actor.id for manager in _assigned_managers(db.session.get(Admin, admin_id)))
    )


@attendance_changes.get("/manager")
@jwt_required()
def manager_queue():
    actor = _actor()
    status = request.args.get("status", "pending").strip().lower()
    query = _manager_change_query(actor)
    if status == "pending":
        query = query.filter(AttendanceChangeRequest.status.in_(OPEN))
    else:
        query = _status_filter(query, status)
    assignments = {}

    def employee_and_managers(admin_id):
        if admin_id not in assignments:
            employee = db.session.get(Admin, admin_id)
            assignments[admin_id] = (employee, _assigned_managers(employee))
        return assignments[admin_id]

    def visible(item):
        _, managers = employee_and_managers(item.admin_id)
        return any(manager.id == actor.id for manager in managers)

    rows, page = manager_page(query, AttendanceChangeRequest.id, visible)
    requests = []
    for row in rows:
        employee, managers = employee_and_managers(row.admin_id)
        requests.append(_serialize(row, employee, actor, managers=managers))
    return jsonify(success=True, requests=requests, **page)


@attendance_changes.post("/manager/<int:change_id>")
@jwt_required()
def decide(change_id):
    return _decide(change_id, _actor())


@attendance_changes.post("/company/<int:change_id>/approve", defaults={"action": "approve"})
@attendance_changes.post("/company/<int:change_id>/reject", defaults={"action": "reject"})
@jwt_required()
def company_decide(change_id, action):
    actor = _actor()
    role = _company_approval_role(actor)
    if role is None:
        _fail("Your HR access does not allow attendance decisions.", 403)
    return _decide(change_id, actor, company_role=role, company_action=action)


def _decide(change_id, actor, *, company_role=None, company_action=None):
    company = company_role is not None
    item = AttendanceChangeRequest.query.filter(
        AttendanceChangeRequest.id == change_id,
        AttendanceChangeRequest.admin_id.in_(tenant_admin_ids(tenant_id_for_admin(actor))),
    ).first()
    if not item:
        _fail("Request not found.", 404)
    employee = lock_attendance_employee(item.admin_id)
    item = AttendanceChangeRequest.query.filter_by(id=change_id).with_for_update().populate_existing().one()
    if company:
        block_reason = _company_decision_block(item, actor, company_role)
        if block_reason:
            _fail(block_reason, 403 if employee.id == actor.id else 409)
    elif not any(manager.id == actor.id for manager in _assigned_managers(employee)):
        _fail("Only an assigned reporting manager can make this decision.", 403)
    data = _body()
    allowed_statuses = (*OPEN, "Needs HR") if company else OPEN
    if item.status not in allowed_statuses or type(data.get("revision")) is not int or item.revision != data["revision"]:
        _fail("The request has changed. Refresh before deciding.", 409)
    action = company_action if company else data.get("action")
    if action not in ("approve", "amend", "reject", "return"):
        _fail("Choose a valid decision.")

    correction = item.kind == "correction"
    source = None if correction else _source(item.kind, item.source_id, employee.id, lock=True)
    if correction:
        punch = _punch(employee.id, item.day, lock=True)
        sessions = _correction_sessions(punch, lock=True)
        current = _punch_snapshot(punch, sessions if "sessions" in item.original else None)
    else:
        current = _snapshot(source) if source else None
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
            if company:
                _fail("The assigned manager must select an outcome for the recorded work before approval.", 409)
            _fail("Choose Amend and approve to specify how the recorded work affects the leave.", 409)
        if action == "amend" and correction:
            item.proposed_times = _correction_proposal(data, item.day, employee.id, punch, sessions)
            if "sessions" in item.proposed_times:
                item.original = _punch_snapshot(punch, sessions)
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
        if correction:
            from .Human_resource import _payroll_lock_error_for_leave_range

            if _payroll_lock_error_for_leave_range(employee.id, item.day, item.day):
                if company:
                    _fail("Payroll is locked for this date. The punch correction cannot be applied.", 409)
                _refer_to_hr(item, "The assigned manager approved these punch times. Payroll is locked, so HR must apply them.")
                item.status = "Needs HR"
            else:
                _apply_punch_correction(item, employee, closed_by="hr" if company else "manager")
                item.status = "Approved"
        else:
            item.status = _replace_source(item, source, employee, actor, company=company)

    if item.status not in (*OPEN, "Needs HR"):
        item.active_key = None
    item.revision += 1
    item.history = [*item.history, {
        "actor": actor.id, "name": _name(actor), "actor_role": company_role or "Manager",
        "action": action, "note": note, "previous": prior, "day": item.day.isoformat(), "leave_type": item.leave_type,
        "proposed_times": item.proposed_times, "status": item.status, "at": utc_now().isoformat(),
    }]
    if item.status not in OPEN:
        _resolve_review(item)
    _notify(employee.id, item, f"Attendance change · {item.status}", note or item.day.isoformat())
    if item.status == "Approved":
        from .attendance_realtime.publisher import queue_attendance_updated

        queue_attendance_updated(employee_admin_id=employee.id, attendance_date=item.day, source="attendance_change")
    db.session.commit()
    if item.status in ("Approved", "Rejected"):
        _change_mail(item, employee, "decided", actor)
    return jsonify(success=True, request=_serialize(item, employee, actor))

