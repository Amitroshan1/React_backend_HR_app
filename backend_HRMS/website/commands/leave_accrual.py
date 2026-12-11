from datetime import date, datetime
from zoneinfo import ZoneInfo

import click
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from .. import db
from ..models.Admin_models import Admin
from ..models.attendance import LeaveBalance
from ..models.leave_accrual_log import LeaveAccrualLog
from ..tenant_jobs import admin_scope
from ..leave_balance_utils import (
    credit_cl_entitlement,
    credit_pl_entitlement,
    reset_annual_casual_entitlement_counters,
)
from .leave_accrual_schedule import (
    ACCRUAL_TRIGGER_DAY,
    NEW_PL_SPLIT_FROM_YEAR,
    build_yearly_accrual_schedule,
    pl_bonus_dates_for_year,
)
from ..employment_status import (
    STATUS_CONTRACT,
    STATUS_ON_ROLE,
    accrual_schedule_anchor_date,
    employment_status_of,
    is_pl_cl_accrual_eligible,
)


PL_CARRY_FORWARD_CAP = 45.0
IST_ZONE = ZoneInfo("Asia/Kolkata")

STATUS_CREDITED = "credited"
STATUS_SKIPPED = "skipped"
STATUS_ERROR = "error"

REASON_CREDITED = "CREDITED"
REASON_ON_PROBATION = "ON_PROBATION"
REASON_CONTRACT_POLICY_OFF = "CONTRACT_POLICY_OFF"
REASON_NOT_YET_ELIGIBLE = "NOT_YET_ELIGIBLE"
REASON_ZERO_SCHEDULE = "ZERO_SCHEDULE"
REASON_YEAR_RESET = "YEAR_RESET"
REASON_JOB_ERROR = "JOB_ERROR"

REASON_TEXT = {
    REASON_CREDITED: "Leave credited for this period.",
    REASON_ON_PROBATION: "Not credited: employee is on probation (PL/CL start after On Role).",
    REASON_CONTRACT_POLICY_OFF: "Not credited: contract staff are not on the PL/CL accrual policy.",
    REASON_NOT_YET_ELIGIBLE: "Not credited: confirmation is after this credit date.",
    REASON_ZERO_SCHEDULE: "Eligible this year, but this month’s scheduled amount is 0.",
    REASON_YEAR_RESET: "New leave year: unused CL lapsed; PL carried forward (max 45).",
    REASON_JOB_ERROR: "Accrual failed for this employee; others were still processed.",
}


def ensure_leave_accrual_log_columns():
    """Additive columns on leave_accrual_log (safe on existing databases)."""
    bind = db.engine
    try:
        inspector = inspect(bind)
        tables = inspector.get_table_names()
    except Exception:
        return
    if "leave_accrual_log" not in tables:
        return
    existing = {col["name"] for col in inspector.get_columns("leave_accrual_log")}
    dialect = bind.dialect.name
    additions = []
    if "status" not in existing:
        additions.append("status VARCHAR(32) NULL")
    if "reason_code" not in existing:
        additions.append("reason_code VARCHAR(40) NULL")
    if "reason_text" not in existing:
        additions.append("reason_text VARCHAR(255) NULL")
    if "amount" not in existing:
        additions.append("amount FLOAT NULL")
    if "notified" not in existing:
        if dialect == "postgresql":
            additions.append("notified BOOLEAN NULL DEFAULT FALSE")
        else:
            additions.append("notified TINYINT(1) NULL DEFAULT 0")
    if not additions:
        return
    quoted = '"leave_accrual_log"' if dialect == "postgresql" else "leave_accrual_log"
    with bind.begin() as conn:
        for clause in additions:
            try:
                conn.execute(text(f"ALTER TABLE {quoted} ADD COLUMN {clause}"))
            except Exception:
                pass


def _event_exists(admin_id, event_key):
    return (
        LeaveAccrualLog.query.filter_by(admin_id=admin_id, event_key=event_key).first()
        is not None
    )


