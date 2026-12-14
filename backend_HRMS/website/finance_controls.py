"""Company-scoped review fingerprints and append-only payment evidence."""
import hashlib
import json
import re
from datetime import date

from sqlalchemy.exc import IntegrityError

from . import db
from .datetime_utils import IST, ensure_utc, utc_now
from .models.finance_event import FinanceEvent
from .tenant_context import get_current_tenant_id


def events(kind, record_id):
    return FinanceEvent.query.filter_by(tenant_id=get_current_tenant_id(), kind=kind, record_id=record_id)


def record(kind, record_id, action, actor, data=None, *, payment=False, reason_required=False, earliest=None):
    data = data or {}
    reason = data.get("reason") or data.get("comment") or ""
    if not isinstance(reason, str) or len(reason.strip()) > 500 or (reason_required and not reason.strip()):
        raise ValueError("Enter a reason of up to 500 characters.")
    event = FinanceEvent(tenant_id=get_current_tenant_id(), kind=kind, record_id=record_id,
                         action=action, actor_id=actor, reason=reason.strip() or None)
    if kind in ("ctc", "payroll") and action in ("approve", "reject"):
        event.review_version = data["review_version"]
    if payment:
        ref = data.get("payment_reference")
        if not isinstance(ref, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9./_-]{3,79}", ref.strip().upper()):
            raise ValueError("Enter a unique transaction reference (4–80 letters, numbers, dots, slashes, underscores or hyphens).")
        try:
            paid = date.fromisoformat(data.get("payment_date") or "")
        except (ValueError, TypeError):
            raise ValueError("Enter a valid payment date.")
        if paid > ensure_utc(utc_now()).astimezone(IST).date():
            raise ValueError("Payment date cannot be in the future.")
        if earliest and paid < earliest:
            raise ValueError(f"Payment date cannot be before {earliest.isoformat()}.")
        event.reference, event.payment_date = ref.strip().upper(), paid
    try:
        db.session.add(event)
        db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError("Payment reference already recorded. Check the payment history.") from exc
    return event


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def check_review(data, expected):
    if data.get("review_version") != expected:
        raise ValueError("Review is missing or out of date. Refresh and review the latest amounts.")


def batch_version(batch):
    rows = sorted((m.payroll_id, m.admin_id, m.payroll.to_dict() if m.payroll else None)
                  for m in batch.members if m.included)
    return fingerprint([batch.id, batch.circle, batch.emp_type, batch.month_num, batch.year,
                        batch.submitted_at, batch.submitted_by_admin_id, rows])


def validate_members(batch, *, check_roster=True):
    from .tenant_context import tenant_admin_ids
    from .models.Admin_models import Admin

    members = [m for m in batch.members if m.included]
    ids = {m.admin_id for m in members}
    if (not members or len(ids) != len(members)
            or Admin.query.filter(Admin.id.in_(tenant_admin_ids()), Admin.id.in_(ids)).count() != len(ids)):
        raise ValueError("Resolve missing or duplicate employees in this batch.")
    if check_roster:
        validate_roster(ids, batch.circle, batch.emp_type, int(batch.year), batch.month_num)
    for member in members:
        row = member.payroll
        if (not row or row.admin_id != member.admin_id or row.month_num != batch.month_num
                or str(row.year) != str(batch.year)):
            raise ValueError("Payroll membership or salary period has changed. Return for correction.")
    return members


def validate_roster(ids, circle, department, year, month):
    import calendar
    from .circle_transfer_utils import circle_on_date, preload_circle_history
    from .models.Admin_models import Admin
    from .tenant_context import tenant_admin_query

    first = date(year, month, 1)
    end = first.replace(day=calendar.monthrange(year, month)[1])
    people = tenant_admin_query().filter(Admin.id.in_(ids)).all()
    if not ids or len(people) != len(ids):
        raise ValueError("Select a valid, unique list of employees.")
    history = preload_circle_history(ids)
    for person in people:
        exit_day = person.exit_date
        if ((person.doj and person.doj > end) or (exit_day and exit_day < first)
                or ((person.is_exited or person.is_active is False) and not exit_day)):
            raise ValueError(f"Employee {person.id} was not eligible for this period.")
        assigned = circle_on_date(person, min(end, exit_day or end), history.get(person.id, []))
        if (assigned.strip().casefold() != circle.strip().casefold()
                or (person.emp_type or "").strip().casefold() != department.strip().casefold()):
            raise ValueError(f"Employee {person.id} does not belong to this department and period circle.")


def deduction_exceptions(row):
    from .models.payroll_audit_log import PayrollAuditLog
    differences = []
    for name in ("tds", "epf", "esic", "ptax", "lwf"):
        final = getattr(row, name + "_final")
        baseline = float(getattr(row, name + "_computed") or 0)
        if final is not None and abs(float(final) - baseline) > .005:
            differences.append(dict(field=name.upper(), computed=baseline, final=float(final)))
    if differences:
        audit = PayrollAuditLog.query.filter_by(payroll_id=row.id, action="deductions_update").filter(
            PayrollAuditLog.comment.isnot(None)).order_by(PayrollAuditLog.id.desc()).first()
        for entry in differences:
            entry["reason"] = audit.comment if audit else "Review legacy adjustment"
    return differences
