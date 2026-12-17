"""Aggregate pending HR work items for unified inbox."""
from __future__ import annotations

from datetime import date, timedelta

from . import db
from .datetime_utils import isoformat_api
from .models.Admin_models import Admin
from .models.attendance import LeaveApplication, WorkFromHomeApplication
from .models.probation import ProbationReview
from .models.seperation import NocDepartmentRequest, NocApplicationRequest
from .offboarding_service import build_offboarding_dashboard
from .probation_api import _serialize_probation_review
from .probation_utils import TERMINAL_STATUSES, infer_status_from_row, is_probation_review_row_active
from .tenant_context import admin_tenant_clause, tenant_admin_ids, tenant_id_for_admin


def _enabled_non_exited_admin_filters():
    from sqlalchemy import or_

    return (
        or_(Admin.is_exited == False, Admin.is_exited.is_(None)),
        or_(Admin.is_active == True, Admin.is_active.is_(None)),
    )


def _inbox_employee_fields(admin) -> dict:
    if not admin:
        return {}
    return {
        "employee_email": admin.email,
        "circle": admin.circle,
        "emp_type": admin.emp_type,
    }


def build_hr_inbox(*, hr_admin) -> dict:
    """Build unified HR inbox summary and items."""
    from .noc_department_service import list_noc_requests

    today = date.today()
    items: list[dict] = []
    tenant_id = tenant_id_for_admin(hr_admin)
    tenant_ids = tenant_admin_ids(tenant_id)

    # Probation awaiting HR decision
    probation_rows = (
        ProbationReview.query.filter(ProbationReview.admin_id.in_(tenant_ids)).order_by(
            ProbationReview.probation_end_date.asc(),
            ProbationReview.id.asc(),
        ).all()
    )
    probation_count = 0
    for row in probation_rows:
        admin = row.admin or Admin.query.get(row.admin_id)
        status = infer_status_from_row(row)
        if status in TERMINAL_STATUSES:
            continue
        if not is_probation_review_row_active(row, admin, today):
            continue
        serialized = _serialize_probation_review(row, run_date=today)
        if not serialized.get("awaiting_hr_decision"):
            continue
        probation_count += 1
        items.append(
            {
                "type": "probation",
                "id": f"probation-{row.id}",
                "ref_id": row.id,
                "admin_id": row.admin_id,
                "title": f"Probation decision — {serialized.get('employee_name') or 'Employee'}",
                "subtitle": f"Ends {serialized.get('probation_end_date') or '—'}",
                "employee_name": serialized.get("employee_name"),
                "emp_id": serialized.get("emp_id"),
                "due_at": serialized.get("probation_end_date"),
                "priority": "high" if serialized.get("overdue") else "normal",
                "deep_link_view": "probation_reviews",
                "deep_link_employee_tab": "profile",
                "created_at": serialized.get("reviewed_at") or serialized.get("reminder_sent_at"),
                **_inbox_employee_fields(admin),
            }
        )

    # HR NOC pending
    noc_rows = list_noc_requests("hr", hr_admin, "Pending")
    noc_count = len(noc_rows)
    for row in noc_rows:
        items.append(
            {
                "type": "noc",
                "id": f"noc-{row.get('id')}",
                "ref_id": row.get("id"),
                "admin_id": row.get("admin_id"),
                "title": f"Exit clearance — {row.get('employee_name') or 'Employee'}",
                "subtitle": row.get("department_key") or "HR",
                "employee_name": row.get("employee_name"),
                "emp_id": row.get("emp_id"),
                "due_at": row.get("requested_at"),
                "priority": "high" if row.get("sla_overdue") else "normal",
                "deep_link_view": "separation_detail" if row.get("resignation_id") else "offboarding_dashboard",
                "resignation_id": row.get("resignation_id"),
                "created_at": row.get("requested_at"),
            }
        )

    # Standalone employee letters awaiting HR.
    noc_application_rows = (
        NocApplicationRequest.query.filter(NocApplicationRequest.admin_id.in_(tenant_ids))
        .filter(db.func.lower(NocApplicationRequest.status) == "pending")
        .filter(NocApplicationRequest.request_type != "exit_no_dues")
        .order_by(NocApplicationRequest.created_at.desc(), NocApplicationRequest.id.desc())
        .limit(100).all()
    )
    noc_application_count = 0
    for application in noc_application_rows:
        employee = Admin.query.get(application.admin_id)
        request_labels = {
            "exit_no_dues": "No dues clearance (Exit)",
            "banking_bonafide": "Bonafide letter for banking purpose",
            "travel_bonafide": "Bonafide letter for visa (personal holiday)",
            "other": "Other reason",
        }
        request_label = request_labels.get(application.request_type, application.request_type)
        detail = application.other_reason or application.details or request_label
        noc_application_count += 1
        items.append({
            "type": "noc_application",
            "id": f"noc-application-{application.id}",
            "ref_id": application.id,
            "admin_id": application.admin_id,
            "title": f"{request_label} — {employee.first_name if employee else 'Employee'}",
            "subtitle": detail[:180],
            "employee_name": employee.first_name if employee else None,
            "emp_id": employee.emp_id if employee else None,
            "due_at": None,
            "priority": "normal",
            "deep_link_view": "noc_application_requests",
            "created_at": isoformat_api(application.created_at),
            **_inbox_employee_fields(employee),
        })

    # Exit pipeline (active separations)
    offboarding = build_offboarding_dashboard(tenant_id=tenant_id)
    pipeline = offboarding.get("pipeline") or []
    exit_count = 0
    for row in pipeline:
        status = (row.get("status") or "").strip().lower()
        if status not in ("initiated", "notice", "clearance", "ready"):
            continue
        exit_count += 1
        items.append(
            {
                "type": "exit",
                "id": f"exit-{row.get('admin_id')}",
                "ref_id": row.get("admin_id"),
                "admin_id": row.get("admin_id"),
                "title": f"Separation — {row.get('name') or 'Employee'}",
                "subtitle": row.get("status_label") or status.title(),
                "employee_name": row.get("name"),
                "emp_id": row.get("emp_id"),
                "due_at": row.get("last_working_day"),
                "priority": "normal",
                "deep_link_view": "offboarding_dashboard",
                "created_at": row.get("resignation_date"),
            }
        )

    # Leave / WFH pending (HR override queue)
    leave_count = 0
    leave_base = (
        LeaveApplication.query.join(Admin, LeaveApplication.admin_id == Admin.id)
        .filter(admin_tenant_clause(tenant_id), db.func.lower(LeaveApplication.status) == "pending")
    )
    leave_count = leave_base.count()
    for row in leave_base.order_by(LeaveApplication.created_at.desc()).limit(100).all():
        admin = row.admin
        items.append(
            {
                "type": "leave",
                "id": f"leave-{row.id}",
                "ref_id": row.id,
                "admin_id": row.admin_id,
                "title": f"Leave pending — {admin.first_name if admin else 'Employee'}",
                "subtitle": f"{row.leave_type or 'Leave'} • {row.start_date} to {row.end_date}",
                "employee_name": admin.first_name if admin else None,
                "emp_id": admin.emp_id if admin else None,
                "due_at": row.start_date.isoformat() if row.start_date else None,
                "priority": "normal",
                "deep_link_view": "leave_updation",
                "deep_link_employee_tab": "leave",
                "deep_link_filters": {
                    "status": "pending",
                    "request_type": "leave",
                    "ref_id": f"leave-{row.id}",
                    "admin_id": row.admin_id,
                },
                "created_at": isoformat_api(row.created_at),
                **_inbox_employee_fields(admin),
            }
        )

    wfh_base = (
        WorkFromHomeApplication.query.join(Admin, WorkFromHomeApplication.admin_id == Admin.id)
        .filter(admin_tenant_clause(tenant_id), db.func.lower(WorkFromHomeApplication.status) == "pending")
    )
    leave_count += wfh_base.count()
    for row in wfh_base.order_by(WorkFromHomeApplication.created_at.desc()).limit(100).all():
        admin = row.admin
        items.append(
            {
                "type": "leave",
                "id": f"wfh-{row.id}",
                "ref_id": row.id,
                "admin_id": row.admin_id,
                "title": f"WFH pending — {admin.first_name if admin else 'Employee'}",
                "subtitle": f"WFH • {row.start_date} to {row.end_date}",
                "employee_name": admin.first_name if admin else None,
                "emp_id": admin.emp_id if admin else None,
                "due_at": row.start_date.isoformat() if row.start_date else None,
                "priority": "normal",
                "deep_link_view": "leave_updation",
                "deep_link_employee_tab": "leave",
                "deep_link_filters": {
                    "status": "pending",
                    "request_type": "wfh",
                    "ref_id": f"wfh-{row.id}",
                    "admin_id": row.admin_id,
                },
                "created_at": isoformat_api(row.created_at),
                **_inbox_employee_fields(admin),
            }
        )

    from .models.salary_revision_request import SalaryRevisionRequest

    # HR action queue: increment proposals not yet stamped by HR.
    # Probation revisions go straight to Accounts and stay out of this inbox.
    salary_base = (
        SalaryRevisionRequest.query.filter_by(status="pending", revision_type="increment")
        .filter(
            SalaryRevisionRequest.admin_id.in_(tenant_ids),
            SalaryRevisionRequest.hr_approved_at.is_(None),
        )
        .order_by(SalaryRevisionRequest.created_at.asc())
    )
    salary_pending = salary_base.count()
    for row in salary_base.limit(100).all():
        admin = row.admin or Admin.query.get(row.admin_id)
        rev_type = (row.revision_type or "probation").replace("_", " ").title()
        items.append(
            {
                "type": "salary_revision",
                "id": f"salary-rev-{row.id}",
                "ref_id": row.id,
                "admin_id": row.admin_id,
                "title": f"Salary revision — {admin.first_name if admin else 'Employee'}",
                "subtitle": f"{rev_type} • awaiting HR approval",
                "employee_name": admin.first_name if admin else None,
                "emp_id": admin.emp_id if admin else None,
                "due_at": row.effective_from.isoformat() if row.effective_from else None,
                "priority": "normal",
                "deep_link_view": "compensation",
                "deep_link_employee_tab": None,
                "created_at": isoformat_api(row.created_at),
                **_inbox_employee_fields(admin),
            }
        )

    items.sort(key=lambda x: (x.get("priority") != "high", x.get("due_at") or "", x.get("created_at") or ""))
    summary_total = (
        probation_count + noc_count + noc_application_count + exit_count + leave_count + salary_pending
    )

    return {
        "summary": {
            "probation": probation_count,
            "noc_pending": noc_count,
            "noc_applications": noc_application_count,
            "exit_pipeline": exit_count,
            "leave_pending": leave_count,
            "salary_revision": salary_pending,
            "total": summary_total,
            "items_truncated": len(items) > 200,
        },
        "items": items[:200],
    }