def _month_credit_done(admin_id, prefix, year, month):
    """True if any credit was already logged for this month (legacy or variable amount)."""
    legacy_key = f"{prefix}_{year}_{month:02d}_20"
    if _event_exists(admin_id, legacy_key):
        return True
    pattern = f"{prefix}_{year}_{month:02d}_20_%"
    return (
        LeaveAccrualLog.query.filter(
            LeaveAccrualLog.admin_id == admin_id,
            LeaveAccrualLog.event_key.like(pattern),
        )
        .filter(~LeaveAccrualLog.event_key.like("SKIP_%"))
        .first()
        is not None
    )


def _credit_event_key(prefix, year, month, amount):
    amount = float(amount)
    if amount == 1.0:
        return f"{prefix}_{year}_{month:02d}_20"
    return f"{prefix}_{year}_{month:02d}_20_AMT{int(amount)}"


def _skip_month_key(prefix, year, month):
    return f"SKIP_{prefix}_{year}_{month:02d}_20"


def _bonus_event_key(year, month):
    return f"PL_BONUS_{year}_{month:02d}_15"


def _bonus_skip_key(year, month):
    return f"SKIP_PL_BONUS_{year}_{month:02d}_15"


def _year_reset_key(year):
    return f"YEAR_RESET_{year}_01_01"


def _year_reset_skip_key(year):
    return f"SKIP_YEAR_RESET_{year}_01_01"


def _record_outcome(
    admin_id,
    event_key,
    run_date,
    *,
    status,
    reason_code,
    amount=None,
    notified=False,
    reason_text=None,
):
    if _event_exists(admin_id, event_key):
        return False
    row = LeaveAccrualLog(
        admin_id=admin_id,
        event_key=event_key,
        run_date=run_date,
        status=status,
        reason_code=reason_code,
        reason_text=reason_text or REASON_TEXT.get(reason_code, reason_code),
        amount=None if amount is None else float(amount),
        notified=bool(notified),
    )
    nested = db.session.begin_nested()
    try:
        db.session.add(row)
        db.session.flush()
        nested.commit()
    except IntegrityError:
        nested.rollback()
        return False
    return True


def _ineligible_reason_code(admin):
    status = employment_status_of(admin)
    if status == STATUS_CONTRACT:
        return REASON_CONTRACT_POLICY_OFF
    if status == STATUS_ON_ROLE:
        return None
    return REASON_ON_PROBATION


def _ensure_leave_balance(admin_id):
    leave_balance = LeaveBalance.query.filter_by(admin_id=admin_id).first()
    if leave_balance:
        return leave_balance, False

    leave_balance = LeaveBalance(
        admin_id=admin_id,
        privilege_leave_balance=0.0,
        casual_leave_balance=0.0,
        compensatory_leave_balance=0.0,
        total_privilege_leave=0.0,
        total_casual_leave=0.0,
        total_compensatory_leave=0.0,
        used_privilege_leave=0.0,
        used_casual_leave=0.0,
        used_comp_leave=0.0,
    )
    db.session.add(leave_balance)
    db.session.flush()
    return leave_balance, True


def _notify_employee(admin_id, title, body, *, event):
    from ..notification_service import record_notification

    record_notification(admin_id, "leave_accrual", title, body, None, event=event)


def _month_name(run_date_or_month, year=None):
    if isinstance(run_date_or_month, date):
        return run_date_or_month.strftime("%B %Y")
    return date(year, int(run_date_or_month), 1).strftime("%B %Y")


def _try_credit_variable(
    admin_id,
    leave_balance,
    run_date,
    *,
    leave_kind,
    month,
    amount,
    summary,
    credit_notes,
):
    """Credit PL or CL if scheduled amount > 0 and not yet logged for that month."""
    amount = float(amount or 0)
    prefix = "PL" if leave_kind == "pl" else "CL"
    year = run_date.year

    if _month_credit_done(admin_id, prefix, year, month):
        summary["events_skipped_existing"] += 1
        return

    if amount <= 0:
        summary["skipped_zero_schedule"] = summary.get("skipped_zero_schedule", 0) + 1
        added = _record_outcome(
            admin_id,
            _skip_month_key(prefix, year, month),
            run_date,
            status=STATUS_SKIPPED,
            reason_code=REASON_ZERO_SCHEDULE,
            amount=0,
        )
        if added:
            summary["skips_logged"] = summary.get("skips_logged", 0) + 1
        return

    if leave_kind == "pl":
        credit_pl_entitlement(leave_balance, amount)
        summary["pl_credits"] += 1
        summary["pl_days_credited"] = summary.get("pl_days_credited", 0.0) + amount
        credit_notes.append(("PL", amount, float(leave_balance.privilege_leave_balance or 0)))
    else:
        credit_cl_entitlement(leave_balance, amount)
        summary["cl_credits"] += 1
        summary["cl_days_credited"] = summary.get("cl_days_credited", 0.0) + amount
        credit_notes.append(("CL", amount, float(leave_balance.casual_leave_balance or 0)))

    event_key = _credit_event_key(prefix, year, month, amount)
    _record_outcome(
        admin_id,
        event_key,
        run_date,
        status=STATUS_CREDITED,
        reason_code=REASON_CREDITED,
        amount=amount,
        notified=False,
    )


