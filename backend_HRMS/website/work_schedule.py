"""Effective-dated company attendance rules and department Saturday schedules."""
from calendar import monthrange
from datetime import date, datetime, timedelta
import json

from flask import has_app_context

from . import company_settings, db
from .datetime_utils import IST, isoformat_api, utc_now

NAMESPACE = "work_schedule"
DEFAULT_RULES = {
    "target_hours": 9, "full_hours": 8, "half_hours": 4,
    "sandwich": True, "sandwich_paid_leave": False,
    "paid_weekly_off": True, "paid_holiday": True,
}


def rules_on(day, tenant_id=None):
    return {**DEFAULT_RULES, **(schedule_on(day, tenant_id) or {}).get("rules", {})}


def _validate_rules(rules):
    if not isinstance(rules, dict) or rules.keys() != DEFAULT_RULES.keys():
        raise ValueError("Provide all attendance settings.")
    for key, default in DEFAULT_RULES.items():
        value = rules[key]
        if type(default) is bool:
            if type(value) is not bool:
                raise ValueError("Choose an option for each payroll rule.")
        elif type(value) not in (int, float) or not 0 < value <= 24 or value * 4 != int(value * 4):
            raise ValueError("Hours must be positive, up to 24, in 15-minute steps.")
    if not rules["half_hours"] < rules["full_hours"] <= rules["target_hours"]:
        raise ValueError("Half-day hours must be below full-day hours. Full-day hours cannot exceed the target.")
    return rules


def department_key(value):
    return " ".join(str(value or "").split()).casefold()


def legacy_saturday_working(emp_type):
    return department_key(emp_type) in ("human resource", "human resources", "hr", "account", "accounts")


def versions_for(tenant_id):
    if not has_app_context():
        return []
    data = company_settings.stored_settings(NAMESPACE, company_settings.settings_tenant_id(tenant_id))
    return (data or {}).get("versions", [])


def schedule_on(day, tenant_id=None):
    return next((entry for entry in reversed(versions_for(tenant_id))
                 if entry["effective_on"] <= day.isoformat()), None)


def saturday_working(day, emp_type, tenant_id=None):
    schedule = schedule_on(day, tenant_id)
    return (schedule or {}).get("departments", {}).get(department_key(emp_type), legacy_saturday_working(emp_type))


def is_weekly_off(day, emp_type, tenant_id=None):
    return day.weekday() == 6 or (day.weekday() == 5 and not saturday_working(day, emp_type, tenant_id))


def dates_in_span(start, end):
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def _next_month():
    now = datetime.now(IST).date()
    return (now.replace(day=28) + timedelta(days=4)).replace(day=1)


def _departments(tenant_id):
    from .cache import active_master_names
    from .models.Admin_models import Admin
    from .tenant_context import tenant_admin_query

    names = list(active_master_names(tenant_id, "department"))
    names.extend(value for (value,) in tenant_admin_query(tenant_id).with_entities(Admin.emp_type).distinct())
    return {department_key(name): name.strip() for name in names if department_key(name)}


def _first_open_month(tenant_id):
    from .models.monthly_payroll import MonthlyPayroll
    from .models.payroll_batch import PayrollBatch, FROZEN_BATCH_STATUSES
    from .tenant_context import tenant_admin_ids

    candidates = [_next_month()]
    locked_batches = PayrollBatch.query.filter(
        PayrollBatch.tenant_id == tenant_id, PayrollBatch.status.in_(FROZEN_BATCH_STATUSES),
    )
    locked_payroll = MonthlyPayroll.query.filter(
        MonthlyPayroll.admin_id.in_(tenant_admin_ids(tenant_id)),
        MonthlyPayroll.status.in_(("reviewed", "paid", "locked", "approved", "payslips_issued")),
    )
    for query, model in ((locked_batches, PayrollBatch), (locked_payroll, MonthlyPayroll)):
        periods = query.with_entities(model.year, model.month_num).filter(
            model.month_num.between(1, 12),
            model.year.between(str(candidates[0].year), "9998"),
        ).distinct().order_by(model.year.desc(), model.month_num.desc())
        for period in periods:
            year = str(period.year or "").strip()
            if len(year) != 4 or not year.isascii() or not year.isdecimal():
                continue
            end = date(int(year), period.month_num, 28)
            candidates.append((end + timedelta(days=4)).replace(day=1))
            break
    return max(candidates)


