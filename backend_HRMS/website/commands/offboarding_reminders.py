"""
Offboarding reminders: LWD approaching (7/3/1 days) and overdue department NOCs.
Run daily via scheduler or: flask offboarding-reminders [--run-date] [--dry-run]
"""
from __future__ import annotations

from datetime import datetime, timedelta
from hashlib import sha256

import click
from flask import current_app
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from .. import db
from ..company_mailbox import company_mailbox
from ..datetime_utils import utc_now
from ..email import send_lwd_approaching_reminder, send_overdue_noc_reminder
from ..manager_utils import resolve_manager_contact_for_employee
from ..models.Admin_models import Admin, EmployeeExitHistory
from ..models.offboarding_reminder import OffboardingReminderLog
from ..models.seperation import NocDepartmentRequest, Resignation
from ..noc_department_service import NOC_DEPT_LABELS
from ..tenant_jobs import (
    admin_id_scope,
    admin_scope,
    merge_tenant_summaries,
    run_in_each_tenant_scope,
)
from ..offboarding_service import _admin_display_name, noc_sla_cutoff

LWD_REMINDER_DAYS = (7, 3, 1)


def _claim_reminder(reminder_key: str, *, dry_run: bool) -> bool:
    if OffboardingReminderLog.query.filter_by(reminder_key=reminder_key).first():
        return False
    if dry_run:
        return True
    try:
        # The unique key arbitrates concurrent workers. A lost race must not
        # roll back other daily work in the tenant's outer transaction.
        with db.session.begin_nested():
            db.session.add(OffboardingReminderLog(reminder_key=reminder_key, sent_at=utc_now()))
            db.session.flush()
        return True
    except IntegrityError:
        return False


def _release_reminder(reminder_key: str) -> None:
    OffboardingReminderLog.query.filter_by(reminder_key=reminder_key).delete(
        synchronize_session=False
    )


def _lwd_targets_for_offset(run_date, days_before: int, tenant_id=None) -> list[dict]:
    target_lwd = run_date + timedelta(days=days_before)
    out: list[dict] = []
    seen: set[int] = set()

    grace_rows = (
        Admin.query.filter(admin_scope(tenant_id))
        .filter(Admin.exit_login_until == target_lwd)
        .filter(func.coalesce(Admin.is_exited, False) == True)
        .all()
    )
    for admin in grace_rows:
        if admin.id in seen:
            continue
        seen.add(admin.id)
        out.append(
            {
                "admin_id": admin.id,
                "name": _admin_display_name(admin),
                "email": admin.email,
                "emp_id": admin.emp_id,
                "last_working_day": target_lwd,
                "days_before": days_before,
                "source": "exit_grace",
            }
        )

    active_res = (
        Resignation.query.filter(admin_id_scope(Resignation.admin_id, tenant_id))
        .filter(func.lower(func.coalesce(Resignation.status, "")) == "approved")
        .all()
    )
    for res in active_res:
        admin = Admin.query.get(res.admin_id)
        if not admin or admin.id in seen:
            continue
        if getattr(admin, "is_exited", False):
            continue
        if not res.resignation_date:
            continue
        from ..notice_settings import notice_period_days_for

        notice_end = res.resignation_date + timedelta(days=res.notice_period_days or notice_period_days_for(admin))
        if notice_end != target_lwd:
            continue
        seen.add(admin.id)
        out.append(
            {
                "admin_id": admin.id,
                "name": _admin_display_name(admin),
                "email": admin.email,
                "emp_id": admin.emp_id,
                "last_working_day": target_lwd,
                "days_before": days_before,
                "source": "notice_end",
            }
        )

    hist_rows = (
        db.session.query(EmployeeExitHistory, Admin)
        .join(Admin, Admin.id == EmployeeExitHistory.admin_id)
        .filter(admin_scope(tenant_id))
        .filter(EmployeeExitHistory.last_working_day == target_lwd)
        .filter(func.coalesce(Admin.is_exited, False) == False)
        .all()
    )
    for hist, admin in hist_rows:
        if admin.id in seen:
            continue
        seen.add(admin.id)
        out.append(
            {
                "admin_id": admin.id,
                "name": _admin_display_name(admin),
                "email": admin.email,
                "emp_id": admin.emp_id,
                "last_working_day": target_lwd,
                "days_before": days_before,
                "source": "scheduled_exit",
            }
        )

    return out


def _noc_recipients(employee, department, tenant_id):
    if department == "MANAGER":
        contact = resolve_manager_contact_for_employee(employee)
        if not contact:
            return []
        ids = [contact.l1_admin_id, contact.l2_admin_id, contact.l3_admin_id]
        managers = Admin.query.filter(
            admin_scope(tenant_id), Admin.id.in_(ids), Admin.id != employee.id,
            Admin.is_active.isnot(False), Admin.is_exited.isnot(True),
        ).order_by(Admin.id).all()
        addresses = [manager.email for manager in managers]
    else:
        keys = {"HR": "EMAIL_HR", "ACCOUNTS": "EMAIL_ACCOUNTS", "IT": "EMAIL_IT",
                "INVENTORY": "EMAIL_INVENTORY"}
        if department not in keys:
            return []
        address = company_mailbox(keys[department], tenant_id)
        if not address and department == "INVENTORY":
            address = company_mailbox("EMAIL_IT", tenant_id)
        addresses = [address]
    excluded = (employee.email or "").strip().lower()
    return sorted({addr.strip().lower() for addr in addresses
                   if addr and "@" in addr and addr.strip().lower() != excluded})