def _try_year_reset(admin, leave_balance, run_date, summary, credit_notes, eligible):
    year = run_date.year
    event_key = _year_reset_key(year)
    if _event_exists(admin.id, event_key):
        summary["events_skipped_existing"] += 1
        return

    if not eligible:
        added = _record_outcome(
            admin.id,
            _year_reset_skip_key(year),
            run_date,
            status=STATUS_SKIPPED,
            reason_code=_ineligible_reason_code(admin),
            amount=0,
        )
        if added:
            summary["skips_logged"] = summary.get("skips_logged", 0) + 1
        return

    cl_before = float(leave_balance.casual_leave_balance or 0.0)
    pl_before = float(leave_balance.privilege_leave_balance or 0.0)
    reset_annual_casual_entitlement_counters(leave_balance)
    leave_balance.privilege_leave_balance = min(pl_before, PL_CARRY_FORWARD_CAP)
    pl_after = float(leave_balance.privilege_leave_balance or 0.0)
    _record_outcome(
        admin.id,
        event_key,
        run_date,
        status=STATUS_CREDITED,
        reason_code=REASON_YEAR_RESET,
        amount=pl_after,
        notified=False,
        reason_text=(
            f"CL {cl_before:g} lapsed. PL carried {pl_after:g} "
            f"(cap {PL_CARRY_FORWARD_CAP:g})."
        ),
    )
    summary["year_resets"] += 1
    credit_notes.append(("YEAR_RESET", cl_before, pl_after))


def _try_pl_bonus(admin, leave_balance, run_date, bonus_date, summary, credit_notes, eligible):
    year = bonus_date.year
    month = bonus_date.month
    event_key = _bonus_event_key(year, month)
    if _event_exists(admin.id, event_key):
        summary["events_skipped_existing"] += 1
        return

    if not eligible:
        code = _ineligible_reason_code(admin)
        added = _record_outcome(
            admin.id,
            _bonus_skip_key(year, month),
            run_date,
            status=STATUS_SKIPPED,
            reason_code=code,
            amount=0,
        )
        if added:
            summary["skips_logged"] = summary.get("skips_logged", 0) + 1
        return

    anchor = accrual_schedule_anchor_date(admin)
    if anchor is None or anchor > bonus_date:
        added = _record_outcome(
            admin.id,
            _bonus_skip_key(year, month),
            run_date,
            status=STATUS_SKIPPED,
            reason_code=REASON_NOT_YET_ELIGIBLE,
            amount=0,
        )
        if added:
            summary["skips_logged"] = summary.get("skips_logged", 0) + 1
            summary["skipped_not_yet_eligible"] = summary.get("skipped_not_yet_eligible", 0) + 1
        return

    credit_pl_entitlement(leave_balance, 1.0)
    summary["pl_credits"] += 1
    summary["pl_bonus_credits"] = summary.get("pl_bonus_credits", 0) + 1
    summary["pl_days_credited"] = summary.get("pl_days_credited", 0.0) + 1.0
    credit_notes.append(("PL_BONUS", 1.0, float(leave_balance.privilege_leave_balance or 0)))
    _record_outcome(
        admin.id,
        event_key,
        run_date,
        status=STATUS_CREDITED,
        reason_code=REASON_CREDITED,
        amount=1.0,
    )