def describe_schedule(tenant_id):
    today = datetime.now(IST).date()
    versions = versions_for(tenant_id)
    next_month = _first_open_month(tenant_id)
    if versions:
        next_month = max(next_month, date.fromisoformat(versions[-1]["effective_on"]))
    next_schedule = schedule_on(next_month, tenant_id)
    return {
        "version": len(versions),
        "rules": rules_on(next_month, tenant_id),
        "current_rules": rules_on(today, tenant_id),
        "effective_month": next_month.strftime("%Y-%m"),
        "departments": [
            {"key": key, "name": name, "current": saturday_working(today, name, tenant_id),
             "working": saturday_working(next_month, name, tenant_id)}
            for key, name in sorted(_departments(tenant_id).items())
        ],
        "scheduled_on": next_schedule["effective_on"] if next_schedule and next_schedule["effective_on"] > today.isoformat() else None,
    }


def prepare_schedule(tenant_id, data, *, saving=False, actor_id=None):
    from .models.Admin_models import Admin
    from .models.attendance import LeaveApplication
    from .models.company_setting import CompanySetting
    from .models.tenant import Tenant
    from .tenant_context import tenant_admin_ids

    if saving:
        Tenant.query.filter_by(id=tenant_id).with_for_update().one()
        stored = CompanySetting.query.filter_by(tenant_id=tenant_id, namespace=NAMESPACE).with_for_update().first()
        versions = json.loads(stored.data).get("versions", []) if stored else []
    else:
        versions = versions_for(tenant_id)
    if type(data.get("version")) is not int or data["version"] != len(versions):
        raise ValueError("The schedule changed while you were editing. Reload before continuing.")
    try:
        month = data.get("effective_month")
        start = date.fromisoformat(f"{month}-01")
        if start.strftime("%Y-%m") != month or start < _next_month() or start.year > 9998:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Choose the first month the schedule should apply, starting next month.") from None
    if versions and start.isoformat() < versions[-1]["effective_on"]:
        raise ValueError("Choose the latest scheduled month or a later month.")
    departments = _departments(tenant_id)
    prior_rules = {**DEFAULT_RULES, **(versions[-1].get("rules", {}) if versions else {})}
    rules = _validate_rules(data.get("rules", prior_rules))
    submitted = data.get("departments")
    if not isinstance(submitted, dict) or set(submitted) != departments.keys() or any(type(value) is not bool for value in submitted.values()):
        raise ValueError("Choose a Saturday setting for every department. Reload if the department list changed.")

    if start < _first_open_month(tenant_id):
        raise ValueError("Payroll is already under review or closed for this or a later month. Choose a month after it.")

    end = start.replace(day=monthrange(start.year, start.month)[1])
    saturdays = [day for day in dates_in_span(start, end) if day.weekday() == 5]
    changed = {key for key, working in submitted.items() if saturday_working(start, departments[key], tenant_id) != working}
    overlaps = []
    if changed:
        rows = db.session.query(
            LeaveApplication.id, LeaveApplication.start_date, LeaveApplication.end_date,
            Admin.emp_type, Admin.emp_id,
        ).join(
            Admin, Admin.id == LeaveApplication.admin_id,
        ).filter(
            Admin.id.in_(tenant_admin_ids(tenant_id)), LeaveApplication.status == "Approved",
            LeaveApplication.end_date >= start, LeaveApplication.start_date <= end,
        )
        overlaps = [row for row in rows.order_by(LeaveApplication.id) if department_key(row.emp_type) in changed and any(
            row.start_date <= day <= row.end_date for day in saturdays
        )]
    preview = {"saturdays": len(saturdays), "changed": [departments[key] for key in sorted(changed)],
               "rule_changes": [key for key in rules if rules[key] != prior_rules[key]],
               "approved_leave_count": len(overlaps),
               "approved_leave": [{"id": row.id, "emp_id": row.emp_id, "start": row.start_date.isoformat(),
                                    "end": row.end_date.isoformat()} for row in overlaps[:10]]}
    if saving:
        entry = {"effective_on": start.isoformat(), "departments": submitted, "rules": rules,
                 "saved_by": actor_id, "saved_at": isoformat_api(utc_now())}
        # Keep prior versions for audit, including edits to the same future month.
        company_settings.save_settings(NAMESPACE, tenant_id, {"versions": [*versions, entry]}, admin_id=actor_id)
    return preview