def _overdue_nocs(run_date, tenant_id):
    """Only the latest active resignation can require a new clearance reminder."""
    latest = (
        db.session.query(func.max(Resignation.id))
        .filter(Resignation.admin_id == Admin.id)
        .correlate(Admin).scalar_subquery()
    )
    return (
        db.session.query(NocDepartmentRequest, Admin)
        .join(Admin, Admin.id == NocDepartmentRequest.admin_id)
        .join(Resignation, Resignation.id == NocDepartmentRequest.resignation_id)
        .filter(
            admin_scope(tenant_id), Admin.is_active.isnot(False), Admin.is_exited.isnot(True),
            Resignation.admin_id == Admin.id, Resignation.id == latest,
            func.lower(func.trim(Resignation.status)).in_(("pending", "approved")),
            func.lower(func.trim(NocDepartmentRequest.status)) == "pending",
            NocDepartmentRequest.requested_at <= noc_sla_cutoff(run_date),
        )
    )


def _remind_overdue_nocs(run_date, tenant_id, dry_run, summary):
    query = _overdue_nocs(run_date, tenant_id)
    for row, employee in query.order_by(NocDepartmentRequest.id).all():
        department = row.department_key.strip().upper()
        noc_id = row.id
        recipients = _noc_recipients(employee, department, tenant_id)
        if not recipients:
            summary["noc_unrouted"] += 1
            current_app.logger.warning("No NOC reminder recipient tenant=%s noc=%s", tenant_id, noc_id)
        for recipient in recipients:
            # Keep individual delivery claims so a failed manager address can
            # retry independently. Do not store email addresses in the log.
            digest = sha256(recipient.encode()).hexdigest()
            key = f"noc:{tenant_id}:{noc_id}:{digest}"
            if not _claim_reminder(key, dry_run=dry_run):
                summary["skipped"] += 1
                continue
            if dry_run:
                summary["noc_would_send"] += 1
                continue
            # The clearance may have changed while this batch was sending.
            current = query.filter(NocDepartmentRequest.id == noc_id).populate_existing().first()
            if (not current or current[0].department_key.strip().upper() != department
                    or recipient not in _noc_recipients(current[1], department, tenant_id)):
                _release_reminder(key)
                db.session.commit()
                continue
            noc, target = current
            try:
                sent = send_overdue_noc_reminder(
                    recipient_email=recipient, department_label=NOC_DEPT_LABELS[department],
                    employee_name=_admin_display_name(target), emp_id=target.emp_id,
                    requested_on=noc.requested_at.date(), days_pending=(run_date - noc.requested_at.date()).days,
                )
            except Exception:
                current_app.logger.exception("NOC reminder error tenant=%s noc=%s", tenant_id, noc_id)
                sent = False
            if sent:
                summary["noc_reminders_sent"] += 1
            else:
                _release_reminder(key)
                summary["noc_failed"] += 1
                current_app.logger.warning("NOC reminder failed tenant=%s noc=%s", tenant_id, noc_id)
            db.session.commit()


def run_offboarding_reminders(run_date, *, dry_run: bool = False, tenant_id=None) -> dict:
    """Send approaching LWD and overdue NOC reminders for one or all tenants."""
    if tenant_id is None:
        return merge_tenant_summaries(run_in_each_tenant_scope(
            lambda tid: run_offboarding_reminders(run_date, dry_run=dry_run, tenant_id=tid)
        ))
    summary = {
        "run_date": run_date.isoformat(),
        "lwd_reminders_sent": 0,
        "noc_reminders_sent": 0,
        "noc_would_send": 0,
        "noc_unrouted": 0,
        "noc_failed": 0,
        "skipped": 0,
    }

    for days_before in LWD_REMINDER_DAYS:
        for target in _lwd_targets_for_offset(run_date, days_before, tenant_id):
            key = f"lwd:{target['admin_id']}:{days_before}"
            if not _claim_reminder(key, dry_run=dry_run):
                summary["skipped"] += 1
                continue
            if dry_run:
                summary["lwd_reminders_sent"] += 1
                continue
            ok = send_lwd_approaching_reminder(
                employee_email=target.get("email"),
                employee_name=target.get("name"),
                emp_id=target.get("emp_id"),
                last_working_day=target["last_working_day"],
                days_before=days_before,
            )
            if ok:
                summary["lwd_reminders_sent"] += 1
                db.session.commit()
            else:
                _release_reminder(key)
                db.session.commit()
                summary["skipped"] += 1

    _remind_overdue_nocs(run_date, tenant_id, dry_run, summary)
    return summary


def register_offboarding_reminders_command(app):
    @app.cli.command("offboarding-reminders")
    @click.option("--run-date", default=None, help="YYYY-MM-DD (IST calendar date)")
    @click.option("--dry-run", is_flag=True, help="Count only; do not send or persist")
    def offboarding_reminders_cmd(run_date, dry_run):
        """Send approaching LWD and overdue department NOC reminders."""
        from zoneinfo import ZoneInfo

        if run_date:
            parsed = datetime.strptime(run_date, "%Y-%m-%d").date()
        else:
            parsed = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        with app.app_context():
            result = run_offboarding_reminders(parsed, dry_run=dry_run)
            click.echo(result)