def _send_credit_notifications(admin, run_date, credit_notes, leave_balance):
    if not credit_notes:
        return False
    month_label = _month_name(run_date)
    parts = []
    year_reset = None
    for kind, a, b in credit_notes:
        if kind == "YEAR_RESET":
            year_reset = (a, b)
        elif kind == "PL_BONUS":
            parts.append(f"+1 extra Privilege Leave (15th credit). PL balance is now {b:g}.")
        elif kind == "PL":
            parts.append(f"+{a:g} Privilege Leave. PL balance is now {b:g}.")
        elif kind == "CL":
            parts.append(f"+{a:g} Casual Leave. CL balance is now {b:g}.")
    try:
        if year_reset is not None:
            cl_lapsed, pl_carried = year_reset
            _notify_employee(
                admin.id,
                f"New leave year {run_date.year}",
                (
                    f"Unused casual leave has lapsed ({cl_lapsed:g} days). "
                    f"Privilege leave carried forward: {pl_carried:g} days "
                    f"(maximum {PL_CARRY_FORWARD_CAP:g})."
                ),
                event=f"year_reset:{run_date.year}",
            )
        if parts:
            _notify_employee(
                admin.id,
                f"Leave credited for {month_label}",
                " ".join(parts),
                event=f"credit:{run_date:%Y-%m}:" + "+".join(sorted(kind for kind, _, _ in credit_notes if kind != "YEAR_RESET")),
            )
        LeaveAccrualLog.query.filter(
            LeaveAccrualLog.admin_id == admin.id,
            LeaveAccrualLog.run_date == run_date,
            LeaveAccrualLog.status == STATUS_CREDITED,
        ).update({LeaveAccrualLog.notified: True}, synchronize_session=False)
        return True
    except Exception:
        return False


def _apply_monthly_window(admin, leave_balance, run_date, summary, credit_notes, eligible):
    """Credit (or log skip) for the current month if today is on/after the 20th."""
    if run_date.day < ACCRUAL_TRIGGER_DAY:
        return
    month = run_date.month
    year = run_date.year

    if not eligible:
        code = _ineligible_reason_code(admin)
        summary["skipped_on_probation"] += 1
        summary["skipped_ineligible"] += 1
        for prefix in ("PL", "CL"):
            added = _record_outcome(
                admin.id,
                _skip_month_key(prefix, year, month),
                run_date,
                status=STATUS_SKIPPED,
                reason_code=code,
                amount=0,
            )
            if added:
                summary["skips_logged"] = summary.get("skips_logged", 0) + 1
        return

    anchor = accrual_schedule_anchor_date(admin)
    pl_schedule, cl_schedule, _meta = build_yearly_accrual_schedule(anchor, year)
    if month not in (_meta.get("eligible_months") or []):
        summary["skipped_not_yet_eligible"] = summary.get("skipped_not_yet_eligible", 0) + 1
        for prefix in ("PL", "CL"):
            added = _record_outcome(
                admin.id,
                _skip_month_key(prefix, year, month),
                run_date,
                status=STATUS_SKIPPED,
                reason_code=REASON_NOT_YET_ELIGIBLE,
                amount=0,
            )
            if added:
                summary["skips_logged"] = summary.get("skips_logged", 0) + 1
        return

    _try_credit_variable(
        admin.id,
        leave_balance,
        run_date,
        leave_kind="pl",
        month=month,
        amount=pl_schedule.get(month, 0),
        summary=summary,
        credit_notes=credit_notes,
    )
    _try_credit_variable(
        admin.id,
        leave_balance,
        run_date,
        leave_kind="cl",
        month=month,
        amount=cl_schedule.get(month, 0),
        summary=summary,
        credit_notes=credit_notes,
    )


def _empty_summary(run_date):
    return {
        "run_date": run_date.isoformat(),
        "admins_scanned": 0,
        "balances_created": 0,
        "year_resets": 0,
        "pl_credits": 0,
        "cl_credits": 0,
        "pl_bonus_credits": 0,
        "pl_days_credited": 0.0,
        "cl_days_credited": 0.0,
        "events_skipped_existing": 0,
        "skipped_ineligible": 0,
        "skipped_on_probation": 0,
        "skipped_zero_schedule": 0,
        "skipped_not_yet_eligible": 0,
        "skips_logged": 0,
        "job_errors": 0,
        "notified": 0,
    }


