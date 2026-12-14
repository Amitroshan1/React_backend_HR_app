"""Review historical current-employer payroll without issuing a second payslip."""
import calendar
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import jsonify, request

from . import db, money_vault
from .datetime_utils import utc_now
from .finance_controls import record, fingerprint, check_review
from .models.Admin_models import Admin
from .models.monthly_payroll import MonthlyPayroll
from .models.payroll_opening import PayrollOpening
from .payroll_batch_service import month_is_closed, assert_row_not_batch_frozen
from .payroll_tds_service import financial_year_for_calendar_month, recalculate_payroll_tds_for_financial_year
from .tenant_context import tenant_admin_query, get_current_tenant_id, current_admin


def amounts(data):
    result = {}
    for key in ("gross", "pf", "pt", "tds"):
        try:
            value = Decimal(str(data.get(key)))
            if not value.is_finite() or value < 0 or value > 999999999 or value != value.quantize(Decimal("0.01")):
                raise ValueError
        except (InvalidOperation, ValueError):
            raise ValueError(f"Enter a non-negative {key} amount with up to two decimal places.")
        result[key] = float(value)
    if round(result["pf"] + result["pt"] + result["tds"], 2) > result["gross"]:
        raise ValueError("Opening deductions exceed earnings.")
    return result


def validate_period(employee, period):
    from .models.fnf_settlement import FnfSettlement
    last = period.replace(day=calendar.monthrange(period.year, period.month)[1])
    if (not month_is_closed(period.year, period.month) or (employee.doj and employee.doj > last)
            or (employee.exit_date and employee.exit_date < period)):
        raise ValueError("Select a completed month within this employment.")
    row = MonthlyPayroll.query.filter_by(admin_id=employee.id, year=str(period.year),
                                         month_num=period.month).with_for_update().first()
    if row:
        assert_row_not_batch_frozen(row)
        if row.status != "draft":
            raise ValueError("This period already has payroll in progress or paid.")
    if FnfSettlement.query.filter_by(admin_id=employee.id).filter(
            FnfSettlement.last_working_day.between(period, last), FnfSettlement.status != "draft").first():
        raise ValueError("Reconcile the exit settlement before recording opening pay.")


def serialize(row, employee):
    data = dict(id=row.id, employee=employee.first_name, emp_id=employee.emp_id,
                period=str(row.period)[:7], status=row.status, submitted_by=row.submitted_by,
                submitted_at=row.submitted_at.isoformat(), **row.amounts())
    from .finance_controls import events, FinanceEvent
    note = events("opening", row.id).order_by(FinanceEvent.id.desc()).first()
    data["reason"] = note.reason if note else None
    return dict(data, review_version=fingerprint(data))


def opening_queue(finance=False):
    actor = current_admin()
    tid = get_current_tenant_id()
    if not actor:
        return jsonify(success=False, message="Access denied"), 403
    query = PayrollOpening.query.filter_by(tenant_id=tid)
    if request.method == "GET":
        page = max(request.args.get("page", 1, type=int), 1)
        if finance:
            query = query.filter_by(status="pending")
        rows = query.order_by(PayrollOpening.id.desc()).offset((page-1)*25).limit(26).all()
        staff = {e.id:e for e in tenant_admin_query().filter(
            Admin.id.in_([r.admin_id for r in rows])).all()}
        return jsonify(success=True, items=[serialize(r, staff[r.admin_id]) for r in rows[:25] if r.admin_id in staff],
                       has_more=len(rows)>25)
    data = request.get_json(silent=True) or {}
    try:
        if finance:
            target = query.filter_by(id=int(data.get("id", 0))).with_entities(PayrollOpening.admin_id).first()
            employee = tenant_admin_query().filter_by(id=target.admin_id).with_for_update().first() if target else None
        else:
            employee = tenant_admin_query().filter_by(emp_id=str(data.get("emp_id") or "").strip()).with_for_update().first()
        if not employee:
            return jsonify(success=False, message="Employee or opening balance not found."), 404
        if employee.id == actor.id:
            return jsonify(success=False, message="Another reviewer must handle your own opening pay."), 403
        if finance:
            row = query.filter_by(id=int(data["id"])).with_for_update().first()
            if row.submitted_by == actor.id:
                return jsonify(success=False, message="An independent Finance reviewer is required."), 403
            action = data.get("action")
            if row.status != "pending" or action not in ("approve","reject"):
                raise ValueError("Select an outstanding opening entry and a valid decision.")
            check_review(data, serialize(row, employee)["review_version"])
            if action == "approve":
                validate_period(employee, row.period)
            row.status = "approved" if action == "approve" else "rejected"
            record("opening", row.id, action, actor.id, data, reason_required=action == "reject")
            if action == "approve":
                fy = financial_year_for_calendar_month(row.period.year, row.period.month)
                recalculate_payroll_tds_for_financial_year(employee.id, fy)
        else:
            period = date.fromisoformat(str(data.get("period")) + "-01")
            validate_period(employee, period)
            values = amounts(data)
            row = query.filter_by(admin_id=employee.id, period=period).with_for_update().first()
            if row and row.status != "rejected":
                raise ValueError("An opening entry already exists for this period.")
            if not row:
                row = PayrollOpening(tenant_id=tid, admin_id=employee.id, period=period)
            row.snapshot = values
            row.submitted_by, row.submitted_at, row.status = actor.id, utc_now(), "pending"
            money_vault.pack_json_attr(row, "snapshot")
            db.session.add(row)
            db.session.flush()
            record("opening", row.id, "submitted", actor.id, data, reason_required=True)
        db.session.commit()
        return jsonify(success=True)
    except (ValueError, TypeError, OverflowError) as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 409