def _process_admin(admin, run_date, summary):
    leave_balance, created_new = _ensure_leave_balance(admin.id)
    if created_new:
        summary["balances_created"] += 1

    eligible = is_pl_cl_accrual_eligible(admin, run_date)
    credit_notes = []

    if run_date.month == 1:
        _try_year_reset(admin, leave_balance, run_date, summary, credit_notes, eligible)

    _apply_monthly_window(admin, leave_balance, run_date, summary, credit_notes, eligible)

    if run_date.year >= NEW_PL_SPLIT_FROM_YEAR:
        for bonus_date in pl_bonus_dates_for_year(run_date.year):
            if bonus_date <= run_date:
                _try_pl_bonus(
                    admin,
                    leave_balance,
                    run_date,
                    bonus_date,
                    summary,
                    credit_notes,
                    eligible,
                )

    if eligible and _send_credit_notifications(admin, run_date, credit_notes, leave_balance):
        summary["notified"] += 1


def _run_leave_accrual_for_date(run_date, tenant_id=None):
    ensure_leave_accrual_log_columns()
    summary = _empty_summary(run_date)

    admins = (
        Admin.query.filter(
            admin_scope(tenant_id),
            db.func.coalesce(Admin.is_active, True) == True,  # noqa: E712
            db.func.coalesce(Admin.is_exited, False) == False,  # noqa: E712
        )
        .order_by(Admin.id.asc())
        .all()
    )

    for admin in admins:
        summary["admins_scanned"] += 1
        try:
            nested = db.session.begin_nested()
            _process_admin(admin, run_date, summary)
            nested.commit()
        except Exception:
            try:
                nested.rollback()
            except Exception:
                db.session.rollback()
            summary["job_errors"] += 1
            try:
                _record_outcome(
                    admin.id,
                    f"ERROR_{run_date.isoformat()}",
                    run_date,
                    status=STATUS_ERROR,
                    reason_code=REASON_JOB_ERROR,
                    amount=0,
                )
            except Exception:
                pass

    return summary


def sync_leave_eligibility_for_admin(admin, run_date=None):
    """Ensure leave wallet exists after becoming On Role.

    If today is on/after this month's 20th, credit this month if not already logged.
    Does not backfill earlier months.
    """
    from datetime import datetime as _dt

    if not admin or not is_pl_cl_accrual_eligible(admin, run_date):
        return False
    run_date = run_date or _dt.now(IST_ZONE).date()
    ensure_leave_accrual_log_columns()
    summary = _empty_summary(run_date)
    _process_admin(admin, run_date, summary)
    return True


def register_leave_accrual_command(app):
    @app.cli.command("leave-accrual-run")
    @click.option(
        "--run-date",
        "run_date_str",
        default=None,
        help="Run date in YYYY-MM-DD format. Defaults to today (Asia/Kolkata).",
    )
    @click.option("--dry-run", is_flag=True, default=False, help="Preview without committing.")
    def leave_accrual_run_command(run_date_str, dry_run):
        """Apply prorated PL/CL accrual and yearly reset idempotently."""
        if run_date_str:
            try:
                run_date = datetime.strptime(run_date_str, "%Y-%m-%d").date()
            except ValueError:
                raise click.ClickException("Invalid --run-date. Use YYYY-MM-DD.")
        else:
            run_date = datetime.now(IST_ZONE).date()

        summary = _run_leave_accrual_for_date(run_date)
        if dry_run:
            db.session.rollback()
            click.echo("Dry run complete. No DB changes committed.")
        else:
            db.session.commit()

        click.echo(
            "leave-accrual-run summary: "
            f"date={summary['run_date']}, "
            f"admins_scanned={summary['admins_scanned']}, "
            f"skipped_on_probation={summary['skipped_on_probation']}, "
            f"year_resets={summary['year_resets']}, "
            f"pl_credits={summary['pl_credits']}, "
            f"cl_credits={summary['cl_credits']}, "
            f"pl_days={summary.get('pl_days_credited', 0)}, "
            f"cl_days={summary.get('cl_days_credited', 0)}, "
            f"skips_logged={summary.get('skips_logged', 0)}, "
            f"job_errors={summary.get('job_errors', 0)}, "
            f"events_skipped_existing={summary['events_skipped_existing']}"
        )
