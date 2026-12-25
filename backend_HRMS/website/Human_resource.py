# signup_api,reset_password, hr_dashboard_api, mark_employee_exit,employee_archive_list,
# get_archived_employee_profile,search_employees,
# download_excel_hr_api, display_details_api,get_employee
# assign_asset, update_asset_api, search_employee_api,
# get_employee_api, update_employee_api, delete_employee_api
# Employee_exit,list_employee_archive


# https://www.saffopeople.com/api/HumanResource
# https://solviotec.com/api/HumanResource

import secrets
import hashlib
import html
import json
import base64
import mimetypes
import uuid
import re
from flask import Blueprint, request, current_app, jsonify, send_file, send_from_directory
from flask_jwt_extended import jwt_required, get_jwt, get_jwt_identity
from .email import (
    send_email_via_zeptomail,
    send_welcome_email,
    send_ex_employee_documents_email,
    send_news_feed_announcement_email,
    zeptomail_config_error,
)
from .employment_status import (
    EmploymentStatusError,
    apply_employment_fields,
    resolve_employment_payload,
    serialize_employment_fields,
    _payload_has_employment_keys,
    is_probation_employment,
)
from .models.Admin_models import Admin, EmployeeArchive, AuditLog, EmployeeExitHistory
from .company_mailbox import company_mailbox
from .tenant_context import (
    admin_id_in_tenant,
    admin_tenant_clause,
    current_admin,
    get_admin_in_tenant,
    get_current_tenant_id,
    tenant_admin_ids,
    tenant_admin_query,
    tenant_column_clause,
    tenant_id_for_admin,
)
from .models.employee_circle_history import EmployeeCircleHistory
from datetime import datetime,date,timedelta
from .datetime_utils import utc_now, isoformat_api
from .query_utils import list_params, pagination_for
from zoneinfo import ZoneInfo
import calendar
from sqlalchemy import and_, or_, func, func, func
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, StatementError
from sqlalchemy.orm import contains_eager, joinedload
from flask_login import current_user
from .email import (
    update_asset_email,
    send_asset_assigned_email,
    send_welcome_email,
    send_hr_leave_updation_email,
    send_hr_wfh_updation_email,
    send_assessment_invite_email,
    send_assessment_submitted_email_to_hr,
    send_assessment_hr_report_email,
)
from .utility import generate_attendance_excel,send_excel_file,calculate_month_summary
from .circle_transfer_utils import circle_on_date, fetch_admins_for_attendance_export
from .models.emp_detail_models import Employee,Asset
from .models.family_models import FamilyDetails
from .models.prev_com import PreviousCompany
from .models.education import UploadDoc, Education
from .models.attendance import (
    Punch,
    PunchSession,
    LeaveApplication,
    LeaveBalance,
    Location,
    WorkFromHomeApplication,
    LEAVE_REASON_MAX_LEN,
)
from .models.news_feed import NewsFeed
from .models.seperation import Noc, Noc_Upload, Resignation, NocDepartmentRequest
from .noc_department_service import download_noc_document, list_noc_requests, upload_noc_document, _effective_noc_row_status
from .offboarding_service import (
    EXIT_TYPES,
    build_offboarding_dashboard,
    build_offboarding_payload_for_admin,
    parse_exit_type,
    parse_iso_date,
)
from .relieving_letter_service import generate_relieving_letter_pdf
from .experience_letter_service import generate_experience_letter_pdf
from .models.master_data import MasterData
from .models.leave_accrual_log import LeaveAccrualLog
from .models.holiday_calendar import HolidayCalendar
from .ats_service import assessment_invite_query
from .master_data_tenancy import (
    holiday_query,
    holiday_scope_clause,
    holiday_circle_norm,
    location_query,
    master_query,
    policy_query,
    tenant_for_admin_id,
)
from werkzeug.security import generate_password_hash
import os
import shutil
from urllib.parse import unquote
from . import db
from .punch_aggregate import (
    sync_punch_after_hr_manual_edit,
    recompute_punch_aggregate,
    serialize_punch_sessions,
)
from werkzeug.utils import secure_filename
from .leave_attendence import (
    _compute_working_and_sandwich_days,
    _has_optional_leave_for_year,
    _optional_holiday_on_date,
    calendar_block_for_leave_type,
)
from . import leave_settings as leave_cfg
from .models.monthly_payroll import MonthlyPayroll
from .commands.payroll_governance_logic import normalize_payroll_status
from .leave_proxy_service import create_proxy_leave_application, LeaveProxyError
from .compoff_utils import (
    deduct_comp_leave,
    get_effective_comp_balance,
    restore_comp_leave,
    set_comp_balance_to_target,
    count_compoff_applications_in_month,
    MAX_COMPOFF_APPLICATIONS_PER_MONTH,
    MAX_COMPOFF_DAYS_PER_APPLICATION,
)
from .models.ex_employee_documents import ExEmployeeDocFile, ExEmployeeDocShare
from .models.assessment import AssessmentInvite
from .email_validation import personal_email_validation_error

hr = Blueprint('HumanResource', __name__)

EX_EMPLOYEE_LINK_TTL_HOURS = 48


@hr.before_request
def _hr_plan_guard():
    from flask import request
    from flask_jwt_extended import get_jwt, verify_jwt_in_request
    from .plan_features import can_access_hr_operations, has_feature, plan_forbidden_response

    if request.method == "OPTIONS":
        return None
    path = request.path or ""
    # Public / tokenized flows
    if "/assessment/public" in path:
        return None
    if "/ats/public/offer" in path:
        return None
    if "/ex-employee-documents/public" in path:
        return None
    # Employee self-service endpoints that live on this blueprint
    if "/holidays/user" in path:
        return None

    try:
        verify_jwt_in_request()
    except Exception:
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    claims = get_jwt() or {}
    if not can_access_hr_operations(claims):
        return plan_forbidden_response("hr_panel")
    from .module_access import is_protected_operation, module_denied, operation_allowed

    if not operation_allowed("hr", protected=is_protected_operation()):
        return module_denied("hr")
    if "/assessment/" in path and not has_feature("hr_assessment_invite"):
        return plan_forbidden_response("hr_assessment_invite")
    if "/ex-employee-documents/" in path and not has_feature("hr_ex_employee_docs"):
        return plan_forbidden_response("hr_ex_employee_docs")
    if request.method == "POST" and "/master/" in path and not has_feature("hr_add_dept_circle"):
        return plan_forbidden_response("hr_add_dept_circle")
    return None


def _hr_session_geo_in(sess):
    """Location label for punch-in (matches utility.py session helpers)."""
    if not sess:
        return ""
    v = (getattr(sess, "location_status_in", None) or "").strip()
    if v:
        return v
    if sess.clock_out is None:
        return (getattr(sess, "location_status", None) or "").strip()
    return ""


def _hr_session_geo_out(sess):
    """Location label for punch-out (matches utility.py session helpers)."""
    if not sess:
        return ""
    v = (getattr(sess, "location_status_out", None) or "").strip()
    if v:
        return v
    if sess.clock_out is not None:
        return (getattr(sess, "location_status", None) or "").strip()
    return ""


def _enabled_non_exited_admin_filters():
    """Enabled employees of the caller's tenant: not exited, not disabled (is_active=False)."""
    return (
        admin_tenant_clause(),
        or_(Admin.is_exited == False, Admin.is_exited.is_(None)),
        or_(Admin.is_active == True, Admin.is_active.is_(None)),
    )


def _hr_punch_location_in_out(punch):
    """First session → in status; last session → out status."""
    if not punch:
        return "", ""
    sessions = getattr(punch, "sessions", None) or []
    if not sessions:
        return "", ""
    ordered = sorted(sessions, key=lambda s: s.clock_in)
    first, last = ordered[0], ordered[-1]
    return _hr_session_geo_in(first), _hr_session_geo_out(last)


def _hash_ex_employee_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _abs_path_from_rel(rel: str):
    return os.path.normpath(os.path.join(current_app.root_path, "static", "uploads", rel))


def _ex_employee_download_name(display_name: str, stored_rel_path: str, abs_path: str) -> str:
    """Ensure downloaded files keep the original extension (e.g. .png, .pdf)."""
    name = (display_name or "").strip() or "document"
    base = os.path.basename(name)
    if "." in base and not base.endswith("."):
        return name
    ext = os.path.splitext(abs_path)[1] or os.path.splitext(stored_rel_path or "")[1]
    if ext and not name.lower().endswith(ext.lower()):
        return f"{name}{ext}"
    return name


def _delete_ex_share_and_files(share: ExEmployeeDocShare):
    """Remove DB rows and stored files for a share."""
    sid = share.id
    file_rows = ExEmployeeDocFile.query.filter_by(share_id=sid).all()
    share_dirs = set()
    for f in file_rows:
        path = _abs_path_from_rel(f.stored_rel_path)
        share_dirs.add(os.path.dirname(path))
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
        db.session.delete(f)
    fresh = ExEmployeeDocShare.query.get(sid)
    if fresh:
        db.session.delete(fresh)
    db.session.commit()
    for d in share_dirs:
        try:
            if os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
        except OSError:
            pass


from functools import wraps

def hr_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        from .plan_features import can_access_hr_operations

        if not can_access_hr_operations(get_jwt()):
            return jsonify({
                "success": False,
                "message": "HR access required"
            }), 403
        return fn(*args, **kwargs)
    return wrapper


def _sync_probation_after_doj_change(admin):
    """Create or realign probation review rows when DOJ changes (no commit)."""
    try:
        from .commands.probation import sync_probation_for_admin

        sync_probation_for_admin(admin)
    except Exception as e:
        current_app.logger.warning("probation sync after DOJ change failed: %s", e)


def _delete_punch_for_admin_on_date(admin_id, punch_date):
    """
    Remove the Punch row and all PunchSession rows for this employee + calendar date.
    Returns True if a punch row existed and was removed.
    """
    punch = Punch.query.filter_by(admin_id=admin_id, punch_date=punch_date).first()
    if not punch:
        return False
    PunchSession.query.filter_by(punch_id=punch.id).delete(synchronize_session=False)
    db.session.delete(punch)
    return True


MASTER_TYPE_DEPARTMENT = "department"
MASTER_TYPE_CIRCLE = "circle"
MASTER_TYPES = {MASTER_TYPE_DEPARTMENT, MASTER_TYPE_CIRCLE}

# Default job titles (seed list); HR may also assign custom titles that pass validation.
ALLOWED_PROFILE_DESIGNATIONS = frozenset({
    'Test Engineer', 'Senior Test Engineer', 'QA Engineer', 'DT Engineer',
    'Technical Service Engineer', 'Associate Software Engineer', 'Software Engineer',
    'Senior Software Engineer', 'Project Lead', 'Project Manager',
    'Vice President-Sales and Operation', 'GM-Electronics Security',
    'Deputy Manager - Operations and Admin', 'Technical Accounts Manager', 'Accounts Manager',
    'Accounts Executive', 'Senior Executive - HR', 'HR Executive', 'Inventory Executive',
    'Office Boy', 'Business Development Management', 'Sales Executive', 'Circle Head',
    'Delivery Head', 'Senior Manager - Auditor', 'Travel Executive', 'Visa Executive',
    'Tender Executive',
})

DESIGNATION_MIN_LEN = 2
DESIGNATION_MAX_LEN = 100
_DESIGNATION_PATTERN = re.compile(r"^[\w\s.\-&/'(),]+$", re.UNICODE)
_INVALID_DESIGNATION_VALUES = frozenset({"not specified", "-", "n/a", "na", "none"})


def _normalize_profile_designation(value):
    return (value or "").strip()


def _is_valid_profile_designation(value):
    designation = _normalize_profile_designation(value)
    if len(designation) < DESIGNATION_MIN_LEN or len(designation) > DESIGNATION_MAX_LEN:
        return False
    if designation.lower() in _INVALID_DESIGNATION_VALUES:
        return False
    return bool(_DESIGNATION_PATTERN.match(designation))


def _is_allowed_profile_designation(value):
    return _is_valid_profile_designation(value)


@hr.route("/designations", methods=["GET"])
@jwt_required()
@hr_required
def list_profile_designations():
    """Distinct designations in use, merged with the default seed list."""
    defaults = sorted(ALLOWED_PROFILE_DESIGNATIONS)
    rows = (
        db.session.query(Employee.designation)
        .filter(Employee.designation.isnot(None), Employee.admin_id.in_(tenant_admin_ids()))
        .distinct()
        .all()
    )
    in_use = sorted({
        (row[0] or "").strip()
        for row in rows
        if (row[0] or "").strip() and _is_valid_profile_designation(row[0])
    })
    merged = sorted(set(defaults) | set(in_use))
    return jsonify({"success": True, "designations": merged}), 200


def _upsert_employee_designation_for_admin(admin, designation):
    """Create or update employees row so profile designation is set by HR at signup."""
    designation = (designation or "").strip()
    if not designation:
        return None

    employee = Employee.query.filter_by(admin_id=admin.id).first()
    if employee:
        employee.designation = designation
        return employee

    name = ((admin.first_name or admin.user_name or "Employee") or "Employee").strip()[:100]
    email = (admin.email or "").strip()
    if not email:
        email = f"user{admin.id}@local.saffotech.com"
    else:
        taken = Employee.query.filter(
            func.lower(Employee.email) == email.lower()
        ).first()
        if taken:
            email = f"user{admin.id}@local.saffotech.com"

    emp_id = ((admin.emp_id or f"EMP{admin.id}") or f"EMP{admin.id}").strip()[:50]
    if Employee.query.filter_by(emp_id=emp_id).first():
        emp_id = f"EMP{admin.id}"

    mobile = (admin.mobile or "0000000000").strip()[:20] or "0000000000"

    employee = Employee(
        admin_id=admin.id,
        name=name,
        email=email[:100],
        father_name="N/A",
        mother_name="N/A",
        marital_status="Single",
        dob=date(1990, 1, 1),
        emp_id=emp_id,
        mobile=mobile,
        gender="prefer_not_to_say",
        emergency_mobile=mobile[:50],
        nationality="Indian",
        blood_group="O+",
        designation=designation,
    )
    db.session.add(employee)
    return employee


def _norm_circle_name(value):
    return (value or "").strip().lower()


def _serialize_circle_history_row(row, admin=None):
    adm = admin or row.admin
    return {
        "id": row.id,
        "admin_id": row.admin_id,
        "emp_id": getattr(adm, "emp_id", None) if adm else None,
        "employee_name": getattr(adm, "first_name", None) if adm else None,
        "employee_email": getattr(adm, "email", None) if adm else None,
        "from_circle": row.from_circle,
        "to_circle": row.to_circle,
        "effective_from": row.effective_from.isoformat() if row.effective_from else None,
        "effective_to": row.effective_to.isoformat() if row.effective_to else None,
        "notes": row.notes,
        "recorded_by": row.recorded_by,
        "recorded_at": isoformat_api(row.recorded_at),
    }


def _close_open_circle_segment(admin_id, new_effective_from):
    open_row = (
        EmployeeCircleHistory.query.filter_by(admin_id=admin_id, effective_to=None)
        .order_by(EmployeeCircleHistory.effective_from.desc())
        .first()
    )
    if not open_row or not new_effective_from:
        return
    prev_end = new_effective_from - timedelta(days=1)
    if open_row.effective_from and prev_end >= open_row.effective_from:
        open_row.effective_to = prev_end
    else:
        open_row.effective_to = new_effective_from


def _log_initial_circle_assignment(admin, recorded_by, notes=None):
    circle = (getattr(admin, "circle", None) or "").strip()
    if not circle or not getattr(admin, "id", None):
        return
    effective = getattr(admin, "doj", None) or date.today()
    db.session.add(
        EmployeeCircleHistory(
            admin_id=admin.id,
            from_circle=None,
            to_circle=circle[:50],
            effective_from=effective,
            effective_to=None,
            notes=(notes or "Initial circle on onboarding")[:500],
            recorded_by=recorded_by,
        )
    )


def _apply_circle_transfer(admin, new_circle, effective_from, recorded_by, notes=None):
    """Update admin.circle and append history when circle actually changes."""
    old_circle = (getattr(admin, "circle", None) or "").strip()
    new_circle = (new_circle or "").strip()
    if not new_circle:
        return False, "New circle is required."
    if _norm_circle_name(old_circle) == _norm_circle_name(new_circle):
        admin.circle = new_circle[:50]
        return True, None

    if not effective_from:
        return False, "circle_effective_from is required when changing circle."

    if getattr(admin, "doj", None) and effective_from < admin.doj:
        return False, "Effective date cannot be before date of joining."

    from .notice_settings import notice_period_days_for
    admin.notice_period_days = notice_period_days_for(admin)
    _close_open_circle_segment(admin.id, effective_from)
    db.session.add(
        EmployeeCircleHistory(
            admin_id=admin.id,
            from_circle=old_circle[:50] if old_circle else None,
            to_circle=new_circle[:50],
            effective_from=effective_from,
            effective_to=None,
            notes=(notes or "").strip()[:500] or None,
            recorded_by=recorded_by,
        )
    )
    admin.circle = new_circle[:50]
    return True, None


HOLIDAY_DATE_TEMPLATES = [
    {"holiday_name": "NEW YEAR DAY", "month": 1, "day": 1, "is_optional": False},
    {"holiday_name": "REPUBLIC DAY", "month": 1, "day": 26, "is_optional": False},
    {"holiday_name": "HOLI", "month": 3, "day": 3, "is_optional": False},
    {"holiday_name": "GUDI PADWA", "month": 3, "day": 19, "is_optional": True},
    {"holiday_name": "EID", "month": 3, "day": 21, "is_optional": True},
    {"holiday_name": "MAHARASHTRA DAY", "month": 5, "day": 1, "is_optional": False},
    {"holiday_name": "INDEPENDENCE DAY", "month": 8, "day": 15, "is_optional": False},
    {"holiday_name": "GANESH CHATURTHI", "month": 9, "day": 14, "is_optional": False},
    {"holiday_name": "GANDHI JAYANTI", "month": 10, "day": 2, "is_optional": False},
    {"holiday_name": "DUSSERA", "month": 10, "day": 20, "is_optional": False},
    {"holiday_name": "DIWALI", "month": 11, "day": 8, "is_optional": False},
    {"holiday_name": "GOVARDHAN PUJA", "month": 11, "day": 10, "is_optional": False},
    {"holiday_name": "BHAUBIJ", "month": 11, "day": 11, "is_optional": False},
    {"holiday_name": "CHRISTMAS DAY", "month": 12, "day": 25, "is_optional": True},
]

DAY_NAMES = {
    0: "MONDAY",
    1: "TUESDAY",
    2: "WEDNESDAY",
    3: "THURSDAY",
    4: "FRIDAY",
    5: "SATURDAY",
    6: "SUNDAY",
}


def _clean_master_name(value):
    return str(value or "").strip()


def _master_type_or_400(raw_type):
    master_type = str(raw_type or "").strip().lower()
    if master_type not in MASTER_TYPES:
        return None
    return master_type


def _get_master_values(master_type):
    from .cache import active_master_names

    return active_master_names(get_current_tenant_id(), master_type)


def _is_allowed_master_value(master_type, value):
    val = _clean_master_name(value)
    if not val:
        return False
    count = (
        master_query().filter(
            MasterData.master_type == master_type,
            MasterData.is_active.is_(True),
            db.func.lower(MasterData.name) == val.lower(),
        ).count()
    )
    return count > 0


def _parse_year_or_400(value):
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    if year < 2000 or year > 2100:
        return None
    return year


def _serialize_holiday(row, sr_no=None):
    dt = row.holiday_date
    day_name = DAY_NAMES.get(dt.weekday(), "")
    return {
        "id": row.id,
        "sr_no": sr_no,
        "year": row.year,
        "holiday_name": row.holiday_name,
        "holiday_date": dt.isoformat() if dt else None,
        "display_date": dt.strftime("%d-%m-%Y") if dt else None,
        "day": day_name,
        "is_optional": bool(row.is_optional),
        "is_active": bool(row.is_active),
        "not_observe": bool(getattr(row, "not_observe", False)),
        "circle": holiday_circle_norm(getattr(row, "circle", None)),
        "source": "overlay" if holiday_circle_norm(getattr(row, "circle", None)) else "company",
    }


def _serialize_resolved_holiday(item, sr_no=None):
    from .cache import holiday_as_date

    dt = holiday_as_date(item.get("holiday_date"))
    day_name = DAY_NAMES.get(dt.weekday(), "") if dt else ""
    return {
        "id": item.get("id"),
        "sr_no": sr_no,
        "year": item.get("year"),
        "holiday_name": item.get("holiday_name"),
        "holiday_date": dt.isoformat() if dt else item.get("holiday_date"),
        "display_date": dt.strftime("%d-%m-%Y") if dt else None,
        "day": day_name,
        "is_optional": bool(item.get("is_optional")),
        "is_active": bool(item.get("is_active", True)),
        "not_observe": bool(item.get("not_observe")),
        "circle": holiday_circle_norm(item.get("circle")),
        "source": item.get("source") or "",
    }


def _seed_holidays_for_year(year, overwrite=False, tenant_id=None):
    tid = tenant_id if tenant_id is not None else get_current_tenant_id()
    existing = holiday_query(tid).filter(HolidayCalendar.year == year, holiday_scope_clause("")).all()
    if existing and not overwrite:
        return existing

    if overwrite and existing:
        holiday_query(tid).filter(HolidayCalendar.year == year, holiday_scope_clause("")).delete(
            synchronize_session=False
        )
        db.session.flush()

    rows = []
    for item in HOLIDAY_DATE_TEMPLATES:
        rows.append(
            HolidayCalendar(
                tenant_id=tid,
                year=year,
                holiday_name=item["holiday_name"],
                holiday_date=date(year, item["month"], item["day"]),
                circle="",
                is_optional=bool(item["is_optional"]),
                is_active=True,
                not_observe=False,
            )
        )
    db.session.add_all(rows)
    db.session.commit()
    from .cache import bump_holidays

    bump_holidays(tid)
    return rows


def _list_year_holidays(year, circle=""):
    return (
        holiday_query()
        .filter(
            HolidayCalendar.year == year,
            HolidayCalendar.is_active.is_(True),
            holiday_scope_clause(circle),
        )
        .order_by(HolidayCalendar.holiday_date.asc(), HolidayCalendar.id.asc())
        .all()
    )


def _overlay_circle_summaries(year):
    rows = (
        holiday_query()
        .filter(
            HolidayCalendar.year == year,
            HolidayCalendar.is_active.is_(True),
            ~holiday_scope_clause(""),
        )
        .all()
    )
    counts = {}
    for row in rows:
        name = holiday_circle_norm(getattr(row, "circle", None))
        if not name:
            continue
        counts[name] = counts.get(name, 0) + 1
    return [{"circle": name, "count": counts[name]} for name in sorted(counts, key=str.lower)]


def _copy_company_holidays_to_circle(year, circle):
    company_rows = _list_year_holidays(year, "")
    for src in company_rows:
        existing = (
            holiday_query()
            .filter(
                HolidayCalendar.year == year,
                holiday_scope_clause(circle),
                db.func.lower(HolidayCalendar.holiday_name) == src.holiday_name.lower(),
            )
            .first()
        )
        if existing:
            existing.holiday_name = src.holiday_name[:120]
            existing.holiday_date = src.holiday_date
            existing.is_optional = bool(src.is_optional)
            existing.is_active = True
            existing.not_observe = False
            continue
        db.session.add(
            HolidayCalendar(
                tenant_id=get_current_tenant_id(),
                year=year,
                holiday_name=src.holiday_name[:120],
                holiday_date=src.holiday_date,
                circle=circle,
                is_optional=bool(src.is_optional),
                is_active=True,
                not_observe=False,
            )
        )


@hr.route("/holidays", methods=["GET"])
@jwt_required()
@hr_required
def list_holidays_for_year():
    year = _parse_year_or_400(request.args.get("year", date.today().year))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400

    auto_seed = str(request.args.get("auto_seed", "1")).strip() != "0"
    circle = holiday_circle_norm(request.args.get("circle"))
    rows = _list_year_holidays(year, circle)
    if not rows and auto_seed and not circle:
        _seed_holidays_for_year(year, overwrite=False)
        rows = _list_year_holidays(year, "")

    payload = {
        "success": True,
        "year": year,
        "circle": circle,
        "holidays": [_serialize_holiday(r, idx + 1) for idx, r in enumerate(rows)],
    }
    if not circle:
        payload["overlay_circles"] = _overlay_circle_summaries(year)
    else:
        from .holiday_resolver import resolved_holidays_for_year

        resolved = resolved_holidays_for_year(get_current_tenant_id(), year, circle)
        resolved.sort(key=lambda p: (p.get("holiday_date") or "", p.get("holiday_name") or ""))
        payload["resolved"] = [_serialize_resolved_holiday(p, idx + 1) for idx, p in enumerate(resolved)]
    return jsonify(payload), 200


@hr.route("/holidays/user", methods=["GET"])
@jwt_required()
def list_holidays_for_user_view():
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    year = _parse_year_or_400(request.args.get("year", date.today().year))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400

    auto_seed = str(request.args.get("auto_seed", "1")).strip() != "0"
    if auto_seed and not _list_year_holidays(year, ""):
        _seed_holidays_for_year(year, overwrite=False)

    from .holiday_resolver import observed_holidays_for_year

    today = date.today()
    circle = holiday_circle_norm(circle_on_date(admin, today))
    payloads = observed_holidays_for_year(get_current_tenant_id(), year, circle)
    payloads.sort(key=lambda p: (p.get("holiday_date") or "", p.get("holiday_name") or ""))
    return jsonify(
        {
            "success": True,
            "year": year,
            "circle": circle,
            "holidays": [_serialize_resolved_holiday(p, idx + 1) for idx, p in enumerate(payloads)],
        }
    ), 200


@hr.route("/holidays/seed-year", methods=["POST"])
@jwt_required()
@hr_required
def seed_holidays_for_year():
    data = request.get_json(silent=True) or {}
    year = _parse_year_or_400(data.get("year"))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400

    overwrite = bool(data.get("overwrite", False))
    _seed_holidays_for_year(year, overwrite=overwrite)
    rows = (
        holiday_query().filter(
            HolidayCalendar.year == year,
            HolidayCalendar.is_active.is_(True),
            holiday_scope_clause(""),
        )
        .order_by(HolidayCalendar.holiday_date.asc(), HolidayCalendar.id.asc())
        .all()
    )
    return jsonify(
        {
            "success": True,
            "message": "Holiday list generated successfully",
            "year": year,
            "holidays": [_serialize_holiday(r, idx + 1) for idx, r in enumerate(rows)],
        }
    ), 200


@hr.route("/holidays/circle-calendar", methods=["POST"])
@jwt_required()
@hr_required
def create_circle_holiday_calendar():
    data = request.get_json(silent=True) or {}
    year = _parse_year_or_400(data.get("year"))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400
    circle = holiday_circle_norm(data.get("circle"))
    if not circle:
        return jsonify({"success": False, "message": "circle is required"}), 400
    if not _is_allowed_master_value(MASTER_TYPE_CIRCLE, circle):
        return jsonify({"success": False, "message": f"Unknown circle '{circle}'"}), 400

    copy_from_company = bool(data.get("copy_from_company", True))
    if copy_from_company:
        if not _list_year_holidays(year, ""):
            _seed_holidays_for_year(year, overwrite=False)
        _copy_company_holidays_to_circle(year, circle)
        db.session.commit()
        from .cache import bump_holidays

        bump_holidays()

    rows = _list_year_holidays(year, circle)
    return jsonify(
        {
            "success": True,
            "year": year,
            "circle": circle,
            "copied": copy_from_company,
            "overlay_circles": _overlay_circle_summaries(year),
            "holidays": [_serialize_holiday(r, idx + 1) for idx, r in enumerate(rows)],
        }
    ), 200


@hr.route("/holidays/circle-calendar", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_circle_holiday_calendar():
    data = request.get_json(silent=True) or {}
    year = _parse_year_or_400(data.get("year") or request.args.get("year"))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400
    circle = holiday_circle_norm(data.get("circle") or request.args.get("circle"))
    if not circle:
        return jsonify({"success": False, "message": "circle is required"}), 400

    rows = holiday_query().filter(HolidayCalendar.year == year, holiday_scope_clause(circle)).all()
    if not rows:
        return jsonify({"success": False, "message": f"No overlay calendar for {circle}"}), 404
    for row in rows:
        row.is_active = False
    db.session.commit()
    from .cache import bump_holidays

    bump_holidays()
    return jsonify(
        {
            "success": True,
            "message": f"Removed custom calendar for {circle}",
            "year": year,
            "circle": circle,
            "overlay_circles": _overlay_circle_summaries(year),
        }
    ), 200


@hr.route("/holidays", methods=["POST"])
@jwt_required()
@hr_required
def create_holiday():
    data = request.get_json(silent=True) or {}
    year = _parse_year_or_400(data.get("year"))
    if not year:
        return jsonify({"success": False, "message": "Invalid year. Allowed range: 2000-2100"}), 400

    holiday_name = str(data.get("holiday_name") or "").strip()
    if not holiday_name:
        return jsonify({"success": False, "message": "holiday_name is required"}), 400

    raw_date = str(data.get("holiday_date") or "").strip()
    if not raw_date:
        return jsonify({"success": False, "message": "holiday_date is required (YYYY-MM-DD)"}), 400
    try:
        parsed_date = datetime.fromisoformat(raw_date[:10]).date()
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "holiday_date must be YYYY-MM-DD"}), 400
    if parsed_date.year != year:
        return jsonify(
            {
                "success": False,
                "message": f"holiday_date year ({parsed_date.year}) must match selected year ({year})",
            }
        ), 400

    is_optional = bool(data.get("is_optional", False))
    not_observe = bool(data.get("not_observe", False))
    circle = holiday_circle_norm(data.get("circle"))
    if circle and not _is_allowed_master_value(MASTER_TYPE_CIRCLE, circle):
        return jsonify({"success": False, "message": f"Unknown circle '{circle}'"}), 400

    existing = holiday_query().filter(
        HolidayCalendar.year == year,
        holiday_scope_clause(circle),
        db.func.lower(HolidayCalendar.holiday_name) == holiday_name.lower(),
    ).first()
    if existing:
        if existing.is_active:
            return jsonify(
                {
                    "success": False,
                    "message": f"Holiday '{holiday_name}' already exists for {year}",
                }
            ), 409
        existing.holiday_name = holiday_name[:120]
        existing.holiday_date = parsed_date
        existing.is_optional = is_optional
        existing.is_active = True
        existing.not_observe = not_observe if circle else False
        db.session.commit()
        from .cache import bump_holidays

        bump_holidays()
        return jsonify(
            {
                "success": True,
                "message": "Holiday restored",
                "holiday": _serialize_holiday(existing),
            }
        ), 200

    row = HolidayCalendar(
        tenant_id=get_current_tenant_id(),
        year=year,
        holiday_name=holiday_name[:120],
        holiday_date=parsed_date,
        circle=circle,
        is_optional=is_optional,
        is_active=True,
        not_observe=not_observe if circle else False,
    )
    try:
        db.session.add(row)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(
            {
                "success": False,
                "message": f"Holiday '{holiday_name}' already exists for {year}",
            }
        ), 409

    from .cache import bump_holidays

    bump_holidays()
    return jsonify(
        {
            "success": True,
            "message": "Holiday added successfully",
            "holiday": _serialize_holiday(row),
        }
    ), 201


@hr.route("/holidays/<int:holiday_id>", methods=["PUT"])
@jwt_required()
@hr_required
def update_holiday(holiday_id):
    row = holiday_query().filter(HolidayCalendar.id == holiday_id).first()
    if not row:
        return jsonify({"success": False, "message": "Holiday not found"}), 404

    data = request.get_json(silent=True) or {}

    if "holiday_name" in data:
        holiday_name = str(data.get("holiday_name") or "").strip()
        if not holiday_name:
            return jsonify({"success": False, "message": "holiday_name cannot be empty"}), 400
        dup = holiday_query().filter(
            HolidayCalendar.year == row.year,
            HolidayCalendar.id != row.id,
            HolidayCalendar.is_active.is_(True),
            holiday_scope_clause(getattr(row, "circle", "")),
            db.func.lower(HolidayCalendar.holiday_name) == holiday_name.lower(),
        ).first()
        if dup:
            return jsonify(
                {
                    "success": False,
                    "message": f"Holiday '{holiday_name}' already exists for {row.year}",
                }
            ), 409
        row.holiday_name = holiday_name[:120]

    if "holiday_date" in data:
        raw_date = str(data.get("holiday_date") or "").strip()
        try:
            parsed_date = datetime.fromisoformat(raw_date[:10]).date()
        except (ValueError, TypeError):
            return jsonify({"success": False, "message": "holiday_date must be YYYY-MM-DD"}), 400
        if parsed_date.year != row.year:
            return jsonify({"success": False, "message": f"holiday_date year must remain {row.year}"}), 400
        row.holiday_date = parsed_date

    if "is_optional" in data:
        row.is_optional = bool(data.get("is_optional"))

    if "not_observe" in data:
        if holiday_circle_norm(getattr(row, "circle", None)):
            row.not_observe = bool(data.get("not_observe"))
        else:
            row.not_observe = False

    if "is_active" in data:
        row.is_active = bool(data.get("is_active"))

    db.session.commit()
    from .cache import bump_holidays

    bump_holidays()
    return jsonify({"success": True, "holiday": _serialize_holiday(row)}), 200


@hr.route("/holidays/<int:holiday_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_holiday(holiday_id):
    row = holiday_query().filter(HolidayCalendar.id == holiday_id).first()
    if not row:
        return jsonify({"success": False, "message": "Holiday not found"}), 404
    if not row.is_active:
        return jsonify({"success": False, "message": "Holiday already removed"}), 409

    row.is_active = False
    db.session.commit()
    from .cache import bump_holidays

    bump_holidays()
    return jsonify(
        {
            "success": True,
            "message": f"Removed: {row.holiday_name}",
        }
    ), 200


@hr.route("/master/options", methods=["GET"])
@jwt_required()
@hr_required
def master_options():
    departments = _get_master_values(MASTER_TYPE_DEPARTMENT)
    circles = _get_master_values(MASTER_TYPE_CIRCLE)
    return jsonify(
        {
            "success": True,
            "departments": departments,
            "circles": circles,
        }
    ), 200


@hr.route("/master/<string:master_type>", methods=["GET"])
@jwt_required()
@hr_required
def list_master_data(master_type):
    parsed_type = _master_type_or_400(master_type)
    if not parsed_type:
        return jsonify({"success": False, "message": "Invalid master type"}), 400

    rows = (
        master_query().filter_by(master_type=parsed_type, is_active=True)
        .order_by(MasterData.name.asc())
        .all()
    )
    return jsonify(
        {
            "success": True,
            "master_type": parsed_type,
            "items": [{"id": row.id, "name": row.name} for row in rows],
        }
    ), 200


@hr.route("/master/<string:master_type>", methods=["POST"])
@jwt_required()
@hr_required
def create_master_data(master_type):
    parsed_type = _master_type_or_400(master_type)
    if not parsed_type:
        return jsonify({"success": False, "message": "Invalid master type"}), 400

    data = request.get_json() or {}
    name = _clean_master_name(data.get("name"))
    if not name:
        return jsonify({"success": False, "message": "name is required"}), 400

    # Reserved emp_type values used for system Admin panel access — HR cannot add these as departments.
    if parsed_type == MASTER_TYPE_DEPARTMENT:
        reserved = {"admin", "administrator", "administration"}
        if name.lower() in reserved:
            return jsonify({
                "success": False,
                "message": "Admin cannot be added as a department. This value is reserved for system administrators.",
            }), 400
    from .plan_features import reserved_platform_role_error

    reserved_err = reserved_platform_role_error(get_current_tenant_id(), name)
    if reserved_err:
        return jsonify({"success": False, "message": reserved_err}), 400

    existing = master_query().filter(
        MasterData.master_type == parsed_type,
        db.func.lower(MasterData.name) == name.lower(),
    ).first()

    if existing and existing.is_active:
        return jsonify({"success": False, "message": "Value already exists"}), 409

    if existing and not existing.is_active:
        existing.is_active = True
        existing.name = name
        db.session.commit()
        from .cache import bump_master

        bump_master()
        return jsonify(
            {
                "success": True,
                "message": "Value restored successfully",
                "item": {"id": existing.id, "name": existing.name},
            }
        ), 200

    row = MasterData(tenant_id=get_current_tenant_id(), master_type=parsed_type, name=name, is_active=True)
    db.session.add(row)
    db.session.commit()
    from .cache import bump_master

    bump_master()
    return jsonify(
        {
            "success": True,
            "message": "Value added successfully",
            "item": {"id": row.id, "name": row.name},
        }
    ), 201


@hr.route("/master/<string:master_type>/<int:item_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_master_data(master_type, item_id):
    parsed_type = _master_type_or_400(master_type)
    if not parsed_type:
        return jsonify({"success": False, "message": "Invalid master type"}), 400

    row = master_query().filter_by(id=item_id, master_type=parsed_type, is_active=True).first()
    if not row:
        return jsonify({"success": False, "message": "Item not found"}), 404

    if parsed_type == MASTER_TYPE_DEPARTMENT:
        in_use = (
            tenant_admin_query().filter(
                *_enabled_non_exited_admin_filters(),
                db.func.lower(db.func.coalesce(Admin.emp_type, "")) == row.name.lower(),
            ).count()
            > 0
        )
    else:
        # Only active employees block circle removal; exited staff keep circle on their
        # Admin row so Archive search/filter still works after the master value is retired.
        in_use = (
            tenant_admin_query().filter(
                *_enabled_non_exited_admin_filters(),
                db.func.lower(db.func.coalesce(Admin.circle, "")) == row.name.lower(),
            ).count()
            > 0
        )

    if in_use:
        return jsonify(
            {
                "success": False,
                "message": "Cannot delete value because it is in use by active employees",
            }
        ), 409

    row.is_active = False
    db.session.commit()
    from .cache import bump_master

    bump_master()
    return jsonify({"success": True, "message": "Value deleted successfully"}), 200


@hr.route("/notice-policy", methods=["GET"])
@jwt_required()
@hr_required
def hr_notice_policy():
    from .notice_settings import hiring_policy
    return jsonify(success=True, **hiring_policy(request.args.get("circle"), get_current_tenant_id()))


@hr.route("/signup", methods=["POST"])
@jwt_required()
@hr_required
def signup_api():
    data = request.get_json() or {}

    required_fields = [
        "email",
        "first_name",
        "user_name",
        "mobile",
        "emp_id",
        "doj",
        "emp_type",
        "circle",
        "designation",
    ]

    missing = [f for f in required_fields if not data.get(f)]
    if missing:
        return jsonify({
            "success": False,
            "message": f"Missing fields: {', '.join(missing)}"
        }), 400

    # -------------------------
    # DOJ validation
    # -------------------------
    try:
        doj = datetime.fromisoformat(str(data["doj"]).strip()[:10]).date()
    except (ValueError, TypeError):
        return jsonify({
            "success": False,
            "message": "Invalid DOJ format (YYYY-MM-DD)"
        }), 400

    # Trim to fit DB column lengths (Admin: mobile=15, emp_id=10)
    email = re.sub(r"\s+", "", str(data["email"])).strip().lower()
    first_name = str(data["first_name"]).strip()[:150]
    user_name = str(data["user_name"]).strip()[:120]
    mobile = str(data["mobile"]).strip().replace(" ", "")[:15]
    emp_id = str(data["emp_id"]).strip()[:10]
    emp_type = str(data["emp_type"]).strip()[:50] if data.get("emp_type") else ""
    circle = str(data["circle"]).strip()[:50] if data.get("circle") else ""

    if not _is_allowed_master_value(MASTER_TYPE_DEPARTMENT, emp_type):
        return jsonify({
            "success": False,
            "message": "Invalid employee type. Please add it from Add Department first."
        }), 400

    from .plan_features import reserved_platform_role_error
    reserved_err = reserved_platform_role_error(get_current_tenant_id(), emp_type) or reserved_platform_role_error(
        get_current_tenant_id(), circle
    )
    if reserved_err:
        return jsonify({"success": False, "message": reserved_err}), 400

    if not _is_allowed_master_value(MASTER_TYPE_CIRCLE, circle):
        return jsonify({
            "success": False,
            "message": "Invalid circle. Please add it from Add Circle first."
        }), 400

    designation = str(data.get("designation") or "").strip()
    if not _is_valid_profile_designation(designation):
        return jsonify({
            "success": False,
            "message": "Invalid designation. Use 2–100 characters (letters, numbers, spaces, and common punctuation)."
        }), 400

    offer_ctc_raw = data.get("offer_annual_ctc") or data.get("annual_ctc")
    hire_meta = {}
    if offer_ctc_raw not in (None, ""):
        try:
            from .compensation_band_service import validate_ctc_for_position
            band_err = validate_ctc_for_position(
                circle=circle,
                emp_type=emp_type,
                grade=designation,
                proposed_annual_ctc=float(offer_ctc_raw),
            )
            if band_err:
                return jsonify({"success": False, "message": band_err}), 400
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Invalid offer annual CTC value"}), 400

    hr_email = get_jwt().get("email")

    try:
        employment_fields = resolve_employment_payload(data, doj=doj, for_create=True)
    except EmploymentStatusError as emp_err:
        return jsonify({"success": False, "message": str(emp_err)}), 400

    from .approval_settings import approval_required, maybe_notify_bypass
    from .employee_profile_change_service import signup_identifier_conflict, stage_signup_request

    hr_tenant_id = get_current_tenant_id()
    conflict = signup_identifier_conflict(
        hr_tenant_id,
        email=email,
        user_name=user_name,
        mobile=mobile,
        emp_id=emp_id,
    )
    if conflict:
        return jsonify({"success": False, "message": conflict}), 409

    from .notice_settings import signup_notice
    try:
        notice_days, notice_source = signup_notice(data, circle, hr_tenant_id)
    except (TypeError, ValueError) as exc:
        return jsonify(success=False, message=str(exc)), 400

    signup_payload = {
        "notice_period_days": notice_days,
        "notice_source": notice_source,
        "email": email,
        "first_name": first_name,
        "user_name": user_name,
        "mobile": mobile,
        "emp_id": emp_id,
        "doj": doj.isoformat(),
        "emp_type": emp_type,
        "circle": circle,
        "designation": designation,
        "employment_status": data.get("employment_status"),
        "probation_start_date": data.get("probation_start_date"),
        "probation_end_date": data.get("probation_end_date"),
        "probation_duration_months": data.get("probation_duration_months"),
        "offer_annual_ctc": offer_ctc_raw,
        "candidate_id": data.get("candidate_id"),
        "circle_effective_from": data.get("circle_effective_from"),
        "circle_transfer_notes": data.get("circle_transfer_notes"),
    }
    if not approval_required("signup"):
        from .email import send_welcome_email

        new_admin = materialize_employee_signup(signup_payload, hr_email)
        db.session.commit()
        try:
            send_welcome_email(new_admin, signup_payload)
        except Exception as mail_err:
            current_app.logger.warning("Welcome email failed after direct signup: %s", mail_err)
        maybe_notify_bypass(
            "signup",
            f"HR created employee {first_name} ({email}) without Admin approval.",
            tenant_id=hr_tenant_id,
        )
        return jsonify({
            "success": True,
            "pending_approval": False,
            "message": "Employee created successfully.",
            "admin_id": new_admin.id,
        }), 201

    stage_signup_request(signup_payload)
    db.session.commit()
    return jsonify({
        "success": True,
        "pending_approval": True,
        "message": (
            "Signup sent for Admin approval. The employee account is created, "
            "and they can sign in, only after an Admin approves it."
        ),
    }), 201


def materialize_employee_signup(data, performed_by):
    """Create the employee from an approved signup payload. Caller commits and sends mail."""
    email = re.sub(r"\s+", "", str(data["email"])).strip().lower()
    first_name = str(data["first_name"]).strip()[:150]
    user_name = str(data["user_name"]).strip()[:120]
    mobile = str(data["mobile"]).strip().replace(" ", "")[:15]
    emp_id = str(data["emp_id"]).strip()[:10]
    emp_type = str(data["emp_type"]).strip()[:50]
    circle = str(data["circle"]).strip()[:50]
    designation = str(data.get("designation") or "").strip()
    doj = datetime.fromisoformat(str(data["doj"]).strip()[:10]).date()
    offer_ctc_raw = data.get("offer_annual_ctc") or data.get("annual_ctc")
    hr_email = performed_by
    hr_tenant_id = get_current_tenant_id()
    employment_fields = resolve_employment_payload(data, doj=doj, for_create=True)
    try:
        tenant_admins = tenant_admin_query(hr_tenant_id)

        existing_conflict = tenant_admins.filter(
            (Admin.email == email) |
            (Admin.user_name == user_name) |
            (Admin.mobile == mobile) |
            (Admin.emp_id == emp_id)
        ).first()

        if existing_conflict and existing_conflict.is_onboarded():
            raise ValueError("Email, User name, Mobile or Employee ID already exists. Use different values.")

        admin = tenant_admins.filter(Admin.email == email).first()

        # ======================================================
        # CASE 1: Existing user (partial record, e.g. email stub)
        # ======================================================
        if admin:
            if admin.is_onboarded():
                raise ValueError("User already fully registered")

            # Upgrade existing user
            if admin.tenant_id is None:
                admin.tenant_id = hr_tenant_id
            admin.first_name = first_name
            admin.user_name = user_name
            admin.mobile = mobile
            admin.emp_id = emp_id
            admin.doj = doj
            admin.emp_type = emp_type
            admin.is_active = True
            admin.is_exited = False

            if _norm_circle_name(admin.circle) != _norm_circle_name(circle):
                eff_raw = data.get("circle_effective_from")
                try:
                    eff_date = (
                        datetime.fromisoformat(str(eff_raw).strip()[:10]).date()
                        if eff_raw
                        else (admin.doj or date.today())
                    )
                except (ValueError, TypeError):
                    raise ValueError("Invalid circle_effective_from (YYYY-MM-DD)")
                ok, err = _apply_circle_transfer(
                    admin,
                    circle,
                    eff_date,
                    hr_email,
                    data.get("circle_transfer_notes"),
                )
                if not ok:
                    raise ValueError(err or "Could not apply the circle.")
            else:
                admin.circle = circle

            action = "UPGRADE_EXISTING_USER"

        # ======================================================
        # CASE 2: Brand new employee
        # ======================================================
        else:
            admin = Admin(
                tenant_id=hr_tenant_id,
                email=email,
                first_name=first_name,
                user_name=user_name,
                mobile=mobile,
                emp_id=emp_id,
                doj=doj,
                emp_type=emp_type,
                circle=circle,
                is_active=True,
                is_exited=False
            )

            db.session.add(admin)
            db.session.flush()  # get admin.id

            # Initialize leave balance (all NOT NULL columns — matches leave_accrual / compoff_utils)
            leave_balance = LeaveBalance(
                admin_id=admin.id,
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

            action = "CREATE_NEW_EMPLOYEE"
            _log_initial_circle_assignment(admin, hr_email)

        # ======================================================
        # AUDIT LOG
        # ======================================================
        audit = AuditLog(
            action=action,
            performed_by=hr_email,
            target_email=admin.email
        )
        _upsert_employee_designation_for_admin(admin, designation)

        db.session.add(audit)

        apply_employment_fields(
            admin,
            employment_fields,
            changed_by=hr_email,
            notes="Employee signup",
            send_email=False,
        )
        _sync_probation_after_doj_change(admin)
        from .notice_settings import legacy_days
        # Pending requests created before this field existed keep the original policy.
        admin.notice_period_days = data.get("notice_period_days") or legacy_days(circle, hr_tenant_id)

        candidate_id_raw = data.get("candidate_id")
        if candidate_id_raw not in (None, ""):
            try:
                from .hire_service import complete_hire_from_signup
                offer_ctc = None
                if offer_ctc_raw not in (None, ""):
                    offer_ctc = float(offer_ctc_raw)
                hire_meta = complete_hire_from_signup(
                    admin,
                    candidate_id=int(candidate_id_raw),
                    offer_annual_ctc=offer_ctc,
                )
            except (TypeError, ValueError) as hire_err:
                raise ValueError(f"Invalid candidate_id: {hire_err}") from hire_err

        return admin

    except IntegrityError as exc:
        raise ValueError(
            "Email, User name, Mobile or Employee ID already exists. Use different values."
        ) from exc
    except ValueError:
        raise
    except Exception as exc:
        current_app.logger.exception("Approved signup create failed")
        err_msg = str(exc)
        if "Duplicate" in err_msg or "unique" in err_msg.lower() or "1062" in err_msg:
            raise ValueError(
                "Email, User name, Mobile or Employee ID already exists. Use different values."
            ) from exc
        raise ValueError(err_msg or "Unable to onboard employee") from exc


@hr.route("/send-password-reset", methods=["POST"])
@jwt_required()
@hr_required
def send_password_reset():
    return jsonify({
        "success": False,
        "message": "Password reset is no longer used. Employees sign in with email OTP.",
    }), 410


@hr.route("/reset-password", methods=["POST"])
@jwt_required()
def reset_password():
    return jsonify({
        "success": False,
        "message": "Account passwords are no longer used. Sign in with email OTP.",
    }), 410


def _profile_field_filled(x) -> bool:
    """True when value has real data (not empty / N/A placeholders from sign-up)."""
    if x is None:
        return False
    s = str(x).strip()
    if not s:
        return False
    placeholders = {
        "n/a", "na", "n.a.", "n.a", "none", "null", "undefined",
        "-", "—", "--", "not provided", "not available", "tbd", "nil",
    }
    return s.lower() not in placeholders


def _profile_completeness_score(admin) -> int:
    """Mirror frontend hrProfileCompleteness — 6 equal sections."""
    employee = Employee.query.filter_by(admin_id=admin.id).first()
    education = Education.query.filter_by(admin_id=admin.id).all()
    prev_companies = PreviousCompany.query.filter_by(admin_id=admin.id).all()
    upload_doc = UploadDoc.query.filter_by(admin_id=admin.id).first()
    emp = employee or type("E", (), {})()
    docs = upload_doc or type("D", (), {})()

    v = _profile_field_filled
    completed = 0
    total = 6

    personal = [
        emp.name if hasattr(emp, "name") else admin.first_name,
        getattr(emp, "father_name", None),
        getattr(emp, "mother_name", None),
        getattr(emp, "marital_status", None),
        getattr(emp, "dob", None),
        getattr(emp, "gender", None),
        getattr(emp, "blood_group", None),
        getattr(emp, "nationality", None),
        getattr(emp, "email", None) or admin.email,
        getattr(emp, "mobile", None) or admin.mobile,
        getattr(emp, "emergency_mobile", None),
    ]
    if all(v(x) for x in personal):
        completed += 1

    addr = [
        getattr(emp, "present_address_line1", None),
        getattr(emp, "present_pincode", None),
        getattr(emp, "present_district", None),
        getattr(emp, "present_state", None),
        getattr(emp, "permanent_address_line1", None),
        getattr(emp, "permanent_pincode", None),
        getattr(emp, "permanent_district", None),
        getattr(emp, "permanent_state", None),
    ]
    if all(v(x) for x in addr):
        completed += 1

    employment = [
        getattr(emp, "designation", None),
        admin.emp_id,
        admin.circle,
        admin.doj,
        admin.emp_type,
    ]
    if all(v(x) for x in employment):
        completed += 1

    prev_ok = any(
        v(getattr(pc, "com_name", None)) and v(getattr(pc, "designation", None))
        for pc in (prev_companies or [])
    )
    if prev_ok:
        completed += 1

    edu_ok = education and any(
        v(e.qualification) and v(e.institution) and v(e.start) and v(e.end) for e in education
    )
    if edu_ok:
        completed += 1

    doc_keys = ["aadhaar_front", "aadhaar_back", "pan_front", "pan_back", "passbook_front", "appointment_letter"]
    if all(v(getattr(docs, k, None)) for k in doc_keys):
        completed += 1

    return int(round((completed / total) * 100))


@hr.route("/dashboard", methods=["GET"])
@jwt_required()
@hr_required
def hr_dashboard_api():
    from .hr_celebrations import celebrations, today_ist

    compact = request.args.get("celebrations") == "summary"
    today = today_ist()
    enabled_filters = _enabled_non_exited_admin_filters()
    if compact:
        events = {"celebrations": celebrations(today, enabled_filters, summary=True)}
    else:
        # Retain the original dashboard contract for other clients.
        same_day = lambda column: (
            (db.extract("month", column) == today.month) & (db.extract("day", column) == today.day)
        )
        anniversaries = db.session.query(Admin, Employee.designation).outerjoin(
            Employee, Employee.admin_id == Admin.id
        ).filter(same_day(Admin.doj), db.extract("year", Admin.doj) < today.year, *enabled_filters)
        birthdays = Employee.query.join(Admin, Employee.admin_id == Admin.id).filter(
            same_day(Employee.dob), *enabled_filters)
        events = {
            "anniversaries": [dict(emp_id=a.emp_id, name=a.first_name, email=a.email,
                                   doj=a.doj.isoformat(), designation=title) for a, title in anniversaries],
            "birthdays": [dict(name=e.name, email=e.email, dob=e.dob.isoformat(),
                               designation=e.designation or None) for e in birthdays],
        }

    # 1️⃣.b Joinings Today (Admin DOJ exactly today, active/non-exited only)
    employees_joining_today = Admin.query.filter(
        Admin.doj == today,
        *enabled_filters,
    ).all()

    # 3️⃣ Total Employees (enabled only — same rules as /search and /employee/search)
    total_employees = Admin.query.filter(*enabled_filters).count()

    # 4️⃣ New Joinees (last 30 days, enabled only)
    thirty_days_ago = today - timedelta(days=30)
    new_joinees_count = Admin.query.filter(
        Admin.doj >= thirty_days_ago,
        *enabled_filters,
    ).count()

    # 5️⃣ Today's Punch-in Count (enabled employees only)
    today_punch_count = (
        Punch.query.join(Admin, Punch.admin_id == Admin.id)
        .filter(
            Punch.punch_date == today,
            Punch.punch_in.isnot(None),
            *enabled_filters,
        )
        .count()
    )

    joinings_today_list = []
    for e in employees_joining_today:
        emp_detail = Employee.query.filter_by(admin_id=e.id).first()
        joinings_today_list.append({
            "emp_id": e.emp_id,
            "name": e.first_name,
            "email": e.email,
            "doj": e.doj.isoformat() if e.doj else None,
            "designation": emp_detail.designation if emp_detail else None
        })

    month_start = today.replace(day=1)
    exits_this_month = EmployeeExitHistory.query.filter(
        EmployeeExitHistory.admin_id.in_(tenant_admin_ids()),
        EmployeeExitHistory.exit_date >= month_start,
        EmployeeExitHistory.exit_date <= today,
    ).count()

    probation_cutoff = today + timedelta(days=30)
    from .models.probation import ProbationReview

    probations_ending_30_days = (
        ProbationReview.query.join(Admin, ProbationReview.admin_id == Admin.id)
        .filter(
            ProbationReview.probation_end_date >= today,
            ProbationReview.probation_end_date <= probation_cutoff,
            *enabled_filters,
        )
        .count()
    )

    enabled_admins = Admin.query.filter(*enabled_filters).all()
    if enabled_admins:
        avg_profile = round(
            sum(_profile_completeness_score(a) for a in enabled_admins) / len(enabled_admins)
        )
    else:
        avg_profile = 0

    from .models.seperation import NocDepartmentRequest, NocApplicationRequest

    pending_noc_count = (
        NocDepartmentRequest.query.filter(
            NocDepartmentRequest.admin_id.in_(tenant_admin_ids()),
            db.func.lower(db.func.coalesce(NocDepartmentRequest.department_key, "")) == "hr",
            db.func.lower(db.func.coalesce(NocDepartmentRequest.status, "")) == "pending",
        ).count()
    )
    pending_noc_application_count = (
        NocApplicationRequest.query.filter(
            NocApplicationRequest.admin_id.in_(tenant_admin_ids()),
            db.func.lower(db.func.coalesce(NocApplicationRequest.status, "")) == "pending",
        ).count()
    )

    pending_employee_letter_count = NocApplicationRequest.query.filter(
        NocApplicationRequest.admin_id.in_(tenant_admin_ids()),
        NocApplicationRequest.request_type != "exit_no_dues",
        db.func.lower(db.func.coalesce(NocApplicationRequest.status, "")) == "pending",
    ).count()

    return jsonify({
        "success": True,
        "date": today.isoformat(),
        "counts": {
            "total_employees": total_employees,
            "enabled_employees": total_employees,
            "new_joinees_last_30_days": new_joinees_count,
            "today_punch_in_count": today_punch_count,
            "exits_this_month": exits_this_month,
            "probations_ending_30_days": probations_ending_30_days,
            "profile_completion_pct": avg_profile,
            "pending_noc_count": pending_noc_count,
            "pending_noc_application_count": pending_noc_application_count,
            "pending_employee_letter_count": pending_employee_letter_count,
        },
        **events,
        "joinings_today": joinings_today_list
    }), 200


@hr.route("/dashboard/celebrations", methods=["GET"])
@jwt_required()
@hr_required
def hr_celebrations_api():
    from .hr_celebrations import celebrations, today_ist

    kind = request.args.get("kind", "all")
    period = request.args.get("period", "today")
    page = request.args.get("page", type=int) if "page" in request.args else 1
    if (kind not in ("all", "birthday", "anniversary") or period not in ("today", "upcoming")
            or not page or not 1 <= page <= 1000000):
        return jsonify(success=False, message="Invalid celebration filter or page"), 400
    result = celebrations(
        today_ist(), _enabled_non_exited_admin_filters(), upcoming=period == "upcoming",
        kind=kind, page=page, search=request.args.get("search", "").strip()[:100],
    )
    from .celebration_mail import add_status
    from .tenant_context import get_current_tenant_id
    add_status(get_current_tenant_id(), result["items"])
    return jsonify(success=True, **result)


@hr.route("/dashboard/celebrations/wishes", methods=["GET", "POST"])
@jwt_required()
@hr_required
def celebration_wishes():
    from sqlalchemy.exc import IntegrityError
    from . import celebration_mail as mail
    from .tenant_context import current_admin, get_current_tenant_id

    tid = get_current_tenant_id()
    actor = current_admin()
    if request.method == "GET":
        if request.args.get("history"):
            page = max(1, request.args.get("page", 1, type=int))
            query = mail.Wish.query.filter_by(tenant_id=tid).order_by(mail.Wish.id.desc())
            return jsonify(success=True, items=[mail.summary(w) for w in query.offset((page-1)*10).limit(10)],
                           total=query.count(), page=page, per_page=10)
        event = {}
        if request.args.get("id", type=int):
            from .hr_celebrations import today_ist
            event = dict(id=request.args.get("id", type=int), date=today_ist().isoformat())
            mail.add_status(tid, [event])
        return jsonify(success=True, **mail.branding(tid), limit=mail.file_limit(), wish=event.get("wish"),
                       can_send=mail.can_send(actor), styles=mail.STYLES)
    if not mail.can_send(actor):
        return jsonify(success=False, message="HR management access is required."), 403
    if request.content_length and request.content_length > mail.file_limit() + 65536:
        return jsonify(success=False, message="Attachments exceed the size limit."), 413
    try:
        rows = mail.prepare(tid, actor, request.form, request.files.getlist("files"))
        db.session.add_all(rows)
        db.session.flush()
        ids = [w.id for w in rows]
        immediate = len(rows) == 1 and rows[0].status == "queued"
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify(success=False, message="Wishes already exist for a selected celebration. Check history."), 409
    if immediate:
        mail.deliver(tid, ids[0])
    items = [mail.summary(w) for w in mail.Wish.query.filter(
        mail.Wish.tenant_id == tid, mail.Wish.id.in_(ids)).populate_existing()]
    return jsonify(success=True, items=items), 201


@hr.route("/dashboard/celebrations/wishes/<int:wish_id>/cancel", methods=["POST"])
@jwt_required()
@hr_required
def cancel_celebration_wish(wish_id):
    from .celebration_mail import can_send, Wish, summary as wish_summary
    from .datetime_utils import utc_now
    from .tenant_context import current_admin, get_current_tenant_id

    if not can_send(current_admin()):
        return jsonify(success=False, message="HR management access is required."), 403

    tid = get_current_tenant_id()
    row = Wish.query.filter_by(tenant_id=tid, id=wish_id, status="scheduled").first()
    if not row:
        return jsonify(success=False, message="This wish is no longer scheduled. Refresh history."), 409
    row.status = "cancelled"
    row.reserved = None
    row.attachments = None
    row.filenames = []
    row.updated_at = utc_now()
    db.session.commit()
    return jsonify(success=True, wish=wish_summary(row))


@hr.route("/dashboard/lifecycle", methods=["GET"])
@jwt_required()
@hr_required
def hr_dashboard_lifecycle_api():
    """List recent hires or exits for the HR dashboard detail cards."""
    kind = (request.args.get("kind") or "").strip().lower()
    try:
        days = int(request.args.get("days", "30"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "days must be one of 30, 60, 90, or 180"}), 400
    if kind not in {"new_hires", "exits"} or days not in {30, 60, 90, 180}:
        return jsonify({"success": False, "message": "kind and days must be valid dashboard lifecycle filters"}), 400

    today = date.today()
    start_date = today - timedelta(days=days)
    if kind == "new_hires":
        from sqlalchemy import or_

        rows = (
            Admin.query
            .filter(
                admin_tenant_clause(),
                Admin.doj >= start_date,
                Admin.doj <= today,
                or_(Admin.is_exited == False, Admin.is_exited.is_(None)),
                or_(Admin.is_active == True, Admin.is_active.is_(None)),
            )
            .order_by(Admin.doj.desc(), Admin.id.desc())
            .all()
        )
        employees = [
            {
                "id": admin.id,
                "emp_id": admin.emp_id,
                "name": admin.first_name or admin.user_name,
                "user_name": admin.user_name,
                "email": admin.email,
                "mobile": admin.mobile,
                "emp_type": admin.emp_type,
                "circle": admin.circle,
                "employment_status": admin.employment_status,
                "probation_end_date": admin.probation_end_date.isoformat() if admin.probation_end_date else None,
                "event_date": admin.doj.isoformat() if admin.doj else None,
            }
            for admin in rows
        ]
    else:
        rows = (
            Admin.query
            .filter(
                admin_tenant_clause(),
                Admin.is_exited == True,
                Admin.exit_date >= start_date,
                Admin.exit_date <= today,
            )
            .order_by(Admin.exit_date.desc(), Admin.id.desc())
            .all()
        )
        employees = [
            {
                "id": admin.id,
                "admin_id": admin.id,
                "emp_id": admin.emp_id,
                "name": admin.first_name or admin.user_name,
                "user_name": admin.user_name,
                "email": admin.email,
                "mobile": admin.mobile,
                "emp_type": admin.emp_type,
                "circle": admin.circle,
                "employment_status": admin.employment_status,
                "event_date": admin.exit_date.isoformat() if admin.exit_date else None,
                "exit_type": admin.exit_type,
                "exit_reason": admin.exit_reason,
            }
            for admin in rows
        ]

    return jsonify({
        "success": True,
        "kind": kind,
        "days": days,
        "from_date": start_date.isoformat(),
        "to_date": today.isoformat(),
        "count": len(employees),
        "employees": employees,
    }), 200


@hr.route("/inbox", methods=["GET"])
@jwt_required()
@hr_required
def hr_inbox_api():
    """Unified HR work queue — probation, NOC, exits, leave."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .hr_inbox_service import build_hr_inbox

    payload = build_hr_inbox(hr_admin=admin)
    return jsonify({"success": True, **payload}), 200


@hr.route("/employees/import/template", methods=["GET"])
@jwt_required()
@hr_required
def employee_import_template():
    from .employee_import_service import employee_import_template_csv

    csv_text = employee_import_template_csv()
    from io import BytesIO

    buf = BytesIO(csv_text.encode("utf-8-sig"))
    return send_file(
        buf,
        mimetype="text/csv",
        as_attachment=True,
        download_name="employee-import-template.csv",
    )


@hr.route("/employees/import/preview", methods=["POST"])
@jwt_required()
@hr_required
def employee_import_preview():
    from .employee_import_service import parse_employee_csv, preview_employee_import

    file = request.files.get("file")
    if not file:
        return jsonify({"success": False, "message": "CSV file is required"}), 400
    try:
        rows, _ = parse_employee_csv(file.read())
        result = preview_employee_import(rows, tenant_id=get_current_tenant_id())
        return jsonify({"success": True, **result}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/employees/import/commit", methods=["POST"])
@jwt_required()
@hr_required
def employee_import_commit():
    from .employee_import_service import parse_employee_csv, commit_employee_import, preview_employee_import

    file = request.files.get("file")
    if not file:
        return jsonify({"success": False, "message": "CSV file is required"}), 400
    hr_email = get_jwt().get("email") or ""
    try:
        rows, _ = parse_employee_csv(file.read())
        tenant_id = get_current_tenant_id()
        preview = preview_employee_import(rows, tenant_id=tenant_id)
        if preview.get("error_count"):
            return jsonify({
                "success": False,
                "message": "Fix validation errors before import",
                "preview": preview,
            }), 400
        result = commit_employee_import(rows, hr_email=hr_email, tenant_id=tenant_id)
        return jsonify({"success": True, **result}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400



# --------------------------------------------------
# MARK EMPLOYEE AS EXITED
# --------------------------------------------------
@hr.route("/employees/active", methods=["GET"])
@jwt_required()
@hr_required
def list_active_employees():
    """List active (non-exited) employees for HR Exit flow."""
    emp_type = (request.args.get("emp_type") or "").strip()
    circle = (request.args.get("circle") or "").strip()
    email = (request.args.get("email") or "").strip().lower()

    # Latest resignation (separation) per admin, if any.
    # If separation is revoked/cancelled, don't show a separation date on Exit Employees page.
    latest_resignation_subq = (
        db.session.query(
            Resignation.admin_id.label("admin_id"),
            db.func.max(Resignation.id).label("max_id"),
        )
        .filter(db.func.lower(db.func.coalesce(Resignation.status, "")) != "revoked")
        .group_by(Resignation.admin_id)
        .subquery()
    )

    q = (
        db.session.query(Admin, Resignation)
        .outerjoin(latest_resignation_subq, latest_resignation_subq.c.admin_id == Admin.id)
        .outerjoin(Resignation, Resignation.id == latest_resignation_subq.c.max_id)
        .filter(admin_tenant_clause(), db.func.coalesce(Admin.is_exited, False) == False)
    )

    if emp_type:
        q = q.filter(db.func.lower(db.func.coalesce(Admin.emp_type, "")) == emp_type.lower())
    if circle:
        q = q.filter(db.func.lower(db.func.coalesce(Admin.circle, "")) == circle.lower())
    if email:
        q = q.filter(db.func.lower(db.func.coalesce(Admin.email, "")) == email)

    rows = q.order_by(Admin.first_name.asc(), Admin.id.asc()).all()

    employees = []
    for admin_row, res in rows:
        offboarding = build_offboarding_payload_for_admin(admin_row)
        employees.append(
            {
                "id": admin_row.id,
                "emp_id": admin_row.emp_id,
                "name": admin_row.first_name,
                "email": admin_row.email,
                "circle": admin_row.circle,
                "emp_type": admin_row.emp_type,
                "resignation_date": res.resignation_date.isoformat() if res and res.resignation_date else None,
                "resignation_status": res.status if res else None,
                "offboarding": offboarding,
            }
        )

    return jsonify(
        {
            "success": True,
            "count": len(employees),
            "employees": employees,
        }
    ), 200


@hr.route("/employees/<int:admin_id>/offboarding", methods=["GET"])
@jwt_required()
@hr_required
def employee_offboarding_overview(admin_id):
    """Employee 360 is read-only and includes closed cases and completed exits."""
    from .separation_hr_service import employee_offboarding

    admin = get_admin_in_tenant(admin_id)
    if not admin:
        return jsonify(success=False, message="Employee not found"), 404
    return jsonify(success=True, **employee_offboarding(admin))


@hr.route("/employees/<int:admin_id>/exit-checklist", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_exit_checklist(admin_id):
    """Pre-exit checklist and offboarding status for HR exit modal."""
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    if getattr(admin, "is_exited", False):
        return jsonify({"success": False, "message": "Employee is already exited"}), 409

    exit_type = parse_exit_type(request.args.get("exit_type"))
    payload = build_offboarding_payload_for_admin(admin, exit_type=exit_type)
    from .offboarding_service import get_leave_balance_snapshot
    from .models.exit_interview import ExitInterview

    ei_row = ExitInterview.query.filter_by(admin_id=admin_id).first()
    from .employee_profile_change_service import pending_request_message

    pending_admin_message = pending_request_message(admin)
    return jsonify(
        {
            "success": True,
            "admin_id": admin_id,
            "exit_types": list(EXIT_TYPES),
            "offboarding": payload,
            "leave_balance": get_leave_balance_snapshot(admin_id),
            "exit_interview": ei_row.to_dict() if ei_row else None,
            "pending_admin_message": pending_admin_message,
        }
    ), 200


@hr.route("/offboarding/dashboard", methods=["GET"])
@jwt_required()
@hr_required
def offboarding_dashboard():
    """HR offboarding pipeline, LWD this week, login grace, and attrition analytics."""
    return jsonify({
        "success": True,
        **build_offboarding_dashboard(tenant_id=get_current_tenant_id()),
    }), 200


@hr.route("/offboarding/noc-sla/<int:noc_id>/close", methods=["POST"])
@jwt_required()
@hr_required
def close_offboarding_noc_sla(noc_id):
    """HR closes one overdue department NOC from the offboarding dashboard."""
    actor = current_admin()
    if not actor:
        return jsonify({"success": False, "message": "Sign in to continue."}), 401
    request.get_json(silent=True)
    from .offboarding_service import close_overdue_noc

    payload, code = close_overdue_noc(actor, noc_id)
    return jsonify(payload), code


@hr.route("/separations", methods=["GET"])
@jwt_required()
@hr_required
def list_hr_separations():
    """HR list of employee separation requests (filterable)."""
    from .separation_hr_service import list_separations

    status = (request.args.get("status") or request.args.get("filter") or "all").strip()
    try:
        return jsonify(list_separations(status_filter=status)), 200
    except Exception as exc:
        current_app.logger.exception("list_hr_separations failed")
        return jsonify({"success": False, "message": str(exc) or "Failed to load separations"}), 500


@hr.route("/separations/<int:resignation_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_hr_separation(resignation_id):
    """HR detail for one separation: manager status, NOCs, readiness."""
    from .separation_hr_service import get_separation

    detail, message, code = get_separation(resignation_id)
    if detail is None:
        return jsonify({"success": False, "message": message}), code
    return jsonify({"success": True, "separation": detail}), 200


@hr.route("/separations/<int:resignation_id>/remarks", methods=["POST"])
@jwt_required()
@hr_required
def save_hr_separation_remarks(resignation_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .separation_hr_service import get_separation

    detail, message, code = get_separation(resignation_id)
    if not detail:
        return jsonify({"success": False, "message": message}), code
    payload = request.get_json(silent=True, force=True) or {}
    remarks = str(payload.get("remarks") or "").strip()
    if len(remarks) > 2000:
        return jsonify({"success": False, "message": "Remarks must be 2000 characters or fewer."}), 400
    resignation = Resignation.query.get(resignation_id)
    if not resignation:
        return jsonify({"success": False, "message": "Separation request not found"}), 404
    resignation.hr_remarks = remarks or None
    db.session.commit()
    return jsonify({"success": True, "message": "HR remarks submitted.", "hr_remarks": remarks}), 200


@hr.route("/separations/<int:resignation_id>/noc/<int:noc_req_id>/download", methods=["GET"])
@jwt_required()
@hr_required
def download_hr_separation_noc(resignation_id, noc_req_id):
    """HR can view/download any department NOC file for this separation."""
    from .separation_hr_service import download_separation_noc

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    out = download_separation_noc(resignation_id, noc_req_id, admin)
    if not out.get("success"):
        return jsonify({"success": False, "message": out.get("message", "Error")}), out.get("http", 400)
    from .pdf_watermark import send_download_file

    return send_download_file(
        path=out["path"],
        download_name=out["download_name"],
        as_attachment=True,
    )


@hr.route("/separations/<int:resignation_id>/noc/hr/upload", methods=["POST"])
@jwt_required()
@hr_required
def upload_hr_separation_noc(resignation_id):
    """Upload HR department NOC for this separation."""
    from .separation_hr_service import upload_hr_noc

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    file = request.files.get("file")
    out = upload_hr_noc(resignation_id, admin, file)
    code = out.pop("http", 200)
    return jsonify({k: v for k, v in out.items()}), code


@hr.route("/separations/<int:resignation_id>/submit-exit", methods=["POST"])
@jwt_required()
@hr_required
def submit_hr_separation_exit(resignation_id):
    """
    When manager approved and all NOCs uploaded, HR submits exit to Admin
    with remarks and full separation details.
    """
    from datetime import datetime as dt

    from .separation_hr_service import submit_separation_exit_to_admin

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized"}), 401
    data = request.get_json(silent=True, force=True) or {}
    remarks = data.get("remarks") or data.get("hr_remarks") or ""
    force_override = bool(data.get("force_override"))
    force_override_reason = (data.get("force_override_reason") or "").strip()

    def _parse_d(raw):
        if not raw:
            return None
        try:
            return dt.strptime(str(raw)[:10], "%Y-%m-%d").date()
        except ValueError:
            return None

    payload, message, code = submit_separation_exit_to_admin(
        resignation_id,
        admin,
        remarks=remarks,
        exit_date=_parse_d(data.get("exit_date")),
        last_working_day=_parse_d(data.get("last_working_day")),
        force_override=force_override,
        force_override_reason=force_override_reason,
    )
    if payload is None:
        return jsonify({"success": False, "message": message}), code
    if payload.get("success") is False:
        return jsonify(payload), code
    return jsonify(payload), code


@hr.route("/offboarding/analytics/export", methods=["GET"])
@jwt_required()
@hr_required
def export_offboarding_analytics():
    """Export attrition analytics as CSV or PDF."""
    fmt = (request.args.get("format") or "csv").strip().lower()
    months = request.args.get("months", 12, type=int) or 12
    months = max(1, min(months, 36))

    from .offboarding_export_service import generate_analytics_csv, generate_analytics_pdf

    if fmt == "pdf":
        buf = generate_analytics_pdf(months=months, tenant_id=get_current_tenant_id())
        return send_file(
            buf,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"offboarding-analytics-{months}m.pdf",
        )
    buf = generate_analytics_csv(months=months, tenant_id=get_current_tenant_id())
    return send_file(
        buf,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"offboarding-analytics-{months}m.csv",
    )


@hr.route("/employees/<int:admin_id>/experience-letter/pdf", methods=["GET"])
@jwt_required()
@hr_required
def download_experience_letter_pdf(admin_id):
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    if not getattr(admin, "is_exited", False):
        return jsonify({"success": False, "message": "Employee is not exited yet"}), 409
    try:
        pdf_buffer = generate_experience_letter_pdf(admin_id)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    filename = f"experience-letter-{admin.emp_id or admin_id}.pdf"
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@hr.route("/employees/<int:admin_id>/exit-interview", methods=["GET", "PATCH"])
@jwt_required()
@hr_required
def hr_exit_interview(admin_id):
    from .exit_interview_service import get_or_create_exit_interview, update_hr_exit_interview, serialize_rehire_policy
    from .models.exit_interview import ExitInterview

    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    if request.method == "GET":
        row = ExitInterview.query.filter_by(admin_id=admin_id).first()
        return jsonify(
            {
                "success": True,
                "exit_interview": row.to_dict() if row else None,
                "rehire_policy": serialize_rehire_policy(admin_id),
            }
        ), 200

    data = request.get_json(silent=True, force=True) or {}
    hr_date = None
    if data.get("hr_interview_date"):
        hr_date, err = parse_iso_date(data.get("hr_interview_date"), "hr_interview_date")
        if err:
            return jsonify({"success": False, "message": err}), 400

    try:
        payload = update_hr_exit_interview(
            admin_id,
            hr_interview_completed=bool(data.get("hr_interview_completed")),
            hr_interview_date=hr_date,
            hr_notes=data.get("hr_notes"),
            hr_email=get_jwt().get("email") or "",
        )
        db.session.commit()
    except ValueError as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 400

    return jsonify({"success": True, "exit_interview": payload}), 200


@hr.route("/archive/employee/<int:admin_id>/rehire-policy", methods=["PATCH"])
@jwt_required()
@hr_required
def update_rehire_policy(admin_id):
    from .exit_interview_service import get_latest_archive_row

    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    row = get_latest_archive_row(admin_id)
    if not row:
        return jsonify({"success": False, "message": "No archive record found"}), 404

    data = request.get_json(silent=True, force=True) or {}
    if "rehire_eligible" in data:
        row.rehire_eligible = bool(data.get("rehire_eligible"))
    if "rehire_notes" in data:
        row.rehire_notes = (data.get("rehire_notes") or "").strip() or None
    if data.get("rehire_cooldown_until"):
        cd, err = parse_iso_date(data.get("rehire_cooldown_until"), "rehire_cooldown_until")
        if err:
            return jsonify({"success": False, "message": err}), 400
        row.rehire_cooldown_until = cd
    elif "rehire_cooldown_until" in data and data.get("rehire_cooldown_until") is None:
        row.rehire_cooldown_until = None

    db.session.commit()
    from .exit_interview_service import serialize_rehire_policy

    return jsonify({"success": True, "rehire_policy": serialize_rehire_policy(admin_id)}), 200


@hr.route("/employees/<int:admin_id>/relieving-letter/pdf", methods=["GET"])
@jwt_required()
@hr_required
def download_relieving_letter_pdf(admin_id):
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    if not getattr(admin, "is_exited", False):
        return jsonify({"success": False, "message": "Employee is not exited yet"}), 409
    try:
        pdf_buffer = generate_relieving_letter_pdf(admin_id)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    filename = f"relieving-letter-{admin.emp_id or admin_id}.pdf"
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@hr.route("/employees/<int:admin_id>/confirmation-letter/pdf", methods=["GET"])
@jwt_required()
@hr_required
def download_confirmation_letter_pdf(admin_id):
    admin = get_admin_in_tenant(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    try:
        from .confirmation_letter_service import generate_confirmation_letter_pdf

        pdf_buffer = generate_confirmation_letter_pdf(admin_id)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    filename = f"confirmation-letter-{admin.emp_id or admin_id}.pdf"
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@hr.route("/org-chart", methods=["GET"])
@jwt_required()
@hr_required
def hr_org_chart_api():
    from .org_chart_service import build_org_chart

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    payload = build_org_chart(tenant_id=get_current_tenant_id(), circle=circle, emp_type=emp_type)
    return jsonify({"success": True, **payload}), 200


@hr.route("/org-chart/export", methods=["GET"])
@jwt_required()
@hr_required
def hr_org_chart_export():
    from .org_chart_service import build_org_chart, org_chart_to_csv

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    payload = build_org_chart(tenant_id=get_current_tenant_id(), circle=circle, emp_type=emp_type)
    csv_text = org_chart_to_csv(payload.get("employees") or [])
    from flask import Response
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=org-chart.csv"},
    )


@hr.route("/ats/public/offer", methods=["GET"])
def hr_ats_public_offer_get():
    from .offer_acceptance_service import get_public_offer_context

    token = (request.args.get("t") or request.args.get("token") or "").strip()
    try:
        ctx = get_public_offer_context(token)
        return jsonify({"success": True, **ctx}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/public/offer/accept", methods=["POST"])
def hr_ats_public_offer_accept():
    from .offer_acceptance_service import accept_offer

    data = request.get_json(silent=True) or {}
    token = (data.get("token") or request.args.get("t") or "").strip()
    signer_name = (data.get("signer_name") or data.get("name") or "").strip()
    try:
        ctx = accept_offer(token, signer_name=signer_name)
        return jsonify({"success": True, **ctx}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/hire-progress", methods=["GET"])
@jwt_required()
@hr_required
def hr_ats_hire_progress(candidate_id):
    from .hire_service import hire_progress_for_candidate
    from .ats_service import ATSNotFound

    try:
        payload = hire_progress_for_candidate(candidate_id)
        return jsonify({"success": True, **payload}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/policies", methods=["GET"])
@jwt_required()
@hr_required
def hr_list_policies():
    from .policy_service import list_policies_for_hr

    return jsonify({"success": True, "policies": list_policies_for_hr()}), 200


@hr.route("/policies", methods=["POST"])
@jwt_required()
@hr_required
def hr_create_policy():
    from .policy_service import create_policy, policy_ack_stats

    data = request.get_json(silent=True) or {}
    try:
        row = create_policy(data, created_by=get_jwt().get("email") or "")
        stats = policy_ack_stats(row.id)
        return jsonify({"success": True, "policy": {**row.to_dict(), **stats}}), 201
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/policies/<int:policy_id>", methods=["PATCH"])
@jwt_required()
@hr_required
def hr_update_policy(policy_id):
    from .policy_service import PolicyNotFound, policy_ack_stats, update_policy

    try:
        row = update_policy(policy_id, request.get_json(silent=True) or {})
        stats = policy_ack_stats(row.id)
        return jsonify({"success": True, "policy": {**row.to_dict(), **stats}}), 200
    except PolicyNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/policies/<int:policy_id>/stats", methods=["GET"])
@jwt_required()
@hr_required
def hr_policy_stats(policy_id):
    from .policy_service import policy_ack_stats

    try:
        return jsonify({"success": True, **policy_ack_stats(policy_id)}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 404


# --------------------------------------------------
# Phase 3 — ATS
# --------------------------------------------------
@hr.route("/ats/requisitions", methods=["GET"])
@jwt_required()
@hr_required
def hr_ats_list_requisitions():
    from .ats_service import list_requisitions

    status = (request.args.get("status") or "all").strip()
    return jsonify({"success": True, "requisitions": list_requisitions(status=status)}), 200


@hr.route("/ats/requisitions", methods=["POST"])
@jwt_required()
@hr_required
def hr_ats_create_requisition():
    from .ats_service import create_requisition

    try:
        row = create_requisition(request.get_json(silent=True) or {}, created_by=get_jwt().get("email") or "")
        return jsonify({"success": True, "requisition": row.to_dict()}), 201
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/requisitions/<int:req_id>", methods=["PATCH"])
@jwt_required()
@hr_required
def hr_ats_update_requisition(req_id):
    from .ats_service import ATSNotFound, update_requisition

    try:
        row = update_requisition(req_id, request.get_json(silent=True) or {})
        return jsonify({"success": True, "requisition": row.to_dict()}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates", methods=["GET"])
@jwt_required()
@hr_required
def hr_ats_list_candidates():
    from .ats_service import list_candidates

    requisition_id = request.args.get("requisition_id", type=int)
    stage = (request.args.get("stage") or "all").strip()
    return jsonify({
        "success": True,
        "candidates": list_candidates(requisition_id=requisition_id, stage=stage),
    }), 200


@hr.route("/ats/candidates", methods=["POST"])
@jwt_required()
@hr_required
def hr_ats_create_candidate():
    from .ats_service import ATSNotFound, create_candidate

    try:
        row = create_candidate(request.get_json(silent=True) or {})
        return jsonify({"success": True, "candidate": row.to_dict()}), 201
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/stage", methods=["PATCH"])
@jwt_required()
@hr_required
def hr_ats_update_candidate_stage(candidate_id):
    from .ats_service import ATSNotFound, update_candidate_stage

    data = request.get_json(silent=True) or {}
    try:
        row = update_candidate_stage(candidate_id, data.get("stage") or "", notes=data.get("notes"))
        return jsonify({"success": True, "candidate": row.to_dict()}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/assessment", methods=["POST"])
@jwt_required()
@hr_required
def hr_ats_send_assessment(candidate_id):
    from .ats_service import ATSNotFound, send_candidate_assessment

    data = request.get_json(silent=True) or {}
    try:
        payload = send_candidate_assessment(candidate_id, department=data.get("department"))
        return jsonify({"success": True, **payload}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/offer", methods=["PUT"])
@jwt_required()
@hr_required
def hr_ats_upsert_offer(candidate_id):
    from .ats_service import ATSNotFound, create_or_update_offer

    try:
        offer = create_or_update_offer(candidate_id, request.get_json(silent=True) or {})
        return jsonify({"success": True, "offer": offer.to_dict()}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/signup-payload", methods=["GET"])
@jwt_required()
@hr_required
def hr_ats_signup_payload(candidate_id):
    from .ats_service import ATSNotFound, candidate_signup_payload

    try:
        return jsonify({"success": True, **candidate_signup_payload(candidate_id)}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


# --------------------------------------------------
# Phase 3 — Compensation / increment cycles
# --------------------------------------------------
@hr.route("/compensation/cycles", methods=["GET"])
@jwt_required()
@hr_required
def hr_compensation_list_cycles():
    from .compensation_service import list_cycles

    return jsonify({"success": True, "cycles": list_cycles()}), 200


@hr.route("/compensation/cycles", methods=["POST"])
@jwt_required()
@hr_required
def hr_compensation_create_cycle():
    from .compensation_service import create_cycle

    try:
        row = create_cycle(request.get_json(silent=True) or {}, created_by=get_jwt().get("email") or "")
        return jsonify({"success": True, "cycle": row.to_dict()}), 201
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/compensation/proposals", methods=["GET"])
@jwt_required()
@hr_required
def hr_compensation_list_proposals():
    from .compensation_service import list_proposals

    status = (request.args.get("status") or "pending").strip()
    revision_type = (request.args.get("revision_type") or "all").strip()
    admin_id = request.args.get("admin_id", type=int)
    proposals = list_proposals(
        tenant_id=get_current_tenant_id(),
        status=status,
        revision_type=revision_type,
    )
    if admin_id:
        proposals = [p for p in proposals if p.get("admin_id") == admin_id]
    return jsonify({"success": True, "proposals": proposals}), 200


@hr.route("/compensation/proposals/<int:proposal_id>/approve", methods=["POST"])
@jwt_required()
@hr_required
def hr_compensation_approve_proposal(proposal_id):
    from .compensation_service import hr_approve_proposal

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    data = request.get_json(silent=True, force=True) or {}
    try:
        row = hr_approve_proposal(admin, proposal_id, notes=data.get("notes"))
        return jsonify({"success": True, "proposal": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/compensation/proposals/<int:proposal_id>/reject", methods=["POST"])
@jwt_required()
@hr_required
def hr_compensation_reject_proposal(proposal_id):
    from .compensation_service import hr_reject_proposal

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    data = request.get_json(silent=True, force=True) or {}
    try:
        row = hr_reject_proposal(admin, proposal_id, notes=data.get("notes"))
        return jsonify({"success": True, "proposal": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


# --------------------------------------------------
# Phase 3 — Workforce planning
# --------------------------------------------------
@hr.route("/workforce-plan", methods=["GET"])
@jwt_required()
@hr_required
def hr_workforce_plan():
    from .workforce_planning_service import build_workforce_plan

    fiscal_year = (request.args.get("fiscal_year") or "").strip()
    if not fiscal_year:
        today = date.today()
        fy_start = today.year if today.month >= 4 else today.year - 1
        fiscal_year = f"{fy_start}-{str(fy_start + 1)[-2:]}"
    payload = build_workforce_plan(fiscal_year=fiscal_year)
    return jsonify({"success": True, **payload}), 200


@hr.route("/workforce-plan/budgets", methods=["GET"])
@jwt_required()
@hr_required
def hr_workforce_list_budgets():
    from .workforce_planning_service import list_budgets

    fiscal_year = (request.args.get("fiscal_year") or "").strip()
    if not fiscal_year:
        return jsonify({"success": False, "message": "fiscal_year is required"}), 400
    return jsonify({"success": True, "budgets": list_budgets(fiscal_year=fiscal_year)}), 200


@hr.route("/workforce-plan/budgets", methods=["POST"])
@jwt_required()
@hr_required
def hr_workforce_upsert_budget():
    from .workforce_planning_service import upsert_budget

    try:
        row = upsert_budget(request.get_json(silent=True) or {}, created_by=get_jwt().get("email") or "")
        return jsonify({"success": True, "budget": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


# --------------------------------------------------
# Phase 4 — Compensation bands
# --------------------------------------------------
@hr.route("/compensation/bands", methods=["GET"])
@jwt_required()
@hr_required
def hr_compensation_list_bands():
    from .compensation_band_service import list_bands

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    return jsonify({"success": True, "bands": list_bands(circle=circle, emp_type=emp_type)}), 200


@hr.route("/compensation/bands", methods=["POST"])
@jwt_required()
@hr_required
def hr_compensation_upsert_band():
    from .compensation_band_service import upsert_band

    try:
        row = upsert_band(request.get_json(silent=True) or {}, created_by=get_jwt().get("email") or "")
        return jsonify({"success": True, "band": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/policies/<int:policy_id>/upload", methods=["POST"])
@jwt_required()
@hr_required
def hr_upload_policy_file(policy_id):
    from .policy_service import PolicyNotFound, get_policy_for_hr, save_policy_file

    from .upload_tenancy import tenant_upload_path

    try:
        policy = get_policy_for_hr(policy_id)
    except PolicyNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"success": False, "message": "PDF file is required"}), 400
    if not (file.filename or "").lower().endswith(".pdf"):
        return jsonify({"success": False, "message": "Only PDF files are supported"}), 400

    filename = secure_filename(f"policy_{policy_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
    abs_path, rel_path = tenant_upload_path(
        os.path.join(current_app.root_path, "static", "uploads"),
        f"policies/{filename}",
        policy.tenant_id or get_current_tenant_id(),
    )
    file.save(abs_path)
    try:
        row = save_policy_file(policy_id, rel_path=rel_path)
        return jsonify({"success": True, "policy": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/offer-letter/pdf", methods=["GET"])
@jwt_required()
@hr_required
def hr_ats_offer_letter_pdf(candidate_id):
    from .offer_letter_service import generate_offer_letter_pdf, build_offer_letter_payload
    from .ats_service import ATSNotFound

    try:
        payload = build_offer_letter_payload(candidate_id)
        pdf_buffer = generate_offer_letter_pdf(candidate_id)
        name = (payload.get("candidate") or {}).get("full_name") or f"candidate-{candidate_id}"
        safe = secure_filename(name.replace(" ", "_")) or f"candidate_{candidate_id}"
        return send_file(
            pdf_buffer,
            mimetype="application/pdf",
            as_attachment=True,
            download_name=f"offer-letter-{safe}.pdf",
        )
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/ats/candidates/<int:candidate_id>/offer/send", methods=["POST"])
@jwt_required()
@hr_required
def hr_ats_send_offer_email(candidate_id):
    from .ats_service import ATSNotFound, send_candidate_offer_email

    try:
        payload = send_candidate_offer_email(candidate_id)
        return jsonify({"success": True, **payload}), 200
    except ATSNotFound as exc:
        return jsonify({"success": False, "message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/compensation/merit-matrix", methods=["GET"])
@jwt_required()
@hr_required
def hr_compensation_list_merit_matrix():
    from .merit_matrix_service import list_entries

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    return jsonify({"success": True, "entries": list_entries(circle=circle, emp_type=emp_type)}), 200


@hr.route("/compensation/merit-matrix", methods=["POST"])
@jwt_required()
@hr_required
def hr_compensation_upsert_merit_matrix():
    from .merit_matrix_service import upsert_entry

    try:
        row = upsert_entry(request.get_json(silent=True) or {}, created_by=get_jwt().get("email") or "")
        return jsonify({"success": True, "entry": row.to_dict()}), 200
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400


@hr.route("/mark-exit", methods=["POST"])
@jwt_required()
@hr_required
def mark_employee_exit():
    data = request.get_json(silent=True, force=True) or {}

    email = data.get("employee_email")
    exit_type = parse_exit_type(data.get("exit_type"))
    exit_reason = (data.get("exit_reason") or "").strip()
    exit_date_str = data.get("exit_date")
    last_working_day_str = data.get("last_working_day") or exit_date_str
    resignation_date_str = data.get("resignation_date")
    notice_shortfall_days = data.get("notice_shortfall_days", 0)
    force_override = bool(data.get("force_override"))
    force_override_reason = (data.get("force_override_reason") or "").strip()

    if not email or not exit_date_str:
        return jsonify({
            "success": False,
            "message": "employee_email and exit_date are required"
        }), 400

    if not exit_reason:
        return jsonify({
            "success": False,
            "message": "exit_reason is required"
        }), 400

    exit_date, exit_date_err = parse_iso_date(exit_date_str, "exit_date")
    if exit_date_err:
        return jsonify({"success": False, "message": exit_date_err}), 400

    last_working_day, lwd_err = parse_iso_date(last_working_day_str, "last_working_day")
    if lwd_err:
        return jsonify({"success": False, "message": lwd_err}), 400

    resignation_date = None
    if resignation_date_str:
        resignation_date, res_date_err = parse_iso_date(resignation_date_str, "resignation_date")
        if res_date_err:
            return jsonify({"success": False, "message": res_date_err}), 400

    try:
        notice_shortfall_days = int(notice_shortfall_days or 0)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "notice_shortfall_days must be a number"}), 400

    admin = tenant_admin_query().filter_by(email=email).first()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    if resignation_date is None:
        from .offboarding_service import get_latest_resignation
        res = get_latest_resignation(admin.id)
        if res and res.resignation_date:
            resignation_date = res.resignation_date

    from .approval_settings import approval_required, maybe_notify_bypass
    from .employee_profile_change_service import (
        _apply_exit,
        pending_request_message,
        stage_action_request,
    )
    from .offboarding_service import send_exit_employee_notifications, validate_employee_exit

    ok, message, payload = validate_employee_exit(
        admin,
        exit_type=exit_type,
        force_override=force_override,
        force_override_reason=force_override_reason,
    )
    if not ok:
        status = 409 if payload else 400
        body = {"success": False, "message": message}
        if payload:
            body["offboarding"] = payload
        return jsonify(body), status

    blocked = pending_request_message(admin)
    if blocked:
        return jsonify({"success": False, "message": blocked}), 400

    exit_payload = {
        "exit_type": exit_type,
        "exit_reason": exit_reason,
        "exit_date": exit_date.isoformat(),
        "last_working_day": last_working_day.isoformat(),
        "resignation_date": resignation_date.isoformat() if resignation_date else None,
        "notice_shortfall_days": notice_shortfall_days,
        "force_override": force_override,
        "force_override_reason": force_override_reason,
    }
    try:
        if not approval_required("exit"):
            performer = (get_jwt() or {}).get("email") or "HR"
            row = stage_action_request(admin, "exit", {}, exit_payload)
            exit_notice = _apply_exit(admin, row, performer)
            row.status = "approved"
            row.decided_at = utc_now()
            row.decision_note = "Applied immediately (Admin approval switch off)."
            db.session.commit()
            try:
                send_exit_employee_notifications(
                    admin,
                    exit_type=exit_notice.get("exit_type"),
                    last_working_day=exit_notice.get("last_working_day"),
                    exit_reason=exit_notice.get("exit_reason"),
                    hr_email=exit_notice.get("hr_email") or performer,
                    deferred_login=bool(exit_notice.get("deferred_login")),
                )
            except Exception as mail_err:
                current_app.logger.warning("Exit email failed after direct exit: %s", mail_err)
            maybe_notify_bypass(
                "exit",
                f"HR exited {admin.email} without Admin approval.",
            )
            return jsonify({
                "success": True,
                "pending_approval": False,
                "message": "Employee exit applied.",
            }), 200

        stage_action_request(admin, "exit", {}, exit_payload)
        db.session.commit()
        return jsonify({
            "success": True,
            "pending_approval": True,
            "message": "Exit sent for Admin approval. The employee stays active until an Admin approves it.",
        }), 200
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Exit error: {e}")
        return jsonify({
            "success": False,
            "message": "Unable to mark employee exit"
        }), 500
    


@hr.route("/archive/employee/<int:admin_id>/rejoin", methods=["POST"])
@jwt_required()
@hr_required
def rejoin_archived_employee(admin_id):
    """
    Ask Admin to restore an exited employee. Profile data and exit history stay
    unchanged until the request is approved.
    """
    admin = tenant_admin_query().filter_by(id=admin_id).first()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    if not getattr(admin, "is_exited", None):
        return jsonify(
            {
                "success": False,
                "message": "This employee is not in the exit archive (already active or not exited).",
            }
        ), 409

    from .approval_settings import approval_required, maybe_notify_bypass
    from .employee_profile_change_service import (
        _apply_rehire,
        pending_request_message,
        stage_action_request,
    )
    from .exit_interview_service import serialize_rehire_policy

    policy = serialize_rehire_policy(admin_id)
    if not policy.get("can_rejoin_now"):
        return jsonify(
            {
                "success": False,
                "message": policy.get("rehire_block_reason") or "Employee is not eligible for rehire yet",
                "rehire_policy": policy,
            }
        ), 409

    blocked = pending_request_message(admin)
    if blocked:
        return jsonify({"success": False, "message": blocked}), 400

    try:
        performer = (get_jwt() or {}).get("email") or "HR"
        if not approval_required("rehire"):
            _apply_rehire(admin, performer)
            db.session.commit()
            maybe_notify_bypass("rehire", f"HR rehired {admin.email} without Admin approval.")
            return jsonify(
                {
                    "success": True,
                    "pending_approval": False,
                    "message": "Employee restored.",
                    "admin_id": admin.id,
                }
            ), 200
        stage_action_request(admin, "rehire", {}, {"action": "rehire"})
        db.session.commit()
        return jsonify(
            {
                "success": True,
                "pending_approval": True,
                "message": "Rehire sent for Admin approval. The employee stays exited until an Admin approves it.",
                "admin_id": admin.id,
            }
        ), 200
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Rejoin error: {e}")
        return jsonify({"success": False, "message": "Unable to restore employee"}), 500


@hr.route("/employee-archive", methods=["GET"])
@jwt_required()
@hr_required
def employee_archive_list():
    """
    Returns list of exited employees (archive)
    HR only
    """

    try:
        # Latest exit record per employee (by max history id)
        latest_exit_id_subq = (
            db.session.query(
                EmployeeExitHistory.admin_id.label("admin_id"),
                db.func.max(EmployeeExitHistory.id).label("max_id"),
            )
            .group_by(EmployeeExitHistory.admin_id)
            .subquery()
        )

        exited_employees = (
            db.session.query(Admin, EmployeeExitHistory)
            .outerjoin(latest_exit_id_subq, latest_exit_id_subq.c.admin_id == Admin.id)
            .outerjoin(EmployeeExitHistory, EmployeeExitHistory.id == latest_exit_id_subq.c.max_id)
            .filter(admin_tenant_clause(), Admin.is_exited == True)
            .order_by(
                db.case(
                    (db.func.coalesce(EmployeeExitHistory.exit_date, Admin.exit_date).is_(None), 1),
                    else_=0,
                ),
                db.func.coalesce(EmployeeExitHistory.exit_date, Admin.exit_date).desc(),
                Admin.id.desc(),
            )
            .all()
        )

        employees = []
        for (emp, exit_row) in exited_employees:
            effective_exit_date = (exit_row.exit_date if exit_row else emp.exit_date)
            effective_exit_type = (exit_row.exit_type if exit_row else emp.exit_type)
            from .exit_interview_service import serialize_rehire_policy
            from .offboarding_service import get_latest_fnf_status, get_latest_fnf_summary

            fnf = get_latest_fnf_summary(emp.id)
            employees.append({
                "admin_id": emp.id,
                "id": emp.id,
                "name": emp.first_name,
                "email": emp.email,
                "mobile": emp.mobile,
                "emp_id": emp.emp_id,
                "circle": emp.circle,
                "emp_type": emp.emp_type,
                "exit_date": effective_exit_date.isoformat() if effective_exit_date else None,
                "exit_type": effective_exit_type,
                "fnf_status": fnf.get("status") or "none",
                "fnf": fnf,
                "rehire_policy": serialize_rehire_policy(emp.id),
            })

        return jsonify({
            "success": True,
            "count": len(employees),
            "employees": employees
        }), 200

    except Exception as e:
        return jsonify({
            "success": False,
            "message": "Failed to load employee archive",
            "error": str(e)
        }), 500


@hr.route("/employees/<int:admin_id>/exit-history", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_exit_history(admin_id):
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    rows = (
        EmployeeExitHistory.query.filter_by(admin_id=admin_id)
        .order_by(EmployeeExitHistory.exit_date.desc(), EmployeeExitHistory.id.desc())
        .all()
    )
    return jsonify(
        {
            "success": True,
            "admin_id": admin_id,
            "count": len(rows),
            "history": [
                {
                    "id": r.id,
                    "exit_date": r.exit_date.isoformat() if r.exit_date else None,
                    "last_working_day": r.last_working_day.isoformat() if getattr(r, "last_working_day", None) else None,
                    "resignation_date": r.resignation_date_snapshot.isoformat() if getattr(r, "resignation_date_snapshot", None) else None,
                    "notice_shortfall_days": getattr(r, "notice_shortfall_days", None),
                    "exit_type": r.exit_type,
                    "exit_reason": r.exit_reason,
                    "force_override": bool(getattr(r, "force_override", False)),
                    "force_override_reason": getattr(r, "force_override_reason", None),
                    "created_by": r.created_by,
                    "created_at": isoformat_api(getattr(r, "created_at", None)),
                }
                for r in rows
            ],
        }
    ), 200





def _archive_upload_docs_payload(admin):
    """UploadDoc rows use fixed columns (aadhaar_front, pan_front, …), not doc_type/file_path."""
    out = []
    for row in admin.document_details:
        pairs = [
            ("Aadhaar (front)", getattr(row, "aadhaar_front", None)),
            ("Aadhaar (back)", getattr(row, "aadhaar_back", None)),
            ("PAN (front)", getattr(row, "pan_front", None)),
            ("PAN (back)", getattr(row, "pan_back", None)),
            ("Appointment letter", getattr(row, "appointment_letter", None)),
            ("Passbook (front)", getattr(row, "passbook_front", None)),
        ]
        for doc_type, path in pairs:
            if path:
                out.append({"doc_type": doc_type, "file": path, "uploaded_at": None})
    return out


@hr.route("/archive/employee/<int:employee_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_archived_employee_profile(employee_id):

    admin = Admin.query.get(employee_id)

    if not admin or not getattr(admin, "is_exited", None):
        return jsonify({
            "success": False,
            "message": "Archived employee not found"
        }), 404

    # ---------------- BASIC PROFILE ----------------
    basic = {
        "id": admin.id,
        "name": admin.first_name,
        "email": admin.email,
        "mobile": admin.mobile,
        "username": admin.user_name
    }

    # ---------------- EMPLOYMENT ----------------
    employment = {
        "emp_id": admin.emp_id,
        "circle": admin.circle,
        "emp_type": admin.emp_type,
        "doj": admin.doj.isoformat() if admin.doj else None
    }

    # ---------------- EXIT INFO ----------------
    exit_info = {
        "exit_date": admin.exit_date.isoformat() if admin.exit_date else None,
        "exit_type": admin.exit_type,
        "exit_reason": admin.exit_reason
    }

    # ---------------- FAMILY ----------------
    family = [{
        "name": f.name,
        "relation": f.relation,
        "dob": f.dob.isoformat() if f.dob else None
    } for f in admin.family_details]

    # ---------------- DOCUMENTS (UploadDoc schema) ----------------
    documents = _archive_upload_docs_payload(admin)

    # ---------------- EDUCATION (Education model: qualification, institution, …) ----------------
    education = []
    for e in admin.education_details:
        education.append({
            "degree": e.qualification,
            "institute": e.institution,
            "year": str(e.end.year) if getattr(e, "end", None) else None,
        })

    # ---------------- PREVIOUS EMPLOYMENT (archive UI) ----------------
    previous_employment = [{
        "companyName": pc.com_name,
        "designation": pc.designation,
        "doj": pc.doj.isoformat() if pc.doj else None,
        "dateOfLeaving": pc.dol.isoformat() if pc.dol else None,
        "experienceYears": None,
    } for pc in admin.previous_companies]

    # ---------------- LEAVES ----------------
    leaves = [{
        "type": l.leave_type,
        "start": l.start_date.isoformat(),
        "end": l.end_date.isoformat(),
        "status": l.status
    } for l in admin.leave_applications]

    # ---------------- ASSETS ----------------
    assets = [{
        "asset_name": a.name,
        "assigned_date": a.issue_date.isoformat() if a.issue_date else None
    } for a in admin.assets]

    # ---------------- PERFORMANCE ----------------
    performance = []
    for p in admin.performances:
        rev_payload = None
        try:
            rv = getattr(p, "review", None)
            if rv is not None:
                rev_payload = {
                    "manager_id": rv.manager_id,
                    "rating": rv.rating,
                    "comments": rv.comments,
                    "reviewed_at": isoformat_api(rv.reviewed_at),
                }
        except Exception:
            rev_payload = None
        performance.append({
            "id": p.id,
            "month": p.month,
            "achievements": p.achievements,
            "challenges": p.challenges,
            "goals_next_month": p.goals_next_month,
            "suggestion_improvement": p.suggestion_improvement,
            "status": p.status,
            "submitted_at": isoformat_api(p.submitted_at),
            "review": rev_payload,
        })

    # ---------------- QUERIES ----------------
    queries = [{
        "title": q.title,
        "status": q.status,
        "created_at": isoformat_api(q.created_at)
    } for q in admin.queries]

    from .exit_interview_service import serialize_rehire_policy
    from .offboarding_service import get_latest_fnf_status, get_latest_fnf_summary
    from .models.exit_interview import ExitInterview

    fnf = get_latest_fnf_summary(admin.id)

    ei_row = ExitInterview.query.filter_by(admin_id=admin.id).first()
    exit_history_rows = (
        EmployeeExitHistory.query.filter_by(admin_id=admin.id)
        .order_by(EmployeeExitHistory.exit_date.desc(), EmployeeExitHistory.id.desc())
        .limit(20)
        .all()
    )

    return jsonify({
        "success": True,
        "employee": {
            "basic": basic,
            "employment": employment,
            "exit": exit_info,
            "family": family,
            "documents": documents,
            "education": education,
            "previous_employment": previous_employment,
            "leaves": leaves,
            "assets": assets,
            "performance": performance,
            "queries": queries,
            "fnf_status": fnf.get("status") or "none",
            "fnf": fnf,
            "rehire_policy": serialize_rehire_policy(admin.id),
            "exit_interview": ei_row.to_dict() if ei_row else None,
            "exit_history": [
                {
                    "id": r.id,
                    "exit_date": r.exit_date.isoformat() if r.exit_date else None,
                    "last_working_day": r.last_working_day.isoformat() if getattr(r, "last_working_day", None) else None,
                    "exit_type": r.exit_type,
                    "exit_reason": r.exit_reason,
                    "notice_shortfall_days": getattr(r, "notice_shortfall_days", None),
                    "created_by": r.created_by,
                    "created_at": isoformat_api(getattr(r, "created_at", None)),
                }
                for r in exit_history_rows
            ],
        }
    }), 200



@hr.route("/search", methods=["GET"])
@jwt_required()
@hr_required
def search_employees():
    circle = request.args.get("circle")
    emp_type = request.args.get("emp_type")

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle and emp_type are required"
        }), 400

    admins = (
        tenant_admin_query().filter_by(circle=circle, emp_type=emp_type)
        .filter(db.func.coalesce(Admin.is_exited, False) == False)
        .filter(db.func.coalesce(Admin.is_active, True) == True)
        .all()
    )

    if not admins:
        return jsonify({
            "success": False,
            "message": "No matching employees found"
        }), 404

    return jsonify({
        "success": True,
        "circle": circle,
        "emp_type": emp_type,
        "count": len(admins),
        "employees": [
            {
                "id": admin.id,
                "name": admin.first_name,
                "email": admin.email
            }
            for admin in admins
        ]
    }), 200


@hr.route("/download-excel", methods=["GET"])
@jwt_required()
@hr_required
def download_excel_hr_api():
    circle = request.args.get("circle")
    emp_type = request.args.get("emp_type")
    month_str = request.args.get("month")

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle and emp_type are required"
        }), 400

    # Step 1: Resolve month
    if month_str:
        try:
            year, month = map(int, month_str.split("-"))
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid month format. Use YYYY-MM"
            }), 400
    else:
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        year, month = now.year, now.month

    # Step 2: Employees in this circle during the month (incl. mid-month transfers)
    admins = fetch_admins_for_attendance_export(circle, emp_type, year, month)

    if not admins:
        return jsonify({
            "success": False,
            "message": "No employees found"
        }), 404

    # Step 3: Generate Excel
    output = generate_attendance_excel(
        admins=admins,
        emp_type=emp_type,
        circle=circle,
        year=year,
        month=month,
        file_prefix="HR"
    )

    filename = (
        f"HR_Attendance_{circle}_{emp_type}_"
        f"{calendar.month_name[month]}_{year}.xlsx"
    )

    # Step 4: Return file
    return send_excel_file(
        output,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )







def serialize(queryset):
    return [item.to_dict() for item in queryset]


@hr.route("/family/<int:family_id>/photo", methods=["POST"])
@jwt_required()
def upload_family_photo(family_id):
    """Save a family-member photo under tenants/{employee company}/family/."""
    from .plan_features import can_access_hr_operations
    from .tenant_context import tenant_id_for_admin
    from .upload_tenancy import tenant_upload_path

    row = db.session.get(FamilyDetails, family_id)
    owner = get_admin_in_tenant(row.admin_id) if row else None
    caller = current_admin()
    if not row or not owner or not caller:
        return jsonify({"success": False, "message": "Family member not found"}), 404
    if caller.id != owner.id and not can_access_hr_operations(get_jwt()):
        return jsonify({"success": False, "message": "HR access required"}), 403
    photo = request.files.get("photo")
    if not photo or not photo.filename:
        return jsonify({"success": False, "message": "photo is required"}), 400
    ext = os.path.splitext(secure_filename(photo.filename))[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return jsonify({"success": False, "message": "Photo must be a JPG, PNG, WEBP, or GIF"}), 400
    name = f"family/{row.id}_{uuid.uuid4().hex[:12]}{ext}"
    abs_path, key = tenant_upload_path(
        os.path.join(current_app.root_path, "static", "uploads"),
        name,
        tenant_id_for_admin(owner),
    )
    photo.save(abs_path)
    row.photo_filename = key
    db.session.commit()
    return jsonify({"success": True, "photo_filename": key}), 200


@hr.route("/display-details", methods=["GET"])
@jwt_required()
@hr_required
def display_details_api():
    user_id = request.args.get("user_id", type=int)
    detail_type = request.args.get("detail_type")
    month = request.args.get("month", type=int)
    year = request.args.get("year", type=int)

    if not user_id or not detail_type:
        return jsonify({
            "success": False,
            "message": "user_id and detail_type are required"
        }), 400

    admin = get_admin_in_tenant(user_id)
    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    # Default month/year
    now = datetime.now()
    month = month or now.month
    year = year or now.year

    # ------------------------------------------------
    # SIMPLE DETAIL TYPES
    # ------------------------------------------------
    if detail_type == "Family Details":
        details = FamilyDetails.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    if detail_type == "Previous_company":
        details = PreviousCompany.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    if detail_type == "Employee Details":
        details = Employee.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    if detail_type == "Education":
        details = Education.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    if detail_type == "Document":
        details = UploadDoc.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    if detail_type == "Leave Details":
        details = LeaveApplication.query.filter_by(admin_id=user_id).all()
        return jsonify({"success": True, "details": serialize(details)})

    # ------------------------------------------------
    # ATTENDANCE (FIXED & OPTIMIZED)
    # ------------------------------------------------
    if detail_type == "Attendance":
        num_days = calendar.monthrange(year, month)[1]
        month_start = date(year, month, 1)
        month_end = date(year, month, num_days)

        from .attendance_engine import (
            load_attendance_month_context,
            resolve_day_status,
            status_display_label,
        )

        emp_type = (admin.emp_type or "").strip()
        ctx = load_attendance_month_context(user_id, year, month, emp_type=emp_type)

        punches = (
            Punch.query.options(joinedload(Punch.sessions))
            .filter(
                Punch.admin_id == user_id,
                Punch.punch_date.between(month_start, month_end),
            )
            .all()
        )
        punch_map = {p.punch_date: p for p in punches}

        attendance = []
        for d in range(1, num_days + 1):
            current_day = date(year, month, d)
            punch = punch_map.get(current_day)
            resolved = resolve_day_status(ctx, current_day)
            status = resolved.get("status")
            details = resolved.get("details") or {}
            status_label = status_display_label(status, details)

            loc_in, loc_out = _hr_punch_location_in_out(punch) if punch else ("", "")
            legacy_loc = (getattr(punch, "location_status", None) or "").strip() if punch else ""
            if punch and not loc_in and not loc_out and legacy_loc:
                loc_in = loc_out = legacy_loc

            on_leave = status == "LEAVE"
            is_wfh = status in ("WFH_APPROVED", "WFH_PENDING") or bool(details.get("wfh"))

            if on_leave:
                punch_in_s = "On leave"
                punch_out_s = "On leave"
                if not loc_in:
                    loc_in = "–"
                if not loc_out:
                    loc_out = "–"
            else:
                punch_in_s = punch.punch_in.strftime("%H:%M:%S") if punch and punch.punch_in else ""
                punch_out_s = punch.punch_out.strftime("%H:%M:%S") if punch and punch.punch_out else ""

            if loc_in and loc_out:
                combined_loc = f"{loc_in} / {loc_out}"
            elif loc_in or loc_out:
                combined_loc = loc_in or loc_out
            else:
                combined_loc = legacy_loc

            attendance.append({
                "date": current_day.isoformat(),
                "status": status,
                "status_label": status_label,
                "punch_in": punch_in_s,
                "punch_out": punch_out_s,
                "location_status": combined_loc or legacy_loc,
                "location_status_in": loc_in,
                "location_status_out": loc_out,
                "today_work": str(punch.today_work) if punch and punch.today_work else "",
                "is_wfh": is_wfh,
                "on_leave": on_leave,
            })

        summary = calculate_month_summary(user_id, year, month, context=ctx)
        summary["credited_working_days"] = summary["working_days_final"]

        return jsonify({
            "success": True,
            "month": month,
            "year": year,
            "attendance": attendance,
            "summary": summary
        }), 200

    return jsonify({
        "success": False,
        "message": "Invalid detail_type"
    }), 400


# --------------------------------------------------
# HR: Employee profile by admin_id (view/edit for HR)
# --------------------------------------------------
@hr.route("/employee/profile/<int:admin_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_profile_hr(admin_id):
    """Return full profile for an employee by admin_id. HR only."""
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    employee = Employee.query.filter_by(admin_id=admin_id).first()
    education_list = Education.query.filter_by(admin_id=admin_id).all()
    prev_companies = PreviousCompany.query.filter_by(admin_id=admin_id).all()
    upload_doc = UploadDoc.query.filter_by(admin_id=admin_id).first()

    def _date_iso(d):
        return d.isoformat() if d and hasattr(d, "isoformat") else (str(d) if d else None)

    from .notice_settings import notice_period_days_for
    profile = {
        "admin": {
            "notice_period_days": notice_period_days_for(admin),
            "id": admin.id,
            "first_name": admin.first_name,
            "user_name": admin.user_name,
            "email": admin.email,
            "mobile": admin.mobile,
            "emp_id": admin.emp_id,
            "doj": _date_iso(admin.doj),
            "emp_type": admin.emp_type,
            "circle": admin.circle or "",
        },
        "employee": None,
        "education": [],
        "previous_employment": [],
        "documents": None,
    }
    if employee:
        profile["employee"] = {
            "name": employee.name,
            "email": employee.email,
            "father_name": employee.father_name,
            "mother_name": employee.mother_name,
            "marital_status": employee.marital_status,
            "dob": _date_iso(employee.dob),
            "emp_id": employee.emp_id,
            "mobile": employee.mobile,
            "gender": employee.gender,
            "emergency_mobile": employee.emergency_mobile,
            "nationality": employee.nationality,
            "blood_group": employee.blood_group,
            "designation": employee.designation,
            "permanent_address_line1": employee.permanent_address_line1,
            "permanent_pincode": employee.permanent_pincode,
            "permanent_city": employee.permanent_city or "",
            "permanent_district": employee.permanent_district or "",
            "permanent_state": employee.permanent_state or "",
            "present_address_line1": employee.present_address_line1,
            "present_pincode": employee.present_pincode,
            "present_city": employee.present_city or "",
            "present_district": employee.present_district or "",
            "present_state": employee.present_state or "",
        }
    for edu in education_list:
        profile["education"].append({
            "id": edu.id,
            "qualification": edu.qualification,
            "institution": edu.institution,
            "university": (edu.board or ""),
            "board": edu.board,
            "start": _date_iso(edu.start),
            "end": _date_iso(edu.end),
            "marks": edu.marks,
            "doc_file": edu.doc_file,
        })
    for pc in prev_companies:
        doj, dol = pc.doj, pc.dol
        years = ""
        if doj and dol and hasattr(doj, "year") and hasattr(dol, "year"):
            delta = (dol - doj).days if hasattr(dol, "__sub__") else 0
            years = str(round(delta / 365.25, 1)) if delta else ""
        profile["previous_employment"].append({
            "id": pc.id,
            "companyName": pc.com_name,
            "designation": pc.designation,
            "doj": _date_iso(pc.doj),
            "dateOfLeaving": _date_iso(pc.dol),
            "experienceYears": years,
            "reason": pc.reason,
        })
    if upload_doc:
        from .auth import _upload_doc_profile_dict
        profile["documents"] = _upload_doc_profile_dict(upload_doc)
    return jsonify({"success": True, "profile": profile}), 200


# --------------------------------------------------
# HR: Download attendance excel for one employee
# --------------------------------------------------
@hr.route("/employee/attendance-download/<int:admin_id>", methods=["GET"])
@jwt_required()
@hr_required
def download_employee_attendance(admin_id):
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    month_str = request.args.get("month")
    if month_str:
        try:
            year, month = map(int, month_str.split("-"))
        except ValueError:
            return jsonify({"success": False, "message": "Invalid month. Use YYYY-MM"}), 400
    else:
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        year, month = now.year, now.month
    output = generate_attendance_excel(
        admins=[admin],
        emp_type=admin.emp_type or "Employee",
        circle=admin.circle or "NHQ",
        year=year,
        month=month,
        file_prefix="Employee",
    )
    filename = f"Attendance_{admin.emp_id}_{admin.first_name}_{calendar.month_name[month]}_{year}.xlsx"
    return send_excel_file(
        output,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# --------------------------------------------------
# HR: Create or update punch for an employee (forgot to punch)
# --------------------------------------------------
@hr.route("/employee/punch/<int:admin_id>", methods=["POST"])
@jwt_required()
@hr_required
def hr_update_employee_punch(admin_id):
    """Create or update punch in/out for an employee. HR use only."""
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    data = request.get_json() or {}
    date_str = data.get("date")
    punch_in_str = data.get("punch_in")
    punch_out_str = data.get("punch_out")
    if not date_str:
        return jsonify({"success": False, "message": "date is required (YYYY-MM-DD)"}), 400
    try:
        punch_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"success": False, "message": "Invalid date format"}), 400
    if not punch_in_str and not punch_out_str:
        return jsonify({"success": False, "message": "Provide at least punch_in or punch_out"}), 400

    def parse_time(s):
        if not s:
            return None
        s = s.strip()
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(s, fmt).time()
            except ValueError:
                continue
        return None

    punch_in_time = parse_time(punch_in_str)
    punch_out_time = parse_time(punch_out_str)

    punch = Punch.query.filter_by(admin_id=admin_id, punch_date=punch_date).first()
    if not punch:
        punch = Punch(admin_id=admin_id, punch_date=punch_date)
        db.session.add(punch)

    if punch_in_time is not None:
        punch.punch_in = datetime.combine(punch_date, punch_in_time)
    if punch_out_time is not None:
        punch.punch_out = datetime.combine(punch_date, punch_out_time)

    try:
        sync_punch_after_hr_manual_edit(punch)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Punch update error: {e}")
        return jsonify({"success": False, "message": "Failed to save punch"}), 500
    return jsonify({
        "success": True,
        "message": "Punch updated successfully",
        "punch": {
            "date": punch_date.isoformat(),
            "punch_in": punch.punch_in.isoformat() if punch.punch_in else None,
            "punch_out": punch.punch_out.isoformat() if punch.punch_out else None,
            "today_work": punch.today_work,
        },
    }), 200


@hr.route("/employee/punch/<int:admin_id>", methods=["GET"])
@jwt_required()
@hr_required
def hr_get_employee_punch(admin_id):
    """Fetch punch + punch_sessions for a specific date (HR use only)."""
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    date_str = (request.args.get("date") or "").strip()
    if not date_str:
        return jsonify({"success": False, "message": "date is required (YYYY-MM-DD)"}), 400
    try:
        punch_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"success": False, "message": "Invalid date format"}), 400

    punch = Punch.query.filter_by(admin_id=admin_id, punch_date=punch_date).first()
    sessions = serialize_punch_sessions(punch) if punch else []
    return jsonify(
        {
            "success": True,
            "punch": {
                "date": punch_date.isoformat(),
                "punch_in": punch.punch_in.isoformat() if punch and punch.punch_in else None,
                "punch_out": punch.punch_out.isoformat() if punch and punch.punch_out else None,
                "today_work": punch.today_work if punch else None,
                "sessions": sessions,
            },
        }
    ), 200


@hr.route("/employee/punch/<int:admin_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def hr_delete_employee_punch_for_date(admin_id):
    """Remove all attendance (punch + sessions) for the employee on the given date."""
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    date_str = (request.args.get("date") or "").strip()
    if not date_str:
        return jsonify({"success": False, "message": "date is required (YYYY-MM-DD)"}), 400
    try:
        punch_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"success": False, "message": "Invalid date format"}), 400

    try:
        deleted = _delete_punch_for_admin_on_date(admin_id, punch_date)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"HR punch delete error: {e}")
        return jsonify({"success": False, "message": "Failed to delete attendance for this date"}), 500

    return jsonify(
        {
            "success": True,
            "message": (
                "Attendance removed for this date."
                if deleted
                else "No attendance was recorded for this date."
            ),
            "deleted": deleted,
            "date": punch_date.isoformat(),
        }
    ), 200


@hr.route("/employee/punch/<int:admin_id>/sessions", methods=["POST"])
@jwt_required()
@hr_required
def hr_replace_employee_punch_sessions(admin_id):
    """
    Replace punch_sessions for a given date, then recompute Punch roll-ups.
    Payload:
      { date: "YYYY-MM-DD", sessions: [{ clock_in: "HH:MM", clock_out: "HH:MM"|null,
                                        repeat_reason?: str, extended_hours_reason?: str }] }
    If sessions is [], all attendance for that date is removed (no Punch row).
    """
    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    data = request.get_json() or {}
    date_str = (data.get("date") or "").strip()
    if not date_str:
        return jsonify({"success": False, "message": "date is required (YYYY-MM-DD)"}), 400
    try:
        punch_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"success": False, "message": "Invalid date format"}), 400

    sessions_in = data.get("sessions")
    if not isinstance(sessions_in, list):
        return jsonify({"success": False, "message": "sessions must be a list"}), 400

    if len(sessions_in) == 0:
        try:
            _delete_punch_for_admin_on_date(admin_id, punch_date)
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Punch sessions clear error: {e}")
            return jsonify({"success": False, "message": "Failed to clear attendance for this date"}), 500
        return jsonify(
            {
                "success": True,
                "message": "Attendance cleared for this date (no punch data).",
                "punch": {
                    "date": punch_date.isoformat(),
                    "punch_in": None,
                    "punch_out": None,
                    "today_work": None,
                    "sessions": [],
                },
            }
        ), 200

    def _parse_time(s):
        if s is None:
            return None
        s = str(s).strip()
        if not s:
            return None
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(s, fmt).time()
            except ValueError:
                continue
        return None

    punch = Punch.query.filter_by(admin_id=admin_id, punch_date=punch_date).first()
    if not punch:
        punch = Punch(admin_id=admin_id, punch_date=punch_date)
        db.session.add(punch)
        db.session.flush()

    try:
        # Replace all existing sessions for this day.
        PunchSession.query.filter_by(punch_id=punch.id).delete(synchronize_session=False)
        db.session.flush()

        new_rows = []
        for i, s in enumerate(sessions_in):
            cin_t = _parse_time(s.get("clock_in"))
            if cin_t is None:
                return jsonify({"success": False, "message": f"Session {i+1}: clock_in is required (HH:MM)"}), 400
            cout_t = _parse_time(s.get("clock_out"))
            cin = datetime.combine(punch_date, cin_t)
            cout = datetime.combine(punch_date, cout_t) if cout_t is not None else None
            if cout is not None and cout < cin:
                # Night shift within same attendance day: allow crossing midnight
                cout = cout + timedelta(days=1)
            new_rows.append(
                PunchSession(
                    punch_id=punch.id,
                    clock_in=cin,
                    clock_out=cout,
                    repeat_reason=(s.get("repeat_reason") or "").strip() or None,
                    extended_hours_reason=(s.get("extended_hours_reason") or "").strip() or None,
                    is_wfh=bool(getattr(punch, "is_wfh", False)),
                )
            )
        # Ensure deterministic ordering
        new_rows.sort(key=lambda r: r.clock_in)
        for r in new_rows:
            db.session.add(r)

        recompute_punch_aggregate(punch)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Punch sessions update error: {e}")
        return jsonify({"success": False, "message": "Failed to save punch sessions"}), 500

    punch = Punch.query.filter_by(admin_id=admin_id, punch_date=punch_date).first()
    return jsonify(
        {
            "success": True,
            "message": "Punch sessions updated successfully",
            "punch": {
                "date": punch_date.isoformat(),
                "punch_in": punch.punch_in.isoformat() if punch and punch.punch_in else None,
                "punch_out": punch.punch_out.isoformat() if punch and punch.punch_out else None,
                "today_work": punch.today_work if punch else None,
                "sessions": serialize_punch_sessions(punch) if punch else [],
            },
        }
    ), 200


@hr.route("/employee/<emp_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_employee(emp_id):
    emp = Employee.query.filter(
        Employee.emp_id == emp_id, Employee.admin_id.in_(tenant_admin_ids())
    ).first()
    if not emp:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    return jsonify({
        "success": True,
        "employee": emp.to_dict()
    }), 200

@hr.route("/employee/<emp_id>", methods=["PUT"])
@jwt_required()
@hr_required
def update_employee_api(emp_id):
    emp = Employee.query.filter(
        Employee.emp_id == emp_id, Employee.admin_id.in_(tenant_admin_ids())
    ).first()
    if not emp:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    data = request.form

    # Update scalar fields safely
    for field in [
        "name", "email", "father_name", "mother_name", "marital_status",
        "dob", "mobile", "gender", "emergency_mobile",
        "nationality", "blood_group", "designation",
        "permanent_address_line1", "permanent_pincode",
        "permanent_city", "permanent_district", "permanent_state",
        "present_address_line1", "present_pincode",
        "present_city", "present_district", "present_state"
    ]:
        if field in data:
            setattr(emp, field, data.get(field))

    # Handle photo upload
    if "photo" in request.files:
        photo = request.files["photo"]
        if photo and photo.filename:
            filename = secure_filename(photo.filename)
            import uuid as _uuid
            ext = ""
            if "." in filename:
                ext = filename.rsplit(".", 1)[-1].lower()
            admin_for_photo = Admin.query.get(emp.admin_id) if getattr(emp, "admin_id", None) else None
            aid = (admin_for_photo.id if admin_for_photo else emp.admin_id) or 0
            emp_slug = secure_filename(str(
                (admin_for_photo.emp_id if admin_for_photo else None) or emp.emp_id or aid
            ))
            from .upload_tenancy import tenant_upload_path

            photo_path, stored = tenant_upload_path(
                os.path.join(current_app.static_folder, "uploads"),
                secure_filename(f"profile_{aid}_{emp_slug}_{_uuid.uuid4().hex[:12]}.{ext or 'jpg'}"),
                tenant_id_for_admin(admin_for_photo) if admin_for_photo else get_current_tenant_id(),
            )
            photo.save(photo_path)

            emp.photo_filename = stored

    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Employee details updated successfully",
        "employee": emp.to_dict()
    }), 200

@hr.route("/leave-balance/<int:employee_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_leave_balance(employee_id):
    """employee_id = Admin.id (admin_id)."""
    admin = Admin.query.get(employee_id)

    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    leave_balance = LeaveBalance.query.filter_by(
        admin_id=admin.id
    ).first()

    if not leave_balance:
        return jsonify({
            "success": False,
            "message": "Leave balance not found"
        }), 404

    return jsonify({
        "success": True,
        "employee": {
            "id": admin.id,
            "emp_id": admin.emp_id,
            "name": admin.first_name,
            "email": admin.email
        },
        "leave_balance": {
            "privilege_leave_balance": leave_balance.privilege_leave_balance,
            "casual_leave_balance": leave_balance.casual_leave_balance,
            "compensatory_leave_balance": get_effective_comp_balance(admin.id),
        }
    }), 200


@hr.route("/employees/<int:employee_id>/compoff/ledger", methods=["GET"])
@jwt_required()
@hr_required
def hr_employee_compoff_ledger(employee_id):
    """HR view of an employee's Comp Off ledger (same payload as employee self-service)."""
    admin = Admin.query.get(employee_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    from .compoff_utils import build_compoff_ledger

    ledger = build_compoff_ledger(admin.id)
    return jsonify({
        "success": True,
        "employee": {
            "id": admin.id,
            "name": (admin.first_name or admin.user_name or admin.email or "").strip(),
            "email": admin.email,
            "emp_id": admin.emp_id,
        },
        "ledger": ledger,
    }), 200


@hr.route("/leave-balance/<int:employee_id>", methods=["PUT"])
@jwt_required()
@hr_required
def update_leave_balance(employee_id):
    """employee_id = Admin.id (admin_id).

    Optional body fields:
      - privilege_leave_balance, casual_leave_balance, compensatory_leave_balance
      - compensatory_leave_expiry (YYYY-MM-DD): used when increasing Comp Off balance
    """
    leave_balance = LeaveBalance.query.filter_by(admin_id=employee_id).first()

    if not leave_balance:
        return jsonify({
            "success": False,
            "message": "Leave balance not found"
        }), 404

    data = request.get_json() or {}

    if "privilege_leave_balance" in data:
        leave_balance.privilege_leave_balance = float(data["privilege_leave_balance"])
    if "casual_leave_balance" in data:
        leave_balance.casual_leave_balance = float(data["casual_leave_balance"])
    if "compensatory_leave_balance" in data:
        expiry_raw = data.get("compensatory_leave_expiry") or data.get("comp_off_expiry")
        expiry_date = None
        if expiry_raw:
            try:
                from datetime import date as date_cls
                if isinstance(expiry_raw, str):
                    expiry_date = date_cls.fromisoformat(str(expiry_raw).strip()[:10])
                else:
                    expiry_date = expiry_raw
            except ValueError:
                return jsonify({
                    "success": False,
                    "message": "Invalid Comp Off expiry date. Use YYYY-MM-DD.",
                }), 400
        try:
            current_comp = get_effective_comp_balance(employee_id)
            target_comp = float(data["compensatory_leave_balance"])
            # Expiry only applies when adding Comp Off credits
            if target_comp > current_comp + 1e-9 and expiry_date is None:
                return jsonify({
                    "success": False,
                    "message": "Expiry date is required when adding Comp Off balance.",
                }), 400
            set_comp_balance_to_target(
                employee_id,
                target_comp,
                expiry_date=expiry_date if target_comp > current_comp + 1e-9 else None,
            )
        except ValueError as e:
            db.session.rollback()
            return jsonify({
                "success": False,
                "message": str(e),
            }), 400

    from .leave_balance_utils import leave_balance_payload, sync_leave_balance_totals

    sync_leave_balance_totals(leave_balance)

    try:
        db.session.commit()
        comp_balance = get_effective_comp_balance(employee_id)
        lb = leave_balance_payload(leave_balance, comp_balance=comp_balance, sync=False)
        return jsonify({
            "success": True,
            "message": "Leave balance updated successfully",
            "leave_balance": {
                "privilege_leave_balance": lb["pl"],
                "casual_leave_balance": lb["cl"],
                "compensatory_leave_balance": lb["comp"],
                "total_privilege_leave": lb["total_pl"],
                "total_casual_leave": lb["total_cl"],
                "total_compensatory_leave": lb["total_comp"],
                "used_privilege_leave": lb["used_pl"],
                "used_casual_leave": lb["used_cl"],
                "used_comp_leave": lb["used_comp"],
            },
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": str(e) or "Database error"
        }), 500


def _round_leave_value(value):
    return round(float(value or 0.0), 2)


def _normalize_updation_status(raw):
    return (raw or "").strip() or "Pending"


def _serialize_leave_updation_row(row):
    admin = row.admin
    status = _normalize_updation_status(row.status)
    return {
        "id": row.id,
        "row_key": f"leave-{row.id}",
        "admin_id": row.admin_id,
        "employee_name": admin.first_name if admin else None,
        "employee_email": admin.email if admin else None,
        "emp_id": admin.emp_id if admin else None,
        "circle": admin.circle if admin else None,
        "emp_type": admin.emp_type if admin else None,
        "leave_type": row.leave_type,
        "reason": row.reason,
        "start_date": row.start_date.isoformat() if row.start_date else None,
        "end_date": row.end_date.isoformat() if row.end_date else None,
        "status": status,
        "deducted_days": _round_leave_value(row.deducted_days),
        "extra_days": _round_leave_value(row.extra_days),
        "requested_deducted_days": _round_leave_value(getattr(row, "requested_deducted_days", 0.0)),
        "sandwich_pl_days": _round_leave_value(getattr(row, "sandwich_pl_days", 0.0)),
        "applied_on_behalf": bool(getattr(row, "applied_on_behalf", False)),
        "applied_by_admin_id": getattr(row, "applied_by_admin_id", None),
        "created_at": isoformat_api(row.created_at),
        "request_type": "leave",
    }


def _serialize_wfh_updation_row(row):
    admin = row.admin
    status = _normalize_updation_status(row.status)
    return {
        "id": row.id,
        "row_key": f"wfh-{row.id}",
        "admin_id": row.admin_id,
        "employee_name": admin.first_name if admin else None,
        "employee_email": admin.email if admin else None,
        "emp_id": admin.emp_id if admin else None,
        "circle": admin.circle if admin else None,
        "emp_type": admin.emp_type if admin else None,
        "leave_type": "Work From Home",
        "reason": row.reason,
        "start_date": row.start_date.isoformat() if row.start_date else None,
        "end_date": row.end_date.isoformat() if row.end_date else None,
        "status": status,
        "deducted_days": None,
        "extra_days": None,
        "requested_deducted_days": None,
        "sandwich_pl_days": None,
        "created_at": isoformat_api(row.created_at),
        "request_type": "wfh",
    }


def _parse_leave_date_or_400(raw_value, field_name):
    try:
        return datetime.strptime(str(raw_value or ""), "%Y-%m-%d").date(), None
    except Exception:
        return None, f"Invalid {field_name}. Use YYYY-MM-DD format."


def _reverse_approved_leave_effect(leave_obj, leave_balance):
    if not leave_balance or (leave_obj.status or "") != "Approved":
        return

    leave_type = leave_obj.leave_type
    deducted = float(leave_obj.deducted_days or 0.0)
    requested_deducted = float(getattr(leave_obj, "requested_deducted_days", 0.0) or 0.0)
    sandwich_pl = float(getattr(leave_obj, "sandwich_pl_days", 0.0) or 0.0)
    extra_days = float(leave_obj.extra_days or 0.0)

    if leave_type == "Privilege Leave" and deducted > 0:
        leave_balance.privilege_leave_balance = float(leave_balance.privilege_leave_balance or 0.0) + deducted
        leave_balance.used_privilege_leave = max(0.0, float(leave_balance.used_privilege_leave or 0.0) - deducted)
    elif leave_type == "Casual Leave" and requested_deducted > 0:
        leave_balance.casual_leave_balance = float(leave_balance.casual_leave_balance or 0.0) + requested_deducted
        leave_balance.used_casual_leave = max(0.0, float(leave_balance.used_casual_leave or 0.0) - requested_deducted)
    elif leave_type == "Compensatory Leave" and requested_deducted > 0:
        restore_comp_leave(leave_obj.admin_id, requested_deducted)
        leave_balance.used_comp_leave = max(0.0, float(leave_balance.used_comp_leave or 0.0) - requested_deducted)
    elif leave_type == "Half Day Leave" and extra_days < 0.5:
        if float(leave_balance.used_casual_leave or 0.0) >= 0.5:
            leave_balance.casual_leave_balance = float(leave_balance.casual_leave_balance or 0.0) + 0.5
            leave_balance.used_casual_leave = max(0.0, float(leave_balance.used_casual_leave or 0.0) - 0.5)
        else:
            leave_balance.privilege_leave_balance = float(leave_balance.privilege_leave_balance or 0.0) + 0.5
            leave_balance.used_privilege_leave = max(0.0, float(leave_balance.used_privilege_leave or 0.0) - 0.5)

    if sandwich_pl > 0 and leave_type not in ("Privilege Leave", "Optional Leave"):
        leave_balance.privilege_leave_balance = float(leave_balance.privilege_leave_balance or 0.0) + sandwich_pl
        leave_balance.used_privilege_leave = max(0.0, float(leave_balance.used_privilege_leave or 0.0) - sandwich_pl)


def _compute_leave_projection(*, admin, leave_balance, leave_type, start_date, end_date):
    if end_date < start_date:
        return None, "End date cannot be before start date."
    if not leave_type:
        return None, "leave_type is required."

    calendar_err = calendar_block_for_leave_type(
        emp_type=getattr(admin, "emp_type", None) or "",
        start_date=start_date,
        end_date=end_date,
        leave_type=leave_type,
        tenant_id=tenant_id_for_admin(admin),
        circle=circle_on_date(admin, start_date),
        admin_id=admin.id,
    )
    if calendar_err:
        return None, calendar_err

    working_days, sandwich_days = _compute_working_and_sandwich_days(
        emp_type=getattr(admin, "emp_type", None) or "",
        start_date=start_date,
        end_date=end_date,
        tenant_id=tenant_id_for_admin(admin),
        circle=circle_on_date(admin, start_date),
        admin_id=admin.id,
    )
    leave_days = float(working_days) + float(sandwich_days)
    deducted_days = 0.0
    extra_days = 0.0
    requested_deducted_days = 0.0
    sandwich_pl_days = 0.0

    if leave_type == "Privilege Leave":
        available = float(leave_balance.privilege_leave_balance or 0.0)
        if leave_days > available:
            extra_days = leave_days - available
            deducted_days = available
        else:
            deducted_days = leave_days
        requested_deducted_days = float(deducted_days)

    elif leave_type == "Casual Leave":
        if working_days > 2:
            return None, "Casual Leave cannot exceed 2 working days."
        available = float(leave_balance.casual_leave_balance or 0.0)
        if working_days > available:
            return None, "Insufficient Casual Leave balance."
        requested_deducted_days = float(working_days)
        deducted_days = requested_deducted_days

    elif leave_type == "Half Day Leave":
        if (end_date - start_date).days + 1 > 1:
            return None, "Half Day Leave can only be one day."
        leave_days = 0.5
        deducted_days = 0.5
        requested_deducted_days = 0.5
        sandwich_days = 0.0
        cl_available = float(leave_balance.casual_leave_balance or 0.0)
        pl_available = float(leave_balance.privilege_leave_balance or 0.0)
        if cl_available < 0.5 and pl_available < 0.5:
            extra_days = 0.5

    elif leave_type == "Compensatory Leave":
        available = float(get_effective_comp_balance(admin.id))
        if available <= 0:
            return None, "No Compensatory Leave balance available."
        month_count = count_compoff_applications_in_month(
            admin.id, start_date.year, start_date.month
        )
        if month_count >= MAX_COMPOFF_APPLICATIONS_PER_MONTH:
            return None, (
                f"Maximum {MAX_COMPOFF_APPLICATIONS_PER_MONTH} Compensatory Leave "
                f"applications allowed per month. Already have {month_count} "
                f"in {start_date.strftime('%B %Y')}."
            )
        if working_days > MAX_COMPOFF_DAYS_PER_APPLICATION:
            return None, "Maximum 2 Compensatory Leave working days allowed."
        if leave_days > available:
            return None, "Insufficient Compensatory Leave balance."
        requested_deducted_days = float(working_days)
        deducted_days = requested_deducted_days

    elif leave_type == "Optional Leave":
        if leave_days > 1:
            return None, "Optional Leave can only be one day."
        deducted_days = float(leave_days)
        requested_deducted_days = float(leave_days)
        sandwich_days = 0.0
    else:
        return None, "Invalid leave type."

    if sandwich_days > 0 and leave_type not in ("Privilege Leave", "Optional Leave"):
        pl_available = float(leave_balance.privilege_leave_balance or 0.0)
        pl_used_for_sandwich = min(pl_available, float(sandwich_days))
        sandwich_pl_days = float(pl_used_for_sandwich)
        sandwich_lwp = float(sandwich_days) - float(pl_used_for_sandwich)
        deducted_days = float(deducted_days) + sandwich_pl_days
        extra_days = float(extra_days) + sandwich_lwp

    return {
        "deducted_days": _round_leave_value(deducted_days),
        "extra_days": _round_leave_value(extra_days),
        "requested_deducted_days": _round_leave_value(requested_deducted_days),
        "sandwich_pl_days": _round_leave_value(sandwich_pl_days),
    }, None


def _apply_approved_leave_effect(leave_obj, leave_balance):
    leave_type = leave_obj.leave_type
    deducted = float(leave_obj.deducted_days or 0.0)
    requested_deducted = float(getattr(leave_obj, "requested_deducted_days", 0.0) or 0.0)
    sandwich_pl = float(getattr(leave_obj, "sandwich_pl_days", 0.0) or 0.0)

    if leave_type == "Privilege Leave" and deducted > 0:
        if float(leave_balance.privilege_leave_balance or 0.0) < deducted:
            return "Insufficient Privilege Leave balance for approval."
        leave_balance.privilege_leave_balance = max(0.0, float(leave_balance.privilege_leave_balance or 0.0) - deducted)
        leave_balance.used_privilege_leave = float(leave_balance.used_privilege_leave or 0.0) + deducted
    elif leave_type == "Casual Leave" and requested_deducted > 0:
        if float(leave_balance.casual_leave_balance or 0.0) < requested_deducted:
            return "Insufficient Casual Leave balance for approval."
        leave_balance.casual_leave_balance = max(0.0, float(leave_balance.casual_leave_balance or 0.0) - requested_deducted)
        leave_balance.used_casual_leave = float(leave_balance.used_casual_leave or 0.0) + requested_deducted
    elif leave_type == "Compensatory Leave" and requested_deducted > 0:
        if not deduct_comp_leave(leave_obj.admin_id, requested_deducted):
            return "Insufficient Compensatory Leave balance (may have expired)."
        leave_balance.used_comp_leave = float(leave_balance.used_comp_leave or 0.0) + requested_deducted
    elif leave_type == "Half Day Leave":
        extra = float(leave_obj.extra_days or 0.0)
        if extra < 0.5:
            if float(leave_balance.casual_leave_balance or 0.0) >= 0.5:
                leave_balance.casual_leave_balance = float(leave_balance.casual_leave_balance or 0.0) - 0.5
                leave_balance.used_casual_leave = float(leave_balance.used_casual_leave or 0.0) + 0.5
            elif float(leave_balance.privilege_leave_balance or 0.0) >= 0.5:
                leave_balance.privilege_leave_balance = float(leave_balance.privilege_leave_balance or 0.0) - 0.5
                leave_balance.used_privilege_leave = float(leave_balance.used_privilege_leave or 0.0) + 0.5

    if sandwich_pl > 0 and leave_type not in ("Privilege Leave", "Optional Leave"):
        if float(leave_balance.privilege_leave_balance or 0.0) < sandwich_pl:
            return "Insufficient Privilege Leave balance for sandwich adjustment."
        leave_balance.privilege_leave_balance = max(0.0, float(leave_balance.privilege_leave_balance or 0.0) - sandwich_pl)
        leave_balance.used_privilege_leave = float(leave_balance.used_privilege_leave or 0.0) + sandwich_pl
    return None


def _check_leave_application_conflicts(admin_id, start_date, end_date, *, leave_type=None, ignore_wfh_id=None):
    """Return an error message when dates overlap pending/approved leave or WFH."""
    if leave_type != "Optional Leave":
        overlapping_leave = LeaveApplication.query.filter(
            LeaveApplication.admin_id == admin_id,
            LeaveApplication.status.in_(["Pending", "L1 Approved", "Approved"]),
            LeaveApplication.start_date <= end_date,
            LeaveApplication.end_date >= start_date,
        ).first()
        if overlapping_leave:
            return (
                f"Leave already applied from {overlapping_leave.start_date} to "
                f"{overlapping_leave.end_date} (Status: {overlapping_leave.status})"
            )

    wfh_query = WorkFromHomeApplication.query.filter(
        WorkFromHomeApplication.admin_id == admin_id,
        WorkFromHomeApplication.status.in_(["Pending", "L1 Approved", "Approved"]),
        WorkFromHomeApplication.start_date <= end_date,
        WorkFromHomeApplication.end_date >= start_date,
    )
    if ignore_wfh_id is not None:
        wfh_query = wfh_query.filter(WorkFromHomeApplication.id != ignore_wfh_id)
    overlapping_wfh = wfh_query.first()
    if overlapping_wfh:
        return (
            f"WFH already applied from {overlapping_wfh.start_date} to "
            f"{overlapping_wfh.end_date} (Status: {overlapping_wfh.status})"
        )
    return None


def _validate_optional_leave_on_behalf(admin_id, start_date, end_date):
    if _has_optional_leave_for_year(admin_id, start_date.year):
        return (
            f"Optional Leave can only be used once per year. "
            f"Employee already has Optional Leave in {start_date.year}."
        )
    if start_date != end_date:
        return "Optional Leave can only be applied for one day"
    target = Admin.query.get(admin_id)
    if not _optional_holiday_on_date(
        start_date,
        tenant_id=tenant_for_admin_id(admin_id),
        circle=circle_on_date(target, start_date) if target else "",
    ):
        return "Selected date is not an optional holiday in the company calendar"
    return None


_PAYROLL_LEAVE_BLOCK_STATUSES = frozenset({"paid", "locked"})


def _months_spanned_by_leave(start_date, end_date):
    months = []
    cursor = date(start_date.year, start_date.month, 1)
    end_month = date(end_date.year, end_date.month, 1)
    while cursor <= end_month:
        months.append((cursor.year, cursor.month))
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)
    return months


def _hr_backdate_limit_error(start_date, *, today_ist=None):
    today_ist = today_ist or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if start_date >= today_ist:
        return None
    max_days = leave_cfg.max_hr_backdate_days()
    if max_days <= 0:
        return None
    earliest = today_ist - timedelta(days=max_days)
    if start_date < earliest:
        return (
            f"HR can only apply backdated leave up to {max_days} days in the past "
            f"(earliest allowed: {earliest.isoformat()})."
        )
    return None


def _payroll_lock_error_for_leave_range(admin_id, start_date, end_date):
    if not leave_cfg.block_on_payroll_locked():
        return None
    from .payroll_batch_service import leave_blocked_for_month

    for year, month_num in _months_spanned_by_leave(start_date, end_date):
        row = MonthlyPayroll.query.filter_by(
            admin_id=admin_id,
            year=str(year),
            month_num=month_num,
        ).first()
        if row:
            status = normalize_payroll_status(getattr(row, "status", None))
            if status in _PAYROLL_LEAVE_BLOCK_STATUSES:
                month_label = row.month or f"Month {month_num}"
                return (
                    f"Payroll for {month_label} {year} is {status}. "
                    "Cannot apply or change leave for this period."
                )
        blocked_batch = leave_blocked_for_month(admin_id, year, month_num)
        if blocked_batch:
            month_label = blocked_batch.month or f"Month {month_num}"
            return (
                f"Payroll for {month_label} {year} is {blocked_batch.status}. "
                "Cannot apply or change leave for this period."
            )
    return None


def _resolve_hr_on_behalf_status(raw_status, start_date, today_ist):
    if raw_status:
        status = raw_status.strip().title()
        if status not in {"Pending", "Approved", "Rejected"}:
            return None, "status must be Pending, Approved or Rejected"
        return status, None
    return ("Approved" if start_date < today_ist else "Pending"), None


def _validate_hr_on_behalf_dates(admin_id, start_date, end_date, *, today_ist=None):
    today_ist = today_ist or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    backdate_err = _hr_backdate_limit_error(start_date, today_ist=today_ist)
    if backdate_err:
        return backdate_err
    year_err = leave_cfg.leave_beyond_current_year_message(
        start_date, end_date, today=today_ist
    )
    if year_err:
        return year_err
    payroll_err = _payroll_lock_error_for_leave_range(admin_id, start_date, end_date)
    if payroll_err:
        return payroll_err
    return None


@hr.route("/leave-updation/policy", methods=["GET"])
@jwt_required()
@hr_required
def get_leave_updation_policy():
    settings = leave_cfg.load_leave_settings()
    return jsonify({
        "success": True,
        "policy": {
            "max_hr_backdate_days": leave_cfg.max_hr_backdate_days(),
            "block_on_payroll_locked": leave_cfg.block_on_payroll_locked(),
            "max_regularization_backdate_days": leave_cfg.max_regularization_backdate_days(),
            "manager_on_behalf_allowed": leave_cfg.manager_on_behalf_allowed(),
            "auto_approve_backdated": True,
        },
        "settings": settings,
    }), 200


@hr.route("/leave-updation/policy", methods=["PUT"])
@jwt_required()
@hr_required
def update_leave_updation_policy():
    """Save the company's leave policy (backdate limits, payroll lock, manager on behalf)."""
    admin = current_admin()
    try:
        leave_cfg.save_leave_settings(request.get_json(silent=True) or {}, admin_id=admin.id if admin else None)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    return get_leave_updation_policy()


@hr.route("/leave-updation/requests/preview", methods=["POST"])
@jwt_required()
@hr_required
def preview_leave_on_behalf_by_hr():
    payload = request.get_json(silent=True) or {}
    admin_id = payload.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid admin_id"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    leave_type = (payload.get("leave_type") or "").strip()
    if not leave_type:
        return jsonify({"success": False, "message": "leave_type is required"}), 400

    start_date, err = _parse_leave_date_or_400(payload.get("start_date"), "start_date")
    if err:
        return jsonify({"success": False, "message": err}), 400
    end_date, err = _parse_leave_date_or_400(payload.get("end_date"), "end_date")
    if err:
        return jsonify({"success": False, "message": err}), 400
    if end_date < start_date:
        return jsonify({"success": False, "message": "End date cannot be before start date"}), 400

    today_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    policy_err = _validate_hr_on_behalf_dates(admin_id, start_date, end_date, today_ist=today_ist)
    if policy_err:
        return jsonify({"success": False, "message": policy_err}), 400

    admin = Admin.query.get(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    leave_balance = LeaveBalance.query.filter_by(admin_id=admin_id).first()
    if not leave_balance:
        return jsonify({"success": False, "message": "Leave balance not configured for employee"}), 400

    if leave_type == "Optional Leave":
        opt_err = _validate_optional_leave_on_behalf(admin_id, start_date, end_date)
        if opt_err:
            return jsonify({"success": False, "message": opt_err}), 400

    conflict = _check_leave_application_conflicts(
        admin_id, start_date, end_date, leave_type=leave_type
    )
    if conflict:
        return jsonify({"success": False, "message": conflict}), 409

    projection, proj_err = _compute_leave_projection(
        admin=admin,
        leave_balance=leave_balance,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
    )
    if proj_err:
        return jsonify({"success": False, "message": proj_err}), 400

    suggested_status, _ = _resolve_hr_on_behalf_status("", start_date, today_ist)
    return jsonify({
        "success": True,
        "preview": {
            **projection,
            "suggested_status": suggested_status,
            "is_backdated": start_date < today_ist,
        },
        "leave_balance": {
            "privilege_leave_balance": _round_leave_value(leave_balance.privilege_leave_balance),
            "casual_leave_balance": _round_leave_value(leave_balance.casual_leave_balance),
            "compensatory_leave_balance": _round_leave_value(get_effective_comp_balance(admin_id)),
        },
    }), 200


def _mark_admin_pending(rows, admin_id):
    """Flag rows whose HR change waits for Admin; returns the on-behalf leaves waiting for Admin."""
    from .employee_profile_change_service import request_tenant_id
    from .leave_admin_approval import pending_overview

    waiting = pending_overview(request_tenant_id())
    for row in rows:
        ids = waiting["wfh_ids"] if row.get("request_type") == "wfh" else waiting["leave_ids"]
        request_id = ids.get(int(row.get("id") or 0))
        row["admin_pending"] = bool(request_id)
        row["admin_request_id"] = request_id
    pending_on_behalf = waiting["on_behalf"]
    if admin_id:
        pending_on_behalf = [r for r in pending_on_behalf if int(r.get("admin_id") or 0) == admin_id]
    return pending_on_behalf


def _updation_status_expr(column):
    """Status as the screen shows it (blank / L1 Approved count as Pending)."""
    from sqlalchemy import case

    trimmed = func.trim(func.coalesce(column, ""))
    normalized = func.lower(func.coalesce(func.nullif(trimmed, ""), "pending"))
    return case((normalized == "l1 approved", "pending"), else_=normalized)


_UPDATION_SOURCES = (
    ("leave", LeaveApplication, _serialize_leave_updation_row),
    ("wfh", WorkFromHomeApplication, _serialize_wfh_updation_row),
)


def _updation_union(circle, emp_type, request_type, admin_id):
    """(kind, rid, created_at, st) for every matching leave and WFH request, or None."""
    from sqlalchemy import literal, union_all

    parts = []
    for kind, model, _ in _UPDATION_SOURCES:
        if request_type not in ("all", kind):
            continue
        q = (
            db.session.query(
                literal(kind).label("kind"),
                model.id.label("rid"),
                model.created_at.label("created_at"),
                _updation_status_expr(model.status).label("st"),
            )
            .join(Admin, model.admin_id == Admin.id)
            .filter(admin_tenant_clause())
        )
        if circle:
            q = q.filter(Admin.circle == circle)
        if emp_type:
            q = q.filter(Admin.emp_type == emp_type)
        if admin_id:
            q = q.filter(model.admin_id == admin_id)
        parts.append(q.statement)
    if not parts:
        return None
    return (parts[0] if len(parts) == 1 else union_all(*parts)).subquery()


def _load_updation_rows(keys):
    """Serialized rows for [(kind, id), ...] in the same order."""
    by_key = {}
    for kind, model, serialize in _UPDATION_SOURCES:
        ids = [rid for k, rid in keys if k == kind]
        if ids:
            for row in model.query.options(joinedload(model.admin)).filter(model.id.in_(ids)):
                by_key[(kind, row.id)] = serialize(row)
    return [by_key[k] for k in keys if k in by_key]


def _leave_updation_page(params, status, circle, emp_type, request_type, admin_id):
    """
    One page of the merged leave + WFH list (newest first, no 500-row cap), with counts per status
    over the other filters. ``status`` matches the status as shown (blank is Pending).
    ``ref=leave-12`` / ``ref=wfh-3`` also returns that row as ``ref_row`` when it matches the filters.
    """
    sub = _updation_union(circle, emp_type, request_type, admin_id)
    by_status = {}
    if sub is not None:
        for st, n in db.session.query(sub.c.st, func.count()).group_by(sub.c.st):
            by_status[st] = by_status.get(st, 0) + int(n)
    counts = {
        "all": sum(by_status.values()),
        "pending": by_status.get("pending", 0),
        "approved": by_status.get("approved", 0),
        "rejected": by_status.get("rejected", 0),
    }
    total = counts["all"] if status == "all" else by_status.get(status, 0)
    pagination = pagination_for(params, total)

    keys = []
    offset = (params.page - 1) * params.per_page
    if sub is not None and offset < total:
        q = db.session.query(sub.c.kind, sub.c.rid)
        if status != "all":
            q = q.filter(sub.c.st == status)
        q = q.order_by(sub.c.created_at.desc(), sub.c.rid.desc(), sub.c.kind.asc())
        keys = [(kind, int(rid)) for kind, rid in q.offset(offset).limit(params.per_page)]
    rows_out = _load_updation_rows(keys)

    ref_row = None
    ref = (request.args.get("ref") or "").strip().lower()
    if sub is not None and ref:
        kind, _, raw_id = ref.partition("-")
        if raw_id.isdigit():
            q = db.session.query(sub.c.rid).filter(sub.c.kind == kind, sub.c.rid == int(raw_id))
            if status != "all":
                q = q.filter(sub.c.st == status)
            if q.first() is not None:
                found = _load_updation_rows([(kind, int(raw_id))])
                ref_row = found[0] if found else None

    pending_on_behalf = _mark_admin_pending(rows_out + ([ref_row] if ref_row else []), admin_id)
    body = {
        "success": True,
        "requests": rows_out,
        "pending_on_behalf": pending_on_behalf,
        "counts": counts,
        "pagination": pagination,
    }
    if ref:
        body["ref_row"] = ref_row
    return jsonify(body), 200


@hr.route("/leave-updation/requests", methods=["GET"])
@jwt_required()
@hr_required
def list_leave_updation_requests():
    status = (request.args.get("status") or "all").strip().lower()
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()
    request_type = (request.args.get("request_type") or "all").strip().lower()
    admin_id = request.args.get("admin_id", type=int)

    params = list_params()
    if params.page is not None:
        return _leave_updation_page(params, status, circle, emp_type, request_type, admin_id)

    rows_out = []

    if request_type in ("all", "leave"):
        q = (
            LeaveApplication.query.join(Admin, LeaveApplication.admin_id == Admin.id)
            .options(contains_eager(LeaveApplication.admin))
            .filter(admin_tenant_clause())
        )
        if status == "pending":
            q = q.filter(
                db.or_(
                    db.func.lower(db.func.coalesce(LeaveApplication.status, "")) == "pending",
                    db.func.lower(LeaveApplication.status) == "l1 approved",
                    db.func.trim(db.func.coalesce(LeaveApplication.status, "")) == "",
                )
            )
        elif status != "all":
            q = q.filter(db.func.lower(LeaveApplication.status) == status)
        if circle:
            q = q.filter(Admin.circle == circle)
        if emp_type:
            q = q.filter(Admin.emp_type == emp_type)
        if admin_id:
            q = q.filter(LeaveApplication.admin_id == admin_id)
        leave_rows = q.order_by(LeaveApplication.created_at.desc(), LeaveApplication.id.desc()).limit(500).all()
        rows_out.extend(_serialize_leave_updation_row(r) for r in leave_rows)

    if request_type in ("all", "wfh"):
        q_wfh = (
            WorkFromHomeApplication.query.join(Admin, WorkFromHomeApplication.admin_id == Admin.id)
            .options(contains_eager(WorkFromHomeApplication.admin))
            .filter(admin_tenant_clause())
        )
        if status == "pending":
            q_wfh = q_wfh.filter(
                db.or_(
                    db.func.lower(db.func.coalesce(WorkFromHomeApplication.status, "")) == "pending",
                    db.func.lower(WorkFromHomeApplication.status) == "l1 approved",
                    db.func.trim(db.func.coalesce(WorkFromHomeApplication.status, "")) == "",
                )
            )
        elif status != "all":
            q_wfh = q_wfh.filter(db.func.lower(WorkFromHomeApplication.status) == status)
        if circle:
            q_wfh = q_wfh.filter(Admin.circle == circle)
        if emp_type:
            q_wfh = q_wfh.filter(Admin.emp_type == emp_type)
        if admin_id:
            q_wfh = q_wfh.filter(WorkFromHomeApplication.admin_id == admin_id)
        wfh_rows = (
            q_wfh.order_by(WorkFromHomeApplication.created_at.desc(), WorkFromHomeApplication.id.desc())
            .limit(500)
            .all()
        )
        rows_out.extend(_serialize_wfh_updation_row(r) for r in wfh_rows)

    rows_out.sort(
        key=lambda x: (x.get("created_at") or "", x.get("id") or 0),
        reverse=True,
    )
    rows_out = rows_out[:500]

    pending_on_behalf = _mark_admin_pending(rows_out, admin_id)
    return jsonify({
        "success": True,
        "requests": rows_out,
        "pending_on_behalf": pending_on_behalf,
    }), 200


@hr.route("/leave-updation/approved", methods=["GET"])
@jwt_required()
@hr_required
def list_l1_approved_leave_and_wfh():
    """Leave and WFH approved by L1, with the L2 step shown as pending or approved."""
    from .leave_approval_tracker import tracker_rows

    try:
        data = tracker_rows(
            month=request.args.get("month"),
            emp_type=(request.args.get("emp_type") or "").strip(),
            circle=(request.args.get("circle") or "").strip(),
            request_type=(request.args.get("request_type") or "all").strip().lower(),
            stage=(request.args.get("stage") or "all").strip().lower(),
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    return jsonify({"success": True, **data}), 200


def _leave_admin_actor():
    """The signed-in HR user and their email, for emails and the audit trail."""
    return current_admin(), (get_jwt() or {}).get("email")


def _approved_by_chunk(approved_by):
    label = str(approved_by or "").replace("|", "/").strip()
    return f"approved_by:{label[:60]}|" if label else ""


@hr.route("/leave-updation/requests", methods=["POST"])
@jwt_required()
@hr_required
def create_leave_on_behalf_by_hr():
    """HR applies leave for an employee. Admin's own request applies now; others wait for Admin."""
    from .approval_settings import approval_required, maybe_notify_bypass

    payload = request.get_json(silent=True) or {}
    if approval_required("leave_on_behalf"):
        from .leave_admin_approval import stage_leave_on_behalf

        body, code = stage_leave_on_behalf(payload)
        return jsonify(body), code
    actor, actor_email = _leave_admin_actor()
    body, code = _hr_create_leave_on_behalf(payload, actor=actor, actor_email=actor_email)
    if body.get("success"):
        maybe_notify_bypass("leave_on_behalf", "HR applied leave on behalf without Admin approval.")
    return jsonify(body), code


def _hr_create_leave_on_behalf(
    payload, *, actor=None, actor_email=None, today_ist=None, dry_run=False, approved_by=None
):
    """Check and create leave for an employee. Returns (body, status_code).

    ``dry_run`` runs every check, then rolls back without saving or emailing.
    """
    admin_id = payload.get("admin_id")
    if not admin_id:
        return {"success": False, "message": "admin_id is required"}, 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return {"success": False, "message": "Invalid admin_id"}, 400
    if not admin_id_in_tenant(admin_id):
        return {"success": False, "message": "Employee not found"}, 404

    leave_type = (payload.get("leave_type") or "").strip()
    reason = (payload.get("reason") or "").strip()
    if not leave_type:
        return {"success": False, "message": "leave_type is required"}, 400
    if not reason:
        return {"success": False, "message": "reason is required"}, 400
    if len(reason) < 10:
        return {"success": False, "message": "Reason must be at least 10 characters long"}, 400
    if len(reason) > LEAVE_REASON_MAX_LEN:
        return {
            "success": False,
            "message": f"Reason must be at most {LEAVE_REASON_MAX_LEN} characters",
        }, 400

    start_date, err = _parse_leave_date_or_400(payload.get("start_date"), "start_date")
    if err:
        return {"success": False, "message": err}, 400
    end_date, err = _parse_leave_date_or_400(payload.get("end_date"), "end_date")
    if err:
        return {"success": False, "message": err}, 400
    if end_date < start_date:
        return {"success": False, "message": "End date cannot be before start date"}, 400

    today_ist = today_ist or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    policy_err = _validate_hr_on_behalf_dates(admin_id, start_date, end_date, today_ist=today_ist)
    if policy_err:
        return {"success": False, "message": policy_err}, 400

    status, status_err = _resolve_hr_on_behalf_status(
        (payload.get("status") or "").strip().title() if payload.get("status") else "",
        start_date,
        today_ist,
    )
    if status_err:
        return {"success": False, "message": status_err}, 400

    admin = db.session.get(Admin, admin_id)
    if not admin:
        return {"success": False, "message": "Employee not found"}, 404

    leave_balance = LeaveBalance.query.filter_by(admin_id=admin_id).first()
    if not leave_balance:
        return {"success": False, "message": "Leave balance not configured for employee"}, 400

    hr_email = actor_email
    hr_admin = actor

    if leave_type == "Optional Leave":
        opt_err = _validate_optional_leave_on_behalf(admin_id, start_date, end_date)
        if opt_err:
            return {"success": False, "message": opt_err}, 400

    conflict = _check_leave_application_conflicts(
        admin_id, start_date, end_date, leave_type=leave_type
    )
    if conflict:
        return {"success": False, "message": conflict}, 409

    projection, proj_err = _compute_leave_projection(
        admin=admin,
        leave_balance=leave_balance,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
    )
    if proj_err:
        return {"success": False, "message": proj_err}, 400

    leave_obj = LeaveApplication(
        admin_id=admin_id,
        leave_type=leave_type,
        reason=reason,
        start_date=start_date,
        end_date=end_date,
        status=status,
        deducted_days=projection["deducted_days"],
        extra_days=projection["extra_days"],
        requested_deducted_days=projection["requested_deducted_days"],
        sandwich_pl_days=projection["sandwich_pl_days"],
        applied_by_admin_id=hr_admin.id if hr_admin else None,
        applied_on_behalf=True,
    )

    if status == "Approved":
        apply_err = _apply_approved_leave_effect(leave_obj, leave_balance)
        if apply_err:
            db.session.rollback()
            return {"success": False, "message": apply_err}, 400

    if dry_run:
        db.session.rollback()
        return {
            "success": True,
            "dry_run": True,
            "admin_id": admin_id,
            "values": {
                "admin_id": admin_id,
                "leave_type": leave_type,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "status": status,
                "reason": reason,
            },
            "preview": dict(projection),
        }, 200

    if status in ("Approved", "Rejected"):
        from .leave_two_step import record_request_decision

        record_request_decision(
            leave_obj, approved_by or hr_admin,
            "approve" if status == "Approved" else "reject", "HR application",
        )

    try:
        db.session.add(leave_obj)
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error("HR leave on behalf failed: %s", exc, exc_info=True)
        return {"success": False, "message": str(exc) or "Failed to create leave request"}, 500

    try:
        send_hr_leave_updation_email(
            leave_obj=leave_obj,
            hr_admin=hr_admin,
            old_data={
                "status": "—",
                "leave_type": "—",
                "start_date": "—",
                "end_date": "—",
                "deducted_days": 0,
                "extra_days": 0,
                "reason": "—",
            },
            adjustment_data={
                "paid_adjustment": projection["deducted_days"],
                "lwp_adjustment": projection["extra_days"],
                "reversal_applied": False,
            },
            balance_after={
                "pl": _round_leave_value(leave_balance.privilege_leave_balance),
                "cl": _round_leave_value(leave_balance.casual_leave_balance),
                "comp": _round_leave_value(get_effective_comp_balance(admin_id)),
            },
            created_on_behalf=True,
        )
    except Exception:
        current_app.logger.warning("send_hr_leave_updation_email failed for leave_id=%s", leave_obj.id)

    try:
        compact_reason = reason.replace("|", "/").replace("\n", " ").strip()
        if len(compact_reason) > 120:
            compact_reason = compact_reason[:117] + "..."
        audit_action = (
            f"LEAVE_UPDATION|leave_id={leave_obj.id}|action=create_on_behalf|"
            f"status:->{leave_obj.status}|"
            f"dates:->{leave_obj.start_date.isoformat()},{leave_obj.end_date.isoformat()}|"
            f"paid:0->{_round_leave_value(leave_obj.deducted_days)}|"
            f"lwp:0->{_round_leave_value(leave_obj.extra_days)}|"
            f"{_approved_by_chunk(approved_by)}"
            f"reason:{compact_reason}"
        )
        db.session.add(
            AuditLog(
                action=audit_action,
                performed_by=hr_email or "unknown",
                target_email=admin.email,
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.warning("Failed to insert leave on-behalf audit log for leave_id=%s", leave_obj.id)

    return {
        "success": True,
        "message": "Leave applied on behalf of employee successfully.",
        "request": _serialize_leave_updation_row(leave_obj),
        "leave_balance": {
            "privilege_leave_balance": _round_leave_value(leave_balance.privilege_leave_balance),
            "casual_leave_balance": _round_leave_value(leave_balance.casual_leave_balance),
            "compensatory_leave_balance": _round_leave_value(get_effective_comp_balance(admin_id)),
        },
    }, 201


def _regularization_retired():
    return jsonify({
        "success": False,
        "message": "Leave regularization is no longer used. Raise a query to HR; HR can adjust leave from Leave requests (admin).",
    }), 410


@hr.route("/leave-updation/regularizations", methods=["GET"])
@jwt_required()
@hr_required
def list_attendance_regularizations():
    return _regularization_retired()


@hr.route("/leave-updation/regularizations/<int:reg_id>", methods=["GET", "PATCH"])
@jwt_required()
@hr_required
def review_attendance_regularization(reg_id):
    return _regularization_retired()


@hr.route("/leave-updation/proxy-report", methods=["GET"])
@jwt_required()
@hr_required
def leave_proxy_report():
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()
    from_date_raw = (request.args.get("from_date") or "").strip()
    to_date_raw = (request.args.get("to_date") or "").strip()

    q = (
        LeaveApplication.query.filter(LeaveApplication.applied_on_behalf.is_(True))
        .join(Admin, LeaveApplication.admin_id == Admin.id)
        .filter(admin_tenant_clause())
    )
    if circle:
        q = q.filter(Admin.circle == circle)
    if emp_type:
        q = q.filter(Admin.emp_type == emp_type)
    if from_date_raw:
        parsed, err = _parse_leave_date_or_400(from_date_raw, "from_date")
        if err:
            return jsonify({"success": False, "message": err}), 400
        q = q.filter(LeaveApplication.end_date >= parsed)
    if to_date_raw:
        parsed, err = _parse_leave_date_or_400(to_date_raw, "to_date")
        if err:
            return jsonify({"success": False, "message": err}), 400
        q = q.filter(LeaveApplication.start_date <= parsed)

    rows = (
        q.order_by(LeaveApplication.created_at.desc(), LeaveApplication.id.desc())
        .limit(1000)
        .all()
    )

    items = []
    for row in rows:
        actor = row.applied_by
        emp = row.admin
        items.append({
            **_serialize_leave_updation_row(row),
            "applied_by_name": actor.first_name if actor else None,
            "applied_by_email": actor.email if actor else None,
        })

    return jsonify({
        "success": True,
        "summary": {
            "total": len(items),
            "approved": sum(1 for i in items if (i.get("status") or "").lower() == "approved"),
            "pending": sum(1 for i in items if (i.get("status") or "").lower() == "pending"),
        },
        "rows": items,
    }), 200


@hr.route("/leave-updation/requests/<int:leave_id>", methods=["PATCH"])
@jwt_required()
@hr_required
def update_leave_application_by_hr(leave_id):
    """HR edits a leave. Admin's own edit applies now; others wait for Admin."""
    from .approval_settings import approval_required, maybe_notify_bypass

    payload = request.get_json(silent=True, force=True) or {}
    if approval_required("leave_update"):
        from .leave_admin_approval import stage_leave_update

        body, code = stage_leave_update(leave_id, payload)
        return jsonify(body), code
    actor, actor_email = _leave_admin_actor()
    body, code = _hr_update_leave(leave_id, payload, actor=actor, actor_email=actor_email)
    if body.get("success"):
        maybe_notify_bypass("leave_update", f"HR updated leave #{leave_id} without Admin approval.")
    return jsonify(body), code


def _hr_update_leave(
    leave_id, payload, *, actor=None, actor_email=None, today_ist=None, dry_run=False, approved_by=None
):
    """Check and apply an HR edit to one leave. Returns (body, status_code).

    ``dry_run`` runs every check, then rolls back without saving or emailing.
    """
    leave_obj = db.session.get(LeaveApplication, leave_id)
    if not leave_obj or not admin_id_in_tenant(leave_obj.admin_id):
        return {"success": False, "message": "Leave request not found"}, 404

    from .attendance_changes import lock_attendance_employee

    lock_attendance_employee(leave_obj.admin_id)
    db.session.refresh(leave_obj, with_for_update=True)
    next_leave_type = (payload.get("leave_type") or leave_obj.leave_type or "").strip()
    raw_status = (payload.get("status") if "status" in payload else leave_obj.status) or ""
    next_status = str(raw_status).strip()
    # Preserve mid-flow manager status; .title() alone breaks "L1 Approved".
    allowed_leave_statuses = {"Pending", "Approved", "Rejected", "L1 Approved", "Cancelled"}
    canonical = {s.lower(): s for s in allowed_leave_statuses}
    next_status = canonical.get(next_status.lower(), next_status.title())
    if next_status not in allowed_leave_statuses:
        return {
            "success": False,
            "message": "status must be Pending, L1 Approved, Approved, Rejected or Cancelled",
        }, 400

    next_start_date = leave_obj.start_date
    next_end_date = leave_obj.end_date
    if "start_date" in payload:
        parsed, err = _parse_leave_date_or_400(payload.get("start_date"), "start_date")
        if err:
            return {"success": False, "message": err}, 400
        next_start_date = parsed
    if "end_date" in payload:
        parsed, err = _parse_leave_date_or_400(payload.get("end_date"), "end_date")
        if err:
            return {"success": False, "message": err}, 400
        next_end_date = parsed

    if next_end_date < next_start_date:
        return {"success": False, "message": "End date cannot be before start date"}, 400

    next_reason = None
    if "reason" in payload and str(payload.get("reason") or "").strip():
        next_reason = str(payload.get("reason")).strip()
        if len(next_reason) > LEAVE_REASON_MAX_LEN:
            return {
                "success": False,
                "message": f"Reason must be at most {LEAVE_REASON_MAX_LEN} characters",
            }, 400

    today_ist = today_ist or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    policy_err = _validate_hr_on_behalf_dates(
        leave_obj.admin_id, next_start_date, next_end_date, today_ist=today_ist
    )
    if policy_err:
        return {"success": False, "message": policy_err}, 400

    admin = leave_obj.admin
    if not admin:
        return {"success": False, "message": "Employee not found for this leave request"}, 404
    leave_balance = admin.leave_balance
    if not leave_balance:
        return {"success": False, "message": "Leave balance not configured for employee"}, 400

    old_data = {
        "status": leave_obj.status,
        "leave_type": leave_obj.leave_type,
        "reason": leave_obj.reason or "",
        "start_date": leave_obj.start_date.isoformat() if leave_obj.start_date else None,
        "end_date": leave_obj.end_date.isoformat() if leave_obj.end_date else None,
        "deducted_days": _round_leave_value(leave_obj.deducted_days),
        "extra_days": _round_leave_value(leave_obj.extra_days),
    }
    reversal_applied = (leave_obj.status or "") == "Approved"
    _reverse_approved_leave_effect(leave_obj, leave_balance)

    projection, err = _compute_leave_projection(
        admin=admin,
        leave_balance=leave_balance,
        leave_type=next_leave_type,
        start_date=next_start_date,
        end_date=next_end_date,
    )
    if err:
        db.session.rollback()
        return {"success": False, "message": err}, 400

    leave_obj.leave_type = next_leave_type
    leave_obj.start_date = next_start_date
    leave_obj.end_date = next_end_date
    leave_obj.status = next_status
    if next_reason:
        leave_obj.reason = next_reason
    leave_obj.deducted_days = projection["deducted_days"]
    leave_obj.extra_days = projection["extra_days"]
    leave_obj.requested_deducted_days = projection["requested_deducted_days"]
    leave_obj.sandwich_pl_days = projection["sandwich_pl_days"]

    if next_status == "Approved":
        apply_err = _apply_approved_leave_effect(leave_obj, leave_balance)
        if apply_err:
            db.session.rollback()
            return {"success": False, "message": apply_err}, 400

    if dry_run:
        values = {
            "leave_type": next_leave_type,
            "status": next_status,
            "start_date": next_start_date.isoformat(),
            "end_date": next_end_date.isoformat(),
            "reason": leave_obj.reason or "",
        }
        preview = {
            "deducted_days": _round_leave_value(projection["deducted_days"]),
            "extra_days": _round_leave_value(projection["extra_days"]),
        }
        db.session.rollback()
        return {"success": True, "dry_run": True, "admin_id": admin.id, "values": values, "preview": preview}, 200

    from .leave_two_step import record_hr_request_update

    record_hr_request_update(leave_obj, actor, old_data, approved_by)

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        return {"success": False, "message": str(exc) or "Failed to update leave request"}, 500

    try:
        hr_admin = actor
        send_hr_leave_updation_email(
            leave_obj=leave_obj,
            hr_admin=hr_admin,
            old_data=old_data,
            adjustment_data={
                "paid_adjustment": _round_leave_value(float(leave_obj.deducted_days or 0.0) - float(old_data["deducted_days"] or 0.0)),
                "lwp_adjustment": _round_leave_value(float(leave_obj.extra_days or 0.0) - float(old_data["extra_days"] or 0.0)),
                "reversal_applied": reversal_applied,
            },
            balance_after={
                "pl": _round_leave_value(leave_balance.privilege_leave_balance),
                "cl": _round_leave_value(leave_balance.casual_leave_balance),
                "comp": _round_leave_value(get_effective_comp_balance(admin.id)),
            },
        )
    except Exception:
        current_app.logger.warning("send_hr_leave_updation_email failed for leave_id=%s", leave_obj.id)

    try:
        hr_email = actor_email or "unknown"
        compact_reason = str(leave_obj.reason or "").replace("|", "/").replace("\n", " ").strip()
        if len(compact_reason) > 120:
            compact_reason = compact_reason[:117] + "..."
        audit_action = (
            f"LEAVE_UPDATION|leave_id={leave_obj.id}|"
            f"status:{old_data.get('status')}->{leave_obj.status}|"
            f"dates:{old_data.get('start_date')}->{leave_obj.start_date.isoformat()},{old_data.get('end_date')}->{leave_obj.end_date.isoformat()}|"
            f"paid:{old_data.get('deducted_days')}->{_round_leave_value(leave_obj.deducted_days)}|"
            f"lwp:{old_data.get('extra_days')}->{_round_leave_value(leave_obj.extra_days)}|"
            f"{_approved_by_chunk(approved_by)}"
            f"reason:{compact_reason}"
        )
        db.session.add(
            AuditLog(
                action=audit_action,
                performed_by=hr_email,
                target_email=admin.email,
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.warning("Failed to insert leave updation audit log for leave_id=%s", leave_obj.id)

    return {
        "success": True,
        "message": "Leave request updated successfully.",
        "request": _serialize_leave_updation_row(leave_obj),
        "leave_balance": {
            "privilege_leave_balance": _round_leave_value(leave_balance.privilege_leave_balance),
            "casual_leave_balance": _round_leave_value(leave_balance.casual_leave_balance),
            "compensatory_leave_balance": _round_leave_value(get_effective_comp_balance(admin.id)),
        },
    }, 200


@hr.route("/leave-updation/requests/<int:leave_id>/audit", methods=["GET"])
@jwt_required()
@hr_required
def get_leave_updation_audit(leave_id):
    leave_obj = LeaveApplication.query.get(leave_id)
    if not leave_obj or not admin_id_in_tenant(leave_obj.admin_id):
        return jsonify({"success": False, "message": "Leave request not found"}), 404

    pattern = f"LEAVE_UPDATION|leave_id={leave_id}|%"
    rows = (
        AuditLog.query.filter(AuditLog.action.like(pattern))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .all()
    )
    items = []
    for row in rows:
        items.append(
            {
                "id": row.id,
                "action": row.action,
                "performed_by": row.performed_by,
                "target_email": row.target_email,
                "created_at": isoformat_api(row.created_at),
            }
        )
    return jsonify({"success": True, "audit": items}), 200


@hr.route("/leave-updation/wfh-requests/<int:wfh_id>", methods=["PATCH"])
@jwt_required()
@hr_required
def update_wfh_application_by_hr(wfh_id):
    """HR edits a WFH request. Admin's own edit applies now; others wait for Admin."""
    from .approval_settings import approval_required, maybe_notify_bypass

    payload = request.get_json(silent=True, force=True) or {}
    if approval_required("wfh_update"):
        from .leave_admin_approval import stage_wfh_update

        body, code = stage_wfh_update(wfh_id, payload)
        return jsonify(body), code
    actor, actor_email = _leave_admin_actor()
    body, code = _hr_update_wfh(wfh_id, payload, actor=actor, actor_email=actor_email)
    if body.get("success"):
        maybe_notify_bypass("wfh_update", f"HR updated WFH #{wfh_id} without Admin approval.")
    return jsonify(body), code


def _hr_update_wfh(wfh_id, payload, *, actor=None, actor_email=None, dry_run=False, approved_by=None):
    """Check and apply an HR edit to one WFH request. Returns (body, status_code)."""
    wfh_obj = db.session.get(WorkFromHomeApplication, wfh_id)
    if not wfh_obj or not admin_id_in_tenant(wfh_obj.admin_id):
        return {"success": False, "message": "WFH request not found"}, 404

    from .attendance_changes import lock_attendance_employee

    lock_attendance_employee(wfh_obj.admin_id)
    db.session.refresh(wfh_obj, with_for_update=True)

    raw_status = (payload.get("status") if "status" in payload else wfh_obj.status) or ""
    next_status = str(raw_status).strip()
    allowed_wfh_statuses = {"Pending", "Approved", "Rejected", "L1 Approved", "Cancelled"}
    canonical = {s.lower(): s for s in allowed_wfh_statuses}
    next_status = canonical.get(next_status.lower(), next_status.title())
    if next_status not in allowed_wfh_statuses:
        return {
            "success": False,
            "message": "status must be Pending, L1 Approved, Approved, Rejected or Cancelled",
        }, 400

    next_start_date = wfh_obj.start_date
    next_end_date = wfh_obj.end_date
    if "start_date" in payload:
        parsed, err = _parse_leave_date_or_400(payload.get("start_date"), "start_date")
        if err:
            return {"success": False, "message": err}, 400
        next_start_date = parsed
    if "end_date" in payload:
        parsed, err = _parse_leave_date_or_400(payload.get("end_date"), "end_date")
        if err:
            return {"success": False, "message": err}, 400
        next_end_date = parsed
    if next_end_date < next_start_date:
        return {"success": False, "message": "End date cannot be before start date."}, 400

    next_reason = None
    if "reason" in payload and str(payload.get("reason") or "").strip():
        next_reason = str(payload.get("reason")).strip()
        if len(next_reason) > LEAVE_REASON_MAX_LEN:
            return {
                "success": False,
                "message": f"Reason must be at most {LEAVE_REASON_MAX_LEN} characters",
            }, 400

    if dry_run:
        return {
            "success": True,
            "dry_run": True,
            "admin_id": wfh_obj.admin_id,
            "values": {
                "status": next_status,
                "start_date": next_start_date.isoformat(),
                "end_date": next_end_date.isoformat(),
                "reason": next_reason or wfh_obj.reason or "",
            },
        }, 200

    old_data = {
        "status": wfh_obj.status,
        "start_date": wfh_obj.start_date.isoformat() if wfh_obj.start_date else None,
        "end_date": wfh_obj.end_date.isoformat() if wfh_obj.end_date else None,
        "reason": wfh_obj.reason or "",
    }

    wfh_obj.start_date = next_start_date
    wfh_obj.end_date = next_end_date
    wfh_obj.status = next_status
    if next_reason:
        wfh_obj.reason = next_reason

    from .leave_two_step import record_hr_request_update

    record_hr_request_update(wfh_obj, actor, old_data, approved_by)

    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        return {"success": False, "message": str(exc) or "Failed to update WFH request"}, 500

    try:
        send_hr_wfh_updation_email(
            wfh_obj=wfh_obj,
            hr_admin=actor,
            old_data=old_data,
        )
    except Exception:
        current_app.logger.warning("send_hr_wfh_updation_email failed for wfh_id=%s", wfh_obj.id)

    try:
        hr_email = actor_email or "unknown"
        compact_reason = str(wfh_obj.reason or "").replace("|", "/").replace("\n", " ").strip()
        if len(compact_reason) > 120:
            compact_reason = compact_reason[:117] + "..."
        audit_action = (
            f"WFH_UPDATION|wfh_id={wfh_obj.id}|"
            f"status:{old_data.get('status')}->{wfh_obj.status}|"
            f"dates:{old_data.get('start_date')}->{wfh_obj.start_date.isoformat()},"
            f"{old_data.get('end_date')}->{wfh_obj.end_date.isoformat()}|"
            f"{_approved_by_chunk(approved_by)}"
            f"reason:{compact_reason}"
        )
        db.session.add(
            AuditLog(
                action=audit_action,
                performed_by=hr_email,
                target_email=wfh_obj.admin.email if wfh_obj.admin else None,
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.warning("Failed to insert WFH updation audit log for wfh_id=%s", wfh_obj.id)

    return {
        "success": True,
        "message": "WFH request updated successfully.",
        "request": _serialize_wfh_updation_row(wfh_obj),
    }, 200


@hr.route("/leave-updation/wfh-requests/<int:wfh_id>/audit", methods=["GET"])
@jwt_required()
@hr_required
def get_wfh_updation_audit(wfh_id):
    wfh_obj = WorkFromHomeApplication.query.get(wfh_id)
    if not wfh_obj or not admin_id_in_tenant(wfh_obj.admin_id):
        return jsonify({"success": False, "message": "WFH request not found"}), 404

    pattern = f"WFH_UPDATION|wfh_id={wfh_id}|%"
    rows = (
        AuditLog.query.filter(AuditLog.action.like(pattern))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .all()
    )
    items = []
    for row in rows:
        items.append(
            {
                "id": row.id,
                "action": row.action,
                "performed_by": row.performed_by,
                "target_email": row.target_email,
                "created_at": isoformat_api(row.created_at),
            }
        )
    return jsonify({"success": True, "audit": items}), 200


ASSESSMENT_LINK_TTL_MINUTES = 15
ASSESSMENT_DURATION_MINUTES = 180
ASSESSMENT_ANY_OPTION_CORRECT_QS = tuple(range(26, 34))
ASSESSMENT_MANUAL_QS = tuple(range(34, 63))
ASSESSMENT_FIGURE_BASE = "/api/HumanResource/assessment/public/figures"
ASSESSMENT_QUESTIONS_WITH_FIGURES = (3, 4, 5, 6, 7, 12, 23)
ASSESSMENT_FIGURE_FILES = {
    3: "q03.png",
    4: "q04.png",
    5: "q05.svg",
    6: "q06.svg",
    7: "q07.svg",
    12: "q12.svg",
    23: "q23.svg",
}
ASSESSMENT_FIGURE_FILENAMES = frozenset(ASSESSMENT_FIGURE_FILES.values())

ASSESSMENT_OBJECTIVE_ANSWER_KEY = {
    1: 2, 2: 1, 3: 3, 4: 4, 5: 2, 6: 3, 7: 3, 8: 1, 9: 3, 10: 1,
    11: 2, 12: 4, 13: 2, 14: 3, 15: 1, 16: 1, 17: 3, 18: 4, 19: 2, 20: 3,
    21: 2, 22: 3, 23: 3, 24: 3, 25: 4,
    63: 2, 64: 2, 65: 2, 66: 3, 67: 3, 68: 2, 69: 4, 70: 2, 71: 4, 72: 3,
    73: 2, 74: 1, 75: 4, 76: 3, 77: 1, 78: 2, 79: 3, 80: 4, 81: 4, 82: 3,
    83: 2, 84: 4, 85: 1, 86: 4, 87: 2,
}


def _assessment_figures_directory():
    here = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.abspath(os.path.join(here, "..", ".."))
    candidates = [
        os.path.join(repo_root, "frontend", "public", "assessment-figures"),
        os.path.join(current_app.root_path, "static", "assessment-figures"),
    ]
    for path in candidates:
        if os.path.isdir(path):
            return path
    return candidates[0]


def _assessment_attach_figures(questions):
    for q in questions:
        num = q.get("number")
        if num in ASSESSMENT_FIGURE_FILES:
            q["image_url"] = f"{ASSESSMENT_FIGURE_BASE}/{ASSESSMENT_FIGURE_FILES[int(num)]}"
    return questions


def _assessment_questions_payload():
    section_1 = [
        {"number": 1, "type": "mcq", "question": "Round off 1.26 to the nearest tenth (i.e. to 1 decimal place).", "options": ["1.2", "1.3", "1", "2"]},
        {"number": 2, "type": "mcq", "question": "What is 15 % of 200?", "options": ["30", "15", "1.5", "3.0"]},
        {"number": 3, "type": "mcq", "question": "Identify the figure that completes the pattern.", "options": ["1", "2", "3", "4"]},
        {"number": 4, "type": "mcq", "question": "4) What is the ratio of the total sales of branch D2 for both years to the total sales of branch D4 for both years?\nMark only one oval.", "options": ["2.3", "3.5", "4.5", "7.9"]},
        {"number": 5, "type": "mcq", "question": "Choose the alternative that resembles the mirror image.", "options": ["1", "2", "3", "4"]},
        {"number": 6, "type": "mcq", "question": "Find the number of triangles in the figure.", "options": ["16", "22", "28", "32"]},
        {"number": 7, "type": "mcq", "question": "Which one will replace the question mark?", "options": ["25", "35", "41", "47"]},
        {"number": 8, "type": "mcq", "question": "If sugar content of Batch A with 100 ml of extract is 10 percent, batch B: 200 ml, 12 percent, Batch C: 500 ml, 18 percent ; Batch D : 700 ml, 22 percent, what is the weighted average sugar content of all the batches together?", "options": ["69.5", "79.5", "65.5", "70"]},
        {"number": 9, "type": "mcq", "question": "9) In a math class you scored 82% and 84% in two midterm exams, and 91% on the final exam. If the final exam is weighted twice as much as a midterm exam, what was your weighted average for the exams?", "options": ["84.75%", "85.25%", "87%", "85.67%"]},
        {"number": 10, "type": "mcq", "question": "10) The mean weight of a class of 35 students is 45 kg. If the weight of the teacher be included, the mean weight increases by 500 g. Find the weight of the teacher.", "options": ["63 KG", "74 KG", "84 KG", "65 KG"]},
        {"number": 11, "type": "mcq", "question": "The average height of 30 boys was calculated to be 150 cm. It was detected later that one value of 165 cm was wrongly copied as 135 cm for the computation of the mean. Find the correct mean.", "options": ["145 cm", "151 cm", "160 cm", "165 cm"]},
        {"number": 12, "type": "mcq", "question": "Find the number of triangles in the figure.", "options": ["8", "10", "12", "14"]},
        {"number": 13, "type": "mcq", "question": "13) 0.032 / 100. Select the correct answer from the multiple choice options given below.", "options": ["3.2", "0.00032", "0.0032", "32"]},
        {"number": 14, "type": "mcq", "question": "14) The average weight of 8 person's increases by 2.5 kg when a new person comes in place of one of them weighing 65 kg. What might be the weight of the new person?", "options": ["76 kg", "76.5 kg", "85 kg", "Data inadequate", "None of these"]},
        {"number": 15, "type": "mcq", "question": "15) A grocer has a sale of Rs. 6435, Rs. 6927, Rs. 6855, Rs. 7230 and Rs. 6562 for 5 consecutive months. How much sale must he have in the sixth month so that he gets an average sale of Rs. 6500?", "options": ["4991", "5991", "6001", "6991"]},
        {"number": 16, "type": "mcq", "question": "16) The average weight of 36 men is 50 kg. It was found later that the figure of 37 kg was misread as 73 kg. What is the correct average?", "options": ["49 kg", "51 kg", "50.5 kg", "None of these"]},
        {"number": 17, "type": "mcq", "question": "17) You want to make 200 ml of a solution that contains 25% salt, but only have access to solutions that are 10% salt and 50% salt. How much of each solution must you combine to get 200 ml solution that is the required 25% salt?", "options": ["65 mL of the 50% solution and 135 mL of the 10% solution", "50 mL of the 50% solution and 150 mL of the 10% solution", "75 mL of the 50% solution and 125 mL of the 10% solution", "80 mL of the 50% solution and 120 mL of the 10% solution"]},
        {"number": 18, "type": "mcq", "question": "18) The average of four numbers is 20 . If one of the numbers is removed , the average of the remaining numbers is 15. What number was removed?", "options": ["10", "15", "30", "35", "45"]},
        {"number": 19, "type": "mcq", "question": "19) On a ferry, there are 50 cars and 10 trucks. The cars have an average mass of 1200 kg and the trucks have an average mass of 3000 kg. What is the average mass of all 60 vehicles on the ferry?", "options": ["1200 kg", "1500 kg", "1800 kg", "2100 kg", "2400 kg"]},
        {"number": 20, "type": "mcq", "question": "20) In a garden, there are 10 rows and 12 columns of mango trees. The distance between the two trees is 2 meters and a distance of one meter is left from all sides of the boundary of the garden. The length of the garden is", "options": ["20 m", "22 m", "24 m", "26 m"]},
        {"number": 21, "type": "mcq", "question": "21) The average of seven numbers is 18. The average of first three numbers is 14 and the average of last three numbers is 19. What is the middle number?", "options": ["42", "57", "27", "None of these"]},
        {"number": 22, "type": "mcq", "question": "If sugar content of Batch A with 100 ml of extract is 10 percent, batch B: 200 ml, 12 percent, Batch C: 500 ml, 18 percent ; Batch D : 700 ml, 22 percent, what is the total extracted volume of liquid?", "options": ["1212", "1111", "1222", "1122"]},
        {"number": 23, "type": "mcq", "question": "The following table shows the prices per 100 gram of coffee of different brands. Using quantities as weights find the Weighted Average.", "options": ["4.49", "2.46", "3.46", "3.49"]},
        {"number": 24, "type": "mcq", "question": "24) A cricketer has a mean score of 58 runs in nine innings. Find out how many runs are to be scored by him in the tenth innings to raise the mean score to 61.", "options": ["75", "85", "88", "90"]},
        {"number": 25, "type": "mcq", "question": "25) (1+2) x 3-4 /5 Select the correct answer from the multiple choice options given below. Select the correct answer from the multiple choice options given below.", "options": ["31/5", "1", "-3/5", "41/5"]},
    ]

    section_2 = [
        {"number": 26, "type": "mcq", "question": "I get my best ideas by", "options": ["talking to others", "thinking by myself in my own space", "going to the net and researching", "reading"]},
        {"number": 27, "type": "mcq", "question": "If a question is asked by your Boss that you have no clue about, you will", "options": ["ask colleagues for the answer", "ask your Boss for the answer", "Research on the net for the answer", "Buy some books and research the question."]},
        {"number": 28, "type": "mcq", "question": "My preferred way of learning and understanding things is", "options": ["Conversing with people to have different opinions", "Learning and understanding by myself without engaging or interacting with people", "Reading extensively on the subject by buying books, on the internet, and researching articles."]},
        {"number": 29, "type": "mcq", "question": "What are your lifelong dreams?", "options": ["Learning over Earning", "Earning over Learning", "To enjoy life to the fullest", "Retire early"]},
        {"number": 30, "type": "mcq", "question": "How will your juniors describe you?", "options": ["An easy-going boss", "A boss who is very tough on deadlines and execution", "A boss who demands 200 percent hard work, drives you relentlessly, and is always after achievement of targets", "A boss who is very likable, easy to convince, and not very demanding"]},
        {"number": 31, "type": "mcq", "question": "How would your superiors describe you?", "options": ["A meticulous planner", "A laid-back character", "An absolute execution machine: give him/her a job and he/she will do it perfectly without reminders or supervision", "A nice, easy-going person", "A brilliant thinker and problem solver, but a poor executor"]},
        {"number": 32, "type": "mcq", "question": "What was the assessment of your school/college teachers about you", "options": ["Brilliant student", "Good student", "Average student", "Below average student"]},
        {"number": 33, "type": "mcq", "question": "Which describes you best", "options": ["An easy-going, fun-loving person", "An average person", "A very driven, hard-charging individual", "Willing to go through any hardship and unlimited hard work to secure success"]},
        {"number": 34, "type": "subjective", "question": "How will you organize your relevant department (steps in serial order)?"},
        {"number": 35, "type": "subjective", "question": "Write an application for sudden leave and reasons for the same."},
        {"number": 36, "type": "subjective", "question": "How do you track level of completion of each task? And how do you record all pending task?"},
        {"number": 37, "type": "subjective", "question": "Biggest challenge of your life and how you overcame it."},
        {"number": 38, "type": "subjective", "question": "Most interesting thing you have done in your professional career."},
        {"number": 39, "type": "subjective", "question": "What was the last book you read? Describe the learnings from the book."},
        {"number": 40, "type": "subjective", "question": "Have you played any sport at a competitive level in life? Which one? If answer to above is Yes, what were your learnings in numbered form, from your sport?"},
        {"number": 41, "type": "subjective", "question": "Do you use any apps/ software / checklist tools to plan and track your list of tasks? If yes, tell us which tools. If no, how do you track your To Do List at work ?"},
        {"number": 42, "type": "subjective", "question": "Give us an example of something you have done in your job or in life that everybody told you, you should not do because it wouldn't work, but you still went ahead and did, and achieved success with it"},
        {"number": 43, "type": "subjective", "question": "Biggest achievement in life and professional life."},
        {"number": 44, "type": "subjective", "question": "What was your favorite subject in school, college, technical institutions? Why?"},
        {"number": 45, "type": "subjective", "question": "What has been the biggest disappointment of your life? Was it because of your inability or bad luck?"},
        {"number": 46, "type": "subjective", "question": "What is the highest number of hours you have worked in a day and how many days at a stretch?"},
        {"number": 47, "type": "subjective", "question": "What is the maximum number of hours you are prepared to work on a daily and weekly basis?"},
        {"number": 48, "type": "subjective", "question": "What are your major weaknesses? How do you intend to convert these weaknesses into strengths?"},
        {"number": 49, "type": "subjective", "question": "What is the most interesting thing you have learnt in the past 1 year?"},
        {"number": 50, "type": "subjective", "question": "What are the characteristics exhibited by the best boss you have ever had?"},
        {"number": 51, "type": "subjective", "question": "If 'present you' were competing for a job against 'old you'--i.e. yourself, three years ago--what would you say are the strengths of the \" New You\" that \" Old You\" didn't have?"},
        {"number": 52, "type": "subjective", "question": "Who do you go to for advice and why?"},
        {"number": 53, "type": "subjective", "question": "On a scale of 1-10, how lucky are you? Why?"},
        {"number": 54, "type": "subjective", "question": "Highlight \"THREE AREA OF IMPROVEMENT\" you would like to work upon for your growth."},
        {"number": 55, "type": "subjective", "question": "Could you tell us about a time when you got tough, brutal feedback from your boss?"},
        {"number": 56, "type": "subjective", "question": "Looking back, what would you do differently in life?"},
        {"number": 57, "type": "subjective", "question": "Describe your biggest work failure and how you handled it."},
        {"number": 58, "type": "subjective", "question": "Tell about a goal you recently achieved. What did your initial plan look like? What worked particularly well."},
        {"number": 59, "type": "subjective", "question": "Describe a time when you made a suggestion to improve something on the project that you were working on."},
        {"number": 60, "type": "subjective", "question": "Tell me about a time you had to work on several projects at once. How did you handle that?"},
        {"number": 61, "type": "subjective", "question": "Tell me about a time when you had a disagreement with another Engineer. How did you handle the situation? Were you able to reach a mutually beneficial resolution to that conflict? If not, why were you and your co-worker unable to reach a mutually beneficial resolution? If you knew then what you know now, what would you have done differently to either prevent the conflict, or to resolve it?"},
        {"number": 62, "type": "subjective", "question": "A major obstacle during a project and the steps you took."},
    ]

    section_3 = [
        {"number": 63, "type": "mcq", "question": "Choose the correctly spelled word.", "options": ["conspicuos", "conspicuous", "cospicuous", "conspiuous"]},
        {"number": 64, "type": "mcq", "question": "Find the correct spelling.", "options": ["Battallion", "Battalion", "Bettalion", "Battalean"]},
        {"number": 65, "type": "mcq", "question": "Find the correct spelling.", "options": ["Ammalgamation", "Amalgamation", "Amallgamation", "Amalgamattion"]},
        {"number": 66, "type": "mcq", "question": "With little money but ___ time you can visit ___ museums.", "options": ["little, much", "few, little", "much, few", "much, little"]},
        {"number": 67, "type": "mcq", "question": "67. Which of the below options makes the most sense with respect to the following question? If your requests are met with repeated _, you should just leave him/her alone.", "options": ["hypotheses", "negatives", "rebuffs", "blunts"]},
        {"number": 68, "type": "mcq", "question": "68. Peter is a good friend _ lives in Italy, a country _ I have never visited.( Choose the correct answer and complete the sentence)", "options": ["who, what", "who, which", "that, which", "and, which"]},
        {"number": 69, "type": "mcq", "question": "In each question below, there is a sentence, of which some parts have been jumbled up. Rearrange these parts which are labelled P, Q, R and S to produce the correct sequence. Choose the proper sequence. I saw that\nP : but seeing my host in this mood\nQ : I deemed it proper to take leave\nR : as I had frequently done before\nS : it had been my intention to pass the night there", "options": ["QPSR", "QRPS", "SPQR", "SRPQ"]},
        {"number": 70, "type": "mcq", "question": "Which the following sentences contains an error? A. The design was one of the most unique. B. The design was the most unique. C. The design was unique.", "options": ["A and C", "A and B", "B and C", "None"]},
        {"number": 71, "type": "mcq", "question": "He ___ a glass of fruit juice before he ___ to the airport.", "options": ["drink, drive", "drink, drove", "drinking, drive", "drank, drove"]},
        {"number": 72, "type": "mcq", "question": "When she ___ learning English she ___ already learned French.", "options": ["Start, Has already learne", "Starts, Has already learning", "Started, Had already learned", "Start, Has already learned"]},
        {"number": 73, "type": "mcq", "question": "73. Jane: \"Are you going to the dance on Friday? \"Mary: \"No, I'm not. I _ school dances; they're loud, hot and crowded!\"", "options": ["not enjoy", "don't enjoy", "doesn't enjoy", "am not enjoying"]},
        {"number": 74, "type": "mcq", "question": "Conjugate correctly: When he ___, his mother ___ breakfast.", "options": ["Woke up; Had already prepared", "Wake up; Had already prepared", "Woke up; Had prepared", "Woke up; Had prepared already"]},
        {"number": 75, "type": "mcq", "question": "Mishra ___ for Bombay before Praveen reached the station.", "options": ["have left", "has left", "left", "had left"]},
        {"number": 76, "type": "mcq", "question": "The president ___ for about half an hour when trouble started.", "options": ["has been speaking", "have been speaking", "had been speaking", "was speaking"]},
        {"number": 77, "type": "mcq", "question": "Come ______ with me.", "options": ["Home", "Over", "Into the store"]},
        {"number": 78, "type": "mcq", "question": "I've decided to go ___ business with John Clarke. We're going to open a small tool hire shop.", "options": ["Over", "Into", "Around", "With"]},
        {"number": 79, "type": "mcq", "question": "The journey to the party involved getting ____ a plane, _____ a car, _____ a bicycle and at last I arrived _____ the party.", "options": ["on,at,in,on", "at,in,on,at", "on,in,on,at", "at,in,on,in"]},
        {"number": 80, "type": "mcq", "question": "English ___ all over the world.", "options": ["Speaks", "Is Speak", "Is Speaking", "Is Spoken"]},
        {"number": 81, "type": "mcq", "question": "Synonyms of Fostering", "options": ["Safeguarding", "Neglecting", "Ignoring", "Nuturing"]},
        {"number": 82, "type": "mcq", "question": "Our Sir teaches Mathematics ___ English.", "options": ["Across", "Beside", "Besides", "Both"]},
        {"number": 83, "type": "mcq", "question": "Antonym of Foremost.", "options": ["Hindmost", "Unimportant", "Disposed", "Mature"]},
        {"number": 84, "type": "mcq", "question": "Ram was/ senior to / Sam in college (error spotting).", "options": ["Ram was", "Senior to", "Sam in college", "No Error"]},
        {"number": 85, "type": "mcq", "question": "Find the correct spelling.", "options": ["Obsolete", "Obsoliete", "Obsolite", "Obsoletie"]},
        {"number": 86, "type": "mcq", "question": "Find the correct spelling.", "options": ["Accquaintance", "Acqquaintance", "Acquainttance", "Acquaintance"]},
        {"number": 87, "type": "mcq", "question": "You should always be faithful ___ your promise.", "options": ["on", "to", "with", "over"]},
    ]

    return {
        "section_1": _assessment_attach_figures(section_1),
        "section_2": section_2,
        "section_3": section_3,
    }


def _assessment_hash_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def _assessment_load_answers(invite):
    if not invite or not invite.answers_json:
        return {}
    try:
        parsed = json.loads(invite.answers_json)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {}


def _assessment_answers_for_scoring(answers):
    """Strip reserved meta keys (e.g. __integrity) from stored answers before auto-scoring."""
    if not isinstance(answers, dict):
        return {}
    return {str(k): v for k, v in answers.items() if not str(k).startswith("__")}


def _assessment_integrity_summary(invite):
    """Compact counts for list views (parsed from stored answers_json)."""
    data = _assessment_load_answers(invite)
    if not isinstance(data, dict):
        return None
    meta = data.get("__integrity")
    if not isinstance(meta, dict):
        return None

    def _count(seq, key):
        if meta.get(key) is not None:
            try:
                return max(0, int(meta.get(key)))
            except (TypeError, ValueError):
                pass
        if isinstance(seq, list):
            return len(seq)
        return 0

    tab_ts = meta.get("tab_hide_timestamps_utc") or []
    blur_ts = meta.get("window_blur_timestamps_utc") or []
    paste_ts = meta.get("paste_attempt_timestamps_utc") or []
    tab_n = _count(tab_ts, "tab_hide_count")
    blur_n = _count(blur_ts, "window_blur_count")
    paste_n = _count(paste_ts, "paste_attempt_count")
    try:
        clip_n = max(0, int(meta.get("clipboard_shortcut_blocks") or 0))
    except (TypeError, ValueError):
        clip_n = 0
    try:
        ctx_n = max(0, int(meta.get("context_menu_blocks") or 0))
    except (TypeError, ValueError):
        ctx_n = 0
    dq = bool(meta.get("disqualified"))
    if not dq and tab_n == 0 and blur_n == 0 and paste_n == 0 and clip_n == 0 and ctx_n == 0:
        return None
    return {
        "disqualified": dq,
        "tab_hide_count": tab_n,
        "window_blur_count": blur_n,
        "paste_attempt_count": paste_n,
        "clipboard_shortcut_blocks": clip_n,
        "context_menu_blocks": ctx_n,
    }


def _assessment_media_rel(invite_id, folder, filename):
    """``tenants/{invite company}/{folder}/{filename}`` (candidate routes carry no company login)."""
    from .models.assessment import AssessmentInvite
    from .tenant_context import DEFAULT_TENANT_ID
    from .upload_tenancy import tenant_upload_rel

    invite = db.session.get(AssessmentInvite, int(invite_id))
    tenant_id = (invite.tenant_id if invite else None) or DEFAULT_TENANT_ID
    return tenant_upload_rel(f"{folder}/{filename}", tenant_id)


def _assessment_save_selfie(invite_id, selfie_data_url):
    if not selfie_data_url or not isinstance(selfie_data_url, str):
        return None, "Selfie image is required."
    payload = selfie_data_url.strip()
    if "," in payload:
        _meta, payload = payload.split(",", 1)
    try:
        raw = base64.b64decode(payload, validate=True)
    except Exception:
        return None, "Invalid selfie image format."

    uploads_root = current_app.config.get("UPLOAD_FOLDER")
    if not uploads_root:
        uploads_root = os.path.join(current_app.root_path, "static", "uploads")
    rel = _assessment_media_rel(invite_id, "assessment_selfies", f"assessment_{invite_id}_{uuid.uuid4().hex}.jpg")
    path = os.path.join(uploads_root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(raw)
    return rel, None


ASSESSMENT_RECORDING_MAX_BYTES = 800 * 1024 * 1024  # 800 MB — long tests; tune server/proxy if needed
# Per-chunk limit for streaming upload during the test (15s @ ~350kbps is ~0.7MB).
ASSESSMENT_RECORDING_CHUNK_MAX_BYTES = 15 * 1024 * 1024
# Days after first HR view of the recording before the file is removed (disk + DB path).
ASSESSMENT_RECORDING_HR_RETENTION_DAYS = 15


def _assessment_uploads_root():
    custom = (current_app.config.get("UPLOADS_ROOT") or "").strip()
    if custom:
        uploads_root = os.path.abspath(custom)
    else:
        uploads_root = os.path.abspath(os.path.join(current_app.root_path, "static", "uploads"))
    os.makedirs(uploads_root, exist_ok=True)
    return uploads_root


def _assessment_chunks_dir(uploads_root, invite_id):
    return os.path.join(uploads_root, "assessment_recordings", "_chunks", str(int(invite_id)))


def _assessment_remove_chunks_dir(uploads_root, invite_id):
    """Remove in-progress chunk folder for an invite (if present)."""
    d = _assessment_chunks_dir(uploads_root, invite_id)
    if not os.path.isdir(d):
        return
    try:
        shutil.rmtree(d)
    except OSError as e:
        current_app.logger.warning(
            "Failed to remove assessment recording chunks dir %s: %s", d, e
        )


def _assessment_remove_recording_disk(uploads_root, rel):
    rel = (rel or "").strip()
    if not rel:
        return
    abs_rec = os.path.join(uploads_root, rel.replace("/", os.sep))
    if os.path.isfile(abs_rec):
        try:
            os.remove(abs_rec)
        except OSError as e:
            current_app.logger.warning("Failed to remove assessment recording file %s: %s", abs_rec, e)


def _assessment_clear_recording_fields(invite, uploads_root=None):
    """Remove recording file from disk and clear path + first-view timestamp on the invite."""
    root = uploads_root if uploads_root is not None else _assessment_uploads_root()
    rel = (getattr(invite, "recording_path", None) or "").strip()
    _assessment_remove_recording_disk(root, rel)
    try:
        _assessment_remove_chunks_dir(root, invite.id)
    except Exception:
        pass
    invite.recording_path = None
    invite.recording_first_viewed_at = None


def _assessment_recording_hr_retention_expired(invite):
    viewed = getattr(invite, "recording_first_viewed_at", None)
    if not viewed:
        return False
    return utc_now() - viewed >= timedelta(days=ASSESSMENT_RECORDING_HR_RETENTION_DAYS)


def purge_expired_assessment_recordings():
    """Remove session recordings past HR first-view retention. Safe to run from the daily scheduler."""
    cutoff = utc_now() - timedelta(days=ASSESSMENT_RECORDING_HR_RETENTION_DAYS)
    uploads_root = _assessment_uploads_root()
    rows = (
        AssessmentInvite.query.filter(
            and_(
                AssessmentInvite.recording_path.isnot(None),
                AssessmentInvite.recording_path != "",
                AssessmentInvite.recording_first_viewed_at.isnot(None),
                AssessmentInvite.recording_first_viewed_at <= cutoff,
            )
        )
        .all()
    )
    if not rows:
        return 0
    for inv in rows:
        try:
            _assessment_clear_recording_fields(inv, uploads_root)
        except Exception as e:
            current_app.logger.warning("purge_expired_assessment_recordings invite %s: %s", inv.id, e)
    try:
        db.session.commit()
    except Exception as e:
        current_app.logger.warning("purge_expired_assessment_recordings commit: %s", e)
        db.session.rollback()
        return 0
    return len(rows)


def _assessment_save_recording_file(invite_id, file_storage):
    """Persist candidate session recording; returns relative path under uploads root."""
    if not file_storage:
        return None, "No recording file provided."
    try:
        uploads_root = _assessment_uploads_root()
    except OSError as e:
        current_app.logger.exception("assessment recording: uploads root unavailable")
        return None, f"Server cannot store recordings: {e}"
    raw_name = getattr(file_storage, "filename", None) or "session.webm"
    safe_base = secure_filename(raw_name) or "recording.webm"
    lower = safe_base.lower()
    if not lower.endswith((".webm", ".mp4", ".mkv")):
        safe_base = f"{safe_base}.webm"
    rel = _assessment_media_rel(
        invite_id, "assessment_recordings", f"assessment_{invite_id}_{uuid.uuid4().hex}_{safe_base}"
    )
    abs_path = os.path.join(uploads_root, *rel.split("/"))
    try:
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    except OSError as e:
        current_app.logger.exception("assessment recording: cannot create directory")
        return None, f"Server cannot store recordings: {e}"
    try:
        file_storage.save(abs_path)
    except OSError as e:
        current_app.logger.exception("assessment recording save failed invite=%s", invite_id)
        return None, f"Could not save recording on server: {e}"
    try:
        sz = os.path.getsize(abs_path)
    except OSError:
        sz = 0
    if sz > ASSESSMENT_RECORDING_MAX_BYTES:
        try:
            os.remove(abs_path)
        except OSError:
            pass
        return None, "Recording file is too large."
    if sz < 32:
        try:
            os.remove(abs_path)
        except OSError:
            pass
        return None, "Recording file is empty or invalid."
    return rel, None


def _assessment_save_recording_chunk(invite_id, seq, file_storage):
    """Store one MediaRecorder timeslice during the test. Idempotent for the same seq.

    Returns (info_dict, error_message).
    """
    try:
        seq_i = int(seq)
    except (TypeError, ValueError):
        return None, "Invalid chunk sequence."
    if seq_i < 0 or seq_i > 100_000:
        return None, "Invalid chunk sequence."
    if not file_storage:
        return None, "No recording chunk provided."

    try:
        uploads_root = _assessment_uploads_root()
    except OSError as e:
        current_app.logger.exception("assessment recording chunk: uploads root unavailable")
        return None, f"Server cannot store recordings: {e}"

    chunks_dir = _assessment_chunks_dir(uploads_root, invite_id)
    try:
        os.makedirs(chunks_dir, exist_ok=True)
    except OSError as e:
        current_app.logger.exception("assessment recording chunk: cannot create directory")
        return None, f"Server cannot store recordings: {e}"

    part_name = f"{seq_i:06d}.part"
    abs_part = os.path.join(chunks_dir, part_name)

    # Idempotent retry: already have this seq.
    if os.path.isfile(abs_part) and os.path.getsize(abs_part) >= 1:
        return {"seq": seq_i, "bytes": os.path.getsize(abs_part), "duplicate": True}, None

    tmp_path = abs_part + f".tmp_{uuid.uuid4().hex}"
    try:
        file_storage.save(tmp_path)
        sz = os.path.getsize(tmp_path)
        if sz < 1:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return None, "Recording chunk is empty."
        if sz > ASSESSMENT_RECORDING_CHUNK_MAX_BYTES:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            return None, "Recording chunk is too large."
        # Atomic-ish replace
        if os.path.isfile(abs_part):
            try:
                os.remove(abs_part)
            except OSError:
                pass
        os.replace(tmp_path, abs_part)
    except OSError as e:
        current_app.logger.exception(
            "assessment recording chunk save failed invite=%s seq=%s", invite_id, seq_i
        )
        try:
            if os.path.isfile(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return None, f"Could not save recording chunk: {e}"

    return {"seq": seq_i, "bytes": sz, "duplicate": False}, None


def _assessment_finalize_recording_chunks(invite_id):
    """Concatenate uploaded .part files into one webm under assessment_recordings/.

    Returns (relative_path, error_message).
    """
    try:
        uploads_root = _assessment_uploads_root()
    except OSError as e:
        return None, f"Server cannot store recordings: {e}"

    chunks_dir = _assessment_chunks_dir(uploads_root, invite_id)
    if not os.path.isdir(chunks_dir):
        return None, "No recording chunks found."

    parts = []
    try:
        for name in os.listdir(chunks_dir):
            if not name.endswith(".part"):
                continue
            base = name[: -len(".part")]
            if not base.isdigit():
                continue
            abs_p = os.path.join(chunks_dir, name)
            if os.path.isfile(abs_p) and os.path.getsize(abs_p) >= 1:
                parts.append((int(base), abs_p))
    except OSError as e:
        return None, f"Could not read recording chunks: {e}"

    if not parts:
        return None, "No recording chunks found."

    parts.sort(key=lambda x: x[0])
    # Require contiguous sequence from 0 for a playable MediaRecorder webm.
    expected = 0
    for seq, _path in parts:
        if seq != expected:
            return None, f"Missing recording chunk at sequence {expected}."
        expected += 1

    rel = _assessment_media_rel(
        invite_id, "assessment_recordings", f"assessment_{invite_id}_{uuid.uuid4().hex}_session.webm"
    )
    abs_out = os.path.join(uploads_root, *rel.split("/"))
    try:
        os.makedirs(os.path.dirname(abs_out), exist_ok=True)
    except OSError as e:
        return None, f"Server cannot store recordings: {e}"
    total = 0
    try:
        with open(abs_out, "wb") as out:
            for _seq, abs_p in parts:
                with open(abs_p, "rb") as inp:
                    while True:
                        buf = inp.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)
                        total += len(buf)
                        if total > ASSESSMENT_RECORDING_MAX_BYTES:
                            raise OSError("Recording file is too large.")
    except OSError as e:
        try:
            if os.path.isfile(abs_out):
                os.remove(abs_out)
        except OSError:
            pass
        current_app.logger.exception(
            "assessment recording finalize failed invite=%s", invite_id
        )
        return None, f"Could not assemble recording: {e}"

    if total < 32:
        try:
            os.remove(abs_out)
        except OSError:
            pass
        return None, "Recording file is empty or invalid."

    # Cleanup chunk parts after successful merge.
    _assessment_remove_chunks_dir(uploads_root, invite_id)
    return rel, None


def _assessment_auto_score(answers):
    answers = _assessment_answers_for_scoring(answers or {})
    score = 0
    breakdown = {}
    for qn, expected in ASSESSMENT_OBJECTIVE_ANSWER_KEY.items():
        got = answers.get(str(qn))
        try:
            got_int = int(got)
        except Exception:
            got_int = None
        ok = got_int == expected
        breakdown[str(qn)] = {"expected": expected, "given": got_int, "correct": bool(ok)}
        if ok:
            score += 1
    for qn in ASSESSMENT_ANY_OPTION_CORRECT_QS:
        got = answers.get(str(qn))
        try:
            got_int = int(got)
        except Exception:
            got_int = None
        ok = got_int is not None and got_int > 0
        breakdown[str(qn)] = {
            "expected": "Any selected option",
            "given": got_int,
            "correct": bool(ok),
        }
        if ok:
            score += 1
    return float(score), breakdown


def _assessment_proficiency_row_counts(breakdown):
    """Correct counts for chart rows: Q1–25 (Arithmetic) and Q63–87 (English), each out of 25."""
    bd = breakdown or {}
    ar = sum(1 for n in range(1, 26) if bd.get(str(n), {}).get("correct"))
    en = sum(1 for n in range(63, 88) if bd.get(str(n), {}).get("correct"))
    return ar, en


def _assessment_build_hr_report_email_html(invite, answers, breakdown):
    """HTML body: intro + Arithmetic/English table + Section 2 (Q26–62) Q&A only."""
    name = html.escape((invite.full_name or "Candidate").strip() or "Candidate")
    dept = html.escape((invite.department or "-").strip())
    email_c = html.escape((invite.candidate_email or "-").strip())
    ar_ok, en_ok = _assessment_proficiency_row_counts(breakdown)
    tot = 25
    ar_pct = int(round(100.0 * ar_ok / tot)) if tot else 0
    en_pct = int(round(100.0 * en_ok / tot)) if tot else 0

    intro = (
        f"<p>Please find below the percentage scored by <strong>{name}</strong> in the "
        f"Arithmetic and English proficiency sections.</p>"
    )
    table = (
        '<table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse;max-width:640px;">'
        '<tr style="background:#e5e7eb;">'
        "<td><strong>Section</strong></td><td><strong>Score</strong></td><td><strong>Percentage</strong></td></tr>"
        f"<tr><td>Arithmetic Proficiency</td><td>{ar_ok}/{tot}</td><td>{ar_pct}%</td></tr>"
        f"<tr><td>English Proficiency</td><td>{en_ok}/{tot}</td><td>{en_pct}%</td></tr>"
        "</table>"
    )

    payload = _assessment_questions_payload()
    sec2 = payload.get("section_2") or []
    parts = [
        '<h3 style="margin-top:22px;margin-bottom:8px;">Section 2 — Personality &amp; situational questions (Q26–Q62)</h3>',
        "<p style=\"font-size:13px;color:#475569;margin-top:0;\">Question text and the candidate&apos;s answers for this attempt.</p>",
    ]
    for q in sec2:
        qno = int(q.get("number") or 0)
        if qno < 26 or qno > 62:
            continue
        qtext = html.escape(str(q.get("question") or "(Question text unavailable)"))
        raw = answers.get(str(qno))
        if (q.get("type") or "").lower() == "mcq":
            options = q.get("options") or []
            label = "-"
            try:
                idx = int(raw)
                if 1 <= idx <= len(options):
                    label = f"{idx}. {options[idx - 1]}"
                elif raw is not None and str(raw).strip() != "":
                    label = str(raw).strip()
            except (TypeError, ValueError):
                if raw is not None and str(raw).strip():
                    label = str(raw).strip()
            answer_inner = html.escape(label)
        else:
            text = "" if raw is None else str(raw).strip()
            if not text:
                answer_inner = '<span style="color:#64748b;font-style:italic;">No answer submitted.</span>'
            else:
                answer_inner = html.escape(text).replace("\n", "<br/>\n")
        parts.append(
            '<div style="margin-top:14px;padding-bottom:12px;border-bottom:1px solid #e5e7eb;">'
            f'<div style="font-weight:700;color:#0f172a;">Q{qno}. {qtext}</div>'
            f'<div style="margin-top:6px;font-size:14px;color:#334155;"><strong>Answer:</strong> {answer_inner}</div>'
            "</div>"
        )

    meta = (
        f'<p style="margin-top:18px;font-size:12px;color:#64748b;">'
        f"Department: {dept} | Candidate email: {email_c} | Invite ID: {invite.id}</p>"
    )
    return (
        "<p>Hello HR Team,</p>"
        f"{intro}"
        f'<div style="margin-top:12px;">{table}</div>'
        f'{"".join(parts)}'
        f"{meta}"
        "<p>Regards,<br/><strong>HR Assessment System</strong></p>"
    )


def _assessment_session_deadline(invite):
    """End of in-progress attempt (started_at + test duration)."""
    if not invite.started_at:
        return None
    dur = int(invite.duration_minutes or ASSESSMENT_DURATION_MINUTES)
    return invite.started_at + timedelta(minutes=dur)


def _assessment_link_open_expired(invite, now=None):
    """True if invite was never started and the 15-minute open window passed."""
    now = now or utc_now()
    if invite.started_at or invite.status in ("submitted", "disqualified", "expired"):
        return False
    return bool(invite.expires_at and now > invite.expires_at)


def _assessment_session_expired(invite, now=None):
    """True if a started attempt ran past its allowed test duration."""
    now = now or utc_now()
    if invite.status in ("submitted", "disqualified"):
        return False
    deadline = _assessment_session_deadline(invite)
    if not deadline:
        return _assessment_link_open_expired(invite, now)
    return now > deadline


def _assessment_public_access_expired(invite, now=None):
    if invite.status in ("submitted", "disqualified"):
        return False
    if invite.started_at:
        return _assessment_session_expired(invite, now)
    return _assessment_link_open_expired(invite, now)


def _assessment_extend_session_expiry(invite):
    """After start, link TTL becomes full test duration (not 15 minutes)."""
    if not invite.started_at:
        return
    dur = int(invite.duration_minutes or ASSESSMENT_DURATION_MINUTES)
    session_end = invite.started_at + timedelta(minutes=dur)
    if not invite.expires_at or invite.expires_at < session_end:
        invite.expires_at = session_end


def _assessment_invite_public_payload(invite):
    now = utc_now()
    if invite.status in ("submitted", "disqualified"):
        deadline = invite.expires_at
    elif invite.started_at:
        deadline = _assessment_session_deadline(invite)
    else:
        deadline = invite.expires_at
    seconds_left = max(0, int((deadline - now).total_seconds())) if deadline else 0
    return {
        "id": invite.id,
        "full_name": invite.full_name,
        "candidate_email": invite.candidate_email,
        "department": invite.department,
        "status": invite.status,
        "disqualified": invite.status == "disqualified",
        "duration_minutes": invite.duration_minutes,
        "expires_at": isoformat_api(invite.expires_at),
        "started_at": isoformat_api(invite.started_at),
        "submitted_at": isoformat_api(invite.submitted_at),
        "seconds_left_to_expiry": seconds_left,
        "link_open_minutes": ASSESSMENT_LINK_TTL_MINUTES,
        "attempt_no": invite.attempt_no,
        "camera_granted": bool(invite.camera_granted),
        "mic_granted": bool(invite.mic_granted),
    }


@hr.route("/assessment/invite", methods=["POST"])
@jwt_required()
@hr_required
def create_assessment_invite():
    data = request.get_json(silent=True) or {}
    full_name = (data.get("full_name") or data.get("name") or "").strip()
    department = (data.get("department") or "").strip()
    candidate_email = (data.get("email") or "").strip().lower()
    if not full_name or not department or not candidate_email:
        return jsonify({"success": False, "message": "name, department and email are required"}), 400
    email_err = personal_email_validation_error(candidate_email)
    if email_err:
        return jsonify({"success": False, "message": email_err}), 400

    raw_token = secrets.token_urlsafe(48)
    token_hash = _assessment_hash_token(raw_token)
    invite = AssessmentInvite(
        tenant_id=get_current_tenant_id(),
        full_name=full_name,
        department=department,
        candidate_email=candidate_email,
        token_hash=token_hash,
        expires_at=utc_now() + timedelta(minutes=ASSESSMENT_LINK_TTL_MINUTES),
        duration_minutes=ASSESSMENT_DURATION_MINUTES,
        status="invited",
    )
    db.session.add(invite)
    db.session.commit()

    mail_ok, provider_msg = send_assessment_invite_email(
        to_email=candidate_email,
        candidate_name=full_name,
        department=department,
        token=raw_token,
        valid_minutes=ASSESSMENT_LINK_TTL_MINUTES,
        cc_emails=[
            (get_jwt() or {}).get("email"),
            company_mailbox("ZEPTO_CC_HR"),
            company_mailbox("EMAIL_HR"),
        ],
    )
    if not mail_ok:
        current_app.logger.warning(
            "Assessment invite email send failed for %s. Provider response: %s",
            candidate_email,
            provider_msg,
        )

    base_url = (current_app.config.get("BASE_URL") or "").rstrip("/")
    link = f"{base_url}/assessment?t={raw_token}"
    return jsonify(
        {
            "success": True,
            "message": (
                "Assessment link sent successfully."
                if mail_ok
                else "Invite created, but email delivery failed. Please verify recipient/SMTP and retry."
            ),
            "email_sent": bool(mail_ok),
            "email_provider_message": provider_msg or "",
            "invite": {
                "id": invite.id,
                "full_name": invite.full_name,
                "email": invite.candidate_email,
                "department": invite.department,
                "status": invite.status,
                "expires_at": isoformat_api(invite.expires_at),
                "duration_minutes": invite.duration_minutes,
                "link": link,
            },
        }
    ), 200


@hr.route("/assessment/invites", methods=["GET"])
@jwt_required()
@hr_required
def list_assessment_invites():
    rows = (
        assessment_invite_query().order_by(AssessmentInvite.created_at.desc(), AssessmentInvite.id.desc())
        .limit(500)
        .all()
    )
    out = []
    for r in rows:
        out.append(
            {
                "id": r.id,
                "full_name": r.full_name,
                "candidate_email": r.candidate_email,
                "department": r.department,
                "status": r.status,
                "attempt_no": r.attempt_no,
                "expires_at": isoformat_api(r.expires_at),
                "started_at": isoformat_api(r.started_at),
                "submitted_at": isoformat_api(r.submitted_at),
                "auto_score": r.auto_score,
                "manual_score": r.manual_score,
                "total_score": r.total_score,
                "avg_score": r.avg_score,
                "integrity_summary": _assessment_integrity_summary(r),
                "has_recording": bool((getattr(r, "recording_path", None) or "").strip()),
                "has_selfie": bool((getattr(r, "selfie_path", None) or "").strip()),
            }
        )
    return jsonify({"success": True, "invites": out}), 200


@hr.route("/assessment/invites/<int:invite_id>", methods=["GET"])
@jwt_required()
@hr_required
def get_assessment_invite_detail(invite_id):
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404
    answers = dict(_assessment_load_answers(invite))
    integrity = answers.pop("__integrity", None)
    auto_score, breakdown = _assessment_auto_score(answers)
    manual_marks = {}
    if invite.manual_marks_json:
        try:
            parsed = json.loads(invite.manual_marks_json)
            if isinstance(parsed, dict):
                manual_marks = parsed
        except Exception:
            manual_marks = {}
    return jsonify(
        {
            "success": True,
            "invite": {
                "id": invite.id,
                "full_name": invite.full_name,
                "candidate_email": invite.candidate_email,
                "department": invite.department,
                "status": invite.status,
                "attempt_no": invite.attempt_no,
                "duration_minutes": invite.duration_minutes,
                "expires_at": isoformat_api(invite.expires_at),
                "started_at": isoformat_api(invite.started_at),
                "submitted_at": isoformat_api(invite.submitted_at),
                "selfie_path": invite.selfie_path,
                "has_selfie": bool((getattr(invite, "selfie_path", None) or "").strip()),
                "has_recording": bool((invite.recording_path or "").strip()),
                "camera_granted": bool(invite.camera_granted),
                "mic_granted": bool(invite.mic_granted),
                "answers": answers,
                "integrity": integrity,
                "auto_breakdown": breakdown,
                "auto_score": auto_score,
                "manual_marks": manual_marks,
                "manual_score": invite.manual_score,
                "total_score": invite.total_score,
                "avg_score": invite.avg_score,
                "questions": _assessment_questions_payload(),
            },
        }
    ), 200


@hr.route("/assessment/invites/<int:invite_id>/email-hr-report", methods=["POST"])
@jwt_required()
@hr_required
def email_assessment_hr_report(invite_id):
    """Email HR: Arithmetic + English proficiency table and Section 2 (Q26–62) Q&A for this invite."""
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404
    if invite.status not in ("submitted", "disqualified", "evaluated"):
        return (
            jsonify(
                {
                    "success": False,
                    "message": "Report can only be sent after the candidate has submitted or the attempt has been evaluated.",
                }
            ),
            400,
        )
    if not (invite.answers_json or "").strip():
        return jsonify({"success": False, "message": "No answers recorded for this invite."}), 400

    answers = dict(_assessment_load_answers(invite))
    answers.pop("__integrity", None)
    answers_scoring = _assessment_answers_for_scoring(answers)
    _auto_score, breakdown = _assessment_auto_score(answers_scoring)
    html_body = _assessment_build_hr_report_email_html(invite, answers_scoring, breakdown)
    safe_name = (invite.full_name or "Candidate").strip() or "Candidate"
    subject = f"Assessment report — {safe_name}"
    ok, provider_msg = send_assessment_hr_report_email(subject=subject, html_body=html_body)
    if not ok:
        return (
            jsonify(
                {
                    "success": False,
                    "message": provider_msg or "Failed to send email.",
                }
            ),
            500,
        )
    return jsonify({"success": True, "message": "Report emailed to HR.", "email_provider_message": provider_msg}), 200


@hr.route("/assessment/invites/<int:invite_id>/recording", methods=["GET"])
@jwt_required()
@hr_required
def get_assessment_invite_recording(invite_id):
    """HR-only: stream session recording captured during the test.

    Sets ``recording_first_viewed_at`` on first successful open; removes the file after
    ``ASSESSMENT_RECORDING_HR_RETENTION_DAYS`` from that moment (enforced here and by daily purge).
    """
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404
    rel = (getattr(invite, "recording_path", None) or "").strip()
    if not rel:
        return jsonify({"success": False, "message": "No session recording for this invite"}), 404
    uploads_root = _assessment_uploads_root()

    if _assessment_recording_hr_retention_expired(invite):
        _assessment_clear_recording_fields(invite, uploads_root)
        db.session.commit()
        return jsonify(
            {
                "success": False,
                "message": "This recording was removed after the retention period from the first HR view.",
            }
        ), 404

    abs_path = os.path.join(uploads_root, rel.replace("/", os.sep))
    if not os.path.isfile(abs_path):
        return jsonify({"success": False, "message": "Recording file missing"}), 404

    if invite.recording_first_viewed_at is None:
        invite.recording_first_viewed_at = utc_now()
        db.session.commit()

    mt, _enc = mimetypes.guess_type(abs_path)
    if not mt or not mt.startswith("video/"):
        mt = "video/webm"
    return send_file(
        abs_path,
        mimetype=mt,
        as_attachment=False,
        download_name=os.path.basename(abs_path),
        conditional=True,
    )


@hr.route("/assessment/invites/<int:invite_id>/selfie", methods=["GET"])
@jwt_required()
@hr_required
def get_assessment_invite_selfie(invite_id):
    """HR-only: pre-test verification photo saved when the candidate started the test."""
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404
    rel = (getattr(invite, "selfie_path", None) or "").strip()
    if not rel:
        return jsonify({"success": False, "message": "No verification photo for this invite"}), 404
    uploads_root = current_app.config.get("UPLOAD_FOLDER")
    if not uploads_root:
        uploads_root = os.path.join(current_app.root_path, "static", "uploads")
    abs_path = os.path.join(uploads_root, rel.replace("/", os.sep))
    if not os.path.isfile(abs_path):
        return jsonify({"success": False, "message": "Photo file missing"}), 404
    mt, _enc = mimetypes.guess_type(abs_path)
    if not mt or not mt.startswith("image/"):
        mt = "image/jpeg"
    return send_file(
        abs_path,
        mimetype=mt,
        as_attachment=False,
        download_name=os.path.basename(abs_path),
        conditional=True,
    )


@hr.route("/assessment/invites/<int:invite_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_assessment_invite(invite_id):
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404

    uploads_root = _assessment_uploads_root()
    selfie_path = (invite.selfie_path or "").strip()
    if selfie_path:
        try:
            abs_selfie = os.path.join(uploads_root, selfie_path.replace("/", os.sep))
            if os.path.isfile(abs_selfie):
                os.remove(abs_selfie)
        except Exception as e:
            current_app.logger.warning("Failed to remove assessment selfie for invite %s: %s", invite_id, e)

    try:
        rel_rec = (getattr(invite, "recording_path", None) or "").strip()
        if rel_rec:
            _assessment_remove_recording_disk(uploads_root, rel_rec)
        _assessment_remove_chunks_dir(uploads_root, invite_id)
    except Exception as e:
        current_app.logger.warning("Failed to remove assessment recording for invite %s: %s", invite_id, e)

    db.session.delete(invite)
    db.session.commit()
    return jsonify({"success": True, "message": "Assessment invite deleted successfully."}), 200


@hr.route("/assessment/invites/<int:invite_id>/evaluate", methods=["POST"])
@jwt_required()
@hr_required
def evaluate_assessment_invite(invite_id):
    invite = assessment_invite_query().filter(AssessmentInvite.id == invite_id).first()
    if not invite:
        return jsonify({"success": False, "message": "Invite not found"}), 404
    if invite.status not in ("submitted", "disqualified"):
        return jsonify({"success": False, "message": "Candidate has not submitted yet"}), 400
    data = request.get_json(silent=True) or {}
    marks = data.get("marks") or {}
    if not isinstance(marks, dict):
        return jsonify({"success": False, "message": "marks must be an object"}), 400

    manual_total = 0.0
    normalized = {}
    for qn in ASSESSMENT_MANUAL_QS:
        raw = marks.get(str(qn), marks.get(qn, 0))
        try:
            val = float(raw or 0)
        except Exception:
            val = 0.0
        if val < 0:
            val = 0.0
        normalized[str(qn)] = round(val, 2)
        manual_total += val

    answers = _assessment_load_answers(invite)
    auto_score, _breakdown = _assessment_auto_score(answers)
    total = float(auto_score or 0.0) + float(manual_total)
    max_total = len(ASSESSMENT_OBJECTIVE_ANSWER_KEY) + float(len(ASSESSMENT_ANY_OPTION_CORRECT_QS) + len(ASSESSMENT_MANUAL_QS))
    avg = round((total / max_total) * 100.0, 2) if max_total else 0.0

    invite.manual_marks_json = json.dumps(normalized)
    invite.manual_score = round(manual_total, 2)
    invite.auto_score = round(auto_score, 2)
    invite.total_score = round(total, 2)
    invite.avg_score = avg
    invite.evaluated_at = utc_now()
    invite.evaluated_by = (get_jwt() or {}).get("email")
    db.session.commit()
    return jsonify(
        {
            "success": True,
            "message": "Assessment evaluated successfully.",
            "scores": {
                "auto_score": invite.auto_score,
                "manual_score": invite.manual_score,
                "total_score": invite.total_score,
                "avg_score": invite.avg_score,
            },
        }
    ), 200


@hr.route("/assessment/public/figures/<filename>", methods=["GET"])
def assessment_public_figure(filename):
    safe = os.path.basename((filename or "").strip())
    if safe not in ASSESSMENT_FIGURE_FILENAMES:
        return jsonify({"success": False, "message": "Not found"}), 404
    directory = _assessment_figures_directory()
    full_path = os.path.join(directory, safe)
    if not os.path.isfile(full_path):
        return jsonify({"success": False, "message": "Figure file missing"}), 404
    mime = "image/png" if safe.lower().endswith(".png") else "image/svg+xml"
    return send_from_directory(directory, safe, mimetype=mime)


def _assessment_invite_for_public_request(token):
    from .subscription_service import require_public_workspace_write

    invite = AssessmentInvite.query.filter_by(token_hash=_assessment_hash_token(token)).first()
    if invite:
        require_public_workspace_write(invite.tenant_id)
    return invite


@hr.route("/assessment/public/status", methods=["GET"])
def assessment_public_status():
    token = (request.args.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if _assessment_public_access_expired(invite) and invite.status not in ("submitted", "disqualified"):
        invite.status = "expired"
        db.session.commit()
    return jsonify({"success": True, "invite": _assessment_invite_public_payload(invite)}), 200


@hr.route("/assessment/public/questions", methods=["GET"])
def assessment_public_questions():
    token = (request.args.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status in ("submitted", "disqualified"):
        return jsonify(
            {
                "success": False,
                "message": "Test already submitted" if invite.status == "submitted" else "This attempt was disqualified",
                "status": invite.status,
            }
        ), 409
    if _assessment_link_open_expired(invite):
        invite.status = "expired"
        db.session.commit()
        return jsonify(
            {
                "success": False,
                "message": f"Link expired. Please ask HR for a new invite (valid {ASSESSMENT_LINK_TTL_MINUTES} minutes to start).",
            }
        ), 410
    return jsonify(
        {
            "success": True,
            "invite": _assessment_invite_public_payload(invite),
            "questions": _assessment_questions_payload(),
        }
    ), 200


@hr.route("/assessment/public/start", methods=["POST"])
def assessment_public_start():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status in ("submitted", "disqualified"):
        return jsonify(
            {
                "success": False,
                "message": "Test already submitted" if invite.status == "submitted" else "This attempt was disqualified",
            }
        ), 409
    if _assessment_link_open_expired(invite) and not invite.started_at:
        invite.status = "expired"
        db.session.commit()
        return jsonify(
            {
                "success": False,
                "message": f"Link expired. Please ask HR for a new invite (valid {ASSESSMENT_LINK_TTL_MINUTES} minutes to start).",
            }
        ), 410
    if invite.started_at and _assessment_session_expired(invite):
        invite.status = "expired"
        db.session.commit()
        return jsonify({"success": False, "message": "Test time has ended."}), 410

    selfie_data_url = data.get("selfie_data_url")
    if not invite.selfie_path:
        selfie_path, err = _assessment_save_selfie(invite.id, selfie_data_url)
        if err:
            return jsonify({"success": False, "message": err}), 400
        invite.selfie_path = selfie_path
    invite.camera_granted = bool(data.get("camera_granted"))
    invite.mic_granted = bool(data.get("mic_granted"))
    if not invite.started_at:
        invite.started_at = utc_now()
    _assessment_extend_session_expiry(invite)
    if invite.status not in ("submitted", "disqualified", "expired"):
        invite.status = "started"
    db.session.commit()
    return jsonify({"success": True, "invite": _assessment_invite_public_payload(invite)}), 200


@hr.route("/assessment/public/save-answer", methods=["POST"])
def assessment_public_save_answer():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    answers_patch = data.get("answers") or {}
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    if not isinstance(answers_patch, dict):
        return jsonify({"success": False, "message": "answers must be an object"}), 400

    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status in ("submitted", "disqualified"):
        return jsonify({"success": False, "message": "Test already submitted"}), 409
    if not invite.started_at:
        return jsonify({"success": False, "message": "Test has not started"}), 400
    if _assessment_session_expired(invite):
        invite.status = "expired"
        db.session.commit()
        return jsonify({"success": False, "message": "Test time has ended."}), 410

    current_answers = _assessment_load_answers(invite)
    for k, v in answers_patch.items():
        qn = str(k).strip()
        if not qn or qn.startswith("__"):
            continue
        current_answers[qn] = v
    invite.answers_json = json.dumps(current_answers)
    db.session.commit()
    return jsonify({"success": True}), 200


@hr.route("/assessment/public/submit", methods=["POST"])
def assessment_public_submit():
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or "").strip()
    answers = data.get("answers") or {}
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    if not isinstance(answers, dict):
        return jsonify({"success": False, "message": "answers must be an object"}), 400

    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status in ("submitted", "disqualified"):
        return jsonify({"success": False, "message": "Test already submitted"}), 409
    if not invite.started_at:
        return jsonify({"success": False, "message": "Test has not started"}), 400
    if _assessment_session_expired(invite):
        invite.status = "expired"
        db.session.commit()
        return jsonify({"success": False, "message": "Test time has ended."}), 410

    disqualified = bool(data.get("disqualified"))
    merged = _assessment_load_answers(invite)
    if isinstance(answers, dict):
        merged.update(answers)
    invite.answers_json = json.dumps(merged)
    auto_score, _breakdown = _assessment_auto_score(merged)
    invite.auto_score = round(auto_score, 2)
    invite.manual_score = invite.manual_score or 0.0
    invite.total_score = round(float(invite.auto_score or 0.0) + float(invite.manual_score or 0.0), 2)
    max_total = len(ASSESSMENT_OBJECTIVE_ANSWER_KEY) + float(len(ASSESSMENT_ANY_OPTION_CORRECT_QS) + len(ASSESSMENT_MANUAL_QS))
    invite.avg_score = round((invite.total_score / max_total) * 100.0, 2) if max_total else 0.0
    invite.submitted_at = utc_now()
    invite.status = "disqualified" if disqualified else "submitted"
    db.session.commit()

    if not invite.hr_notified_at:
        ok = send_assessment_submitted_email_to_hr(
            candidate_name=invite.full_name,
            candidate_email=invite.candidate_email,
            department=invite.department,
        )
        if ok:
            invite.hr_notified_at = utc_now()
            db.session.commit()

    msg = (
        "Attempt closed: disqualified after repeated focus loss (e.g. switching tabs)."
        if disqualified
        else "Test submitted successfully."
    )
    return jsonify(
        {
            "success": True,
            "message": msg,
            "invite": _assessment_invite_public_payload(invite),
        }
    ), 200


@hr.route("/assessment/public/upload-recording", methods=["POST"])
def assessment_public_upload_recording():
    """Candidate uploads session video after submit (multipart: token + file)."""
    token = (request.form.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status not in ("submitted", "disqualified"):
        return jsonify({"success": False, "message": "Submit the assessment before uploading a recording"}), 400
    if (getattr(invite, "recording_path", None) or "").strip():
        return jsonify({"success": False, "message": "Recording already uploaded"}), 409

    cl = request.content_length
    if cl is not None and cl > ASSESSMENT_RECORDING_MAX_BYTES:
        return jsonify({"success": False, "message": "Recording file is too large"}), 413

    file = request.files.get("file")
    if not file:
        return jsonify({"success": False, "message": "Recording file is required"}), 400
    rel, err = _assessment_save_recording_file(invite.id, file)
    if err:
        return jsonify({"success": False, "message": err}), 400
    invite.recording_path = rel
    invite.recording_first_viewed_at = None
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("assessment recording db commit failed invite=%s", invite.id)
        return jsonify({"success": False, "message": f"Could not save recording: {e}"}), 500
    # Full-file upload supersedes any in-progress chunks from the streaming path.
    try:
        _assessment_remove_chunks_dir(_assessment_uploads_root(), invite.id)
    except Exception:
        pass
    return jsonify({"success": True, "message": "Recording saved"}), 200


@hr.route("/assessment/public/recording-chunk", methods=["POST"])
def assessment_public_recording_chunk():
    """Upload one MediaRecorder timeslice while the test is running (or final flush after submit).

    multipart: token, seq (0-based int), file
    Does not set recording_path — call recording-finalize after submit.
    """
    token = (request.form.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    # Allow during active test and briefly after submit for the last slice.
    if invite.status not in ("started", "submitted", "disqualified"):
        return jsonify({"success": False, "message": "Recording upload is not allowed for this invite"}), 400
    if (getattr(invite, "recording_path", None) or "").strip():
        return jsonify({"success": False, "message": "Recording already finalized"}), 409

    cl = request.content_length
    if cl is not None and cl > ASSESSMENT_RECORDING_CHUNK_MAX_BYTES + (512 * 1024):
        return jsonify({"success": False, "message": "Recording chunk is too large"}), 413

    seq_raw = request.form.get("seq")
    file = request.files.get("file")
    info, err = _assessment_save_recording_chunk(invite.id, seq_raw, file)
    if err:
        status = 413 if "too large" in err.lower() else 400
        return jsonify({"success": False, "message": err}), status
    return jsonify({"success": True, "message": "Chunk saved", "chunk": info}), 200


@hr.route("/assessment/public/recording-finalize", methods=["POST"])
def assessment_public_recording_finalize():
    """After submit: assemble uploaded chunks into one file and set recording_path.

    Accepts JSON or form: { token }.
    Idempotent if recording_path is already set.
    """
    data = request.get_json(silent=True) or {}
    token = (data.get("token") or request.form.get("token") or "").strip()
    if not token:
        return jsonify({"success": False, "message": "token is required"}), 400
    invite = _assessment_invite_for_public_request(token)
    if not invite:
        return jsonify({"success": False, "message": "Invalid link"}), 404
    if invite.status not in ("submitted", "disqualified"):
        return jsonify({"success": False, "message": "Submit the assessment before finalizing a recording"}), 400

    existing = (getattr(invite, "recording_path", None) or "").strip()
    if existing:
        return jsonify({"success": True, "message": "Recording already saved", "already": True}), 200

    rel, err = _assessment_finalize_recording_chunks(invite.id)
    if err:
        return jsonify({"success": False, "message": err}), 400
    invite.recording_path = rel
    invite.recording_first_viewed_at = None
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception(
            "assessment recording finalize db commit failed invite=%s", invite.id
        )
        # Best-effort: remove assembled file if DB failed so retry can recreate.
        try:
            _assessment_remove_recording_disk(_assessment_uploads_root(), rel)
        except Exception:
            pass
        return jsonify({"success": False, "message": f"Could not save recording: {e}"}), 500
    return jsonify({"success": True, "message": "Recording saved"}), 200


def _ensure_news_feeds_schema():
    """Create news_feeds and add tenant_id / longer labels if startup ensure was skipped."""
    from sqlalchemy import inspect, text

    NewsFeed.__table__.create(bind=db.engine, checkfirst=True)
    try:
        columns = {column["name"]: column for column in inspect(db.engine).get_columns("news_feeds")}
    except Exception:
        return
    statements = []
    if "tenant_id" not in columns:
        statements.append("ALTER TABLE news_feeds ADD COLUMN tenant_id INTEGER")
    for col, ddl in (("circle", "VARCHAR(120)"), ("emp_type", "VARCHAR(120)"), ("file_path", "VARCHAR(500)")):
        current = columns.get(col)
        if current is None:
            continue
        type_name = str(current.get("type") or "")
        if "VARCHAR" in type_name.upper() and "50" in type_name:
            statements.append(f"ALTER TABLE news_feeds MODIFY COLUMN {col} {ddl}")
        elif col == "file_path" and "255" in type_name:
            statements.append("ALTER TABLE news_feeds MODIFY COLUMN file_path VARCHAR(500)")
    if statements:
        dialect = db.engine.dialect.name
        with db.engine.begin() as connection:
            for statement in statements:
                sql = statement
                if dialect == "sqlite":
                    if "MODIFY" in sql:
                        continue
                    sql = sql.replace("INTEGER", "INTEGER")
                connection.execute(text(sql))
    if "tenant_id" not in columns:
        tid = get_current_tenant_id() or 1
        try:
            with db.engine.begin() as connection:
                connection.execute(
                    text("UPDATE news_feeds SET tenant_id = :tid WHERE tenant_id IS NULL"),
                    {"tid": tid},
                )
        except Exception:
            pass


def _serialize_news_feed_post(post):
    file_url = None
    try:
        file_url = post.file_url()
    except Exception:
        current_app.logger.exception("news feed file_url failed for post %s", getattr(post, "id", None))
    created = None
    try:
        created = isoformat_api(post.created_at) if post.created_at else None
    except Exception:
        created = str(post.created_at) if post.created_at else None
    return {
        "id": post.id,
        "title": post.title,
        "content": post.content,
        "file_path": post.file_path,
        "file_url": file_url,
        "circle": post.circle,
        "emp_type": post.emp_type,
        "created_at": created,
    }


def _send_news_feed_email(title, content, circle, emp_type, abs_file_path, news_feed_id):
    """Queue or send announcement email; never raises to the caller."""
    from .jobs import KIND_NEWS_FEED_EMAIL, enqueue, want_async

    job_payload = None
    if want_async():
        try:
            viewer = current_admin()
            job = enqueue(
                KIND_NEWS_FEED_EMAIL,
                {
                    "title": title,
                    "content": content,
                    "circle": circle,
                    "emp_type": emp_type,
                    "attachment_abs_path": abs_file_path,
                    "news_feed_id": news_feed_id,
                },
                tenant_id=get_current_tenant_id(),
                requested_by_admin_id=viewer.id if viewer else None,
            )
            return f"Email queued in the background.", {
                "id": job.id, "status": job.status, "kind": job.kind,
            }
        except Exception:
            current_app.logger.exception("News feed email queue failed; sending inline")
    try:
        ok, msg, recipient_count = send_news_feed_announcement_email(
            title=title,
            content=content,
            circle=circle,
            emp_type=emp_type,
            attachment_abs_path=abs_file_path,
        )
        if ok:
            return f"Email sent to {recipient_count} recipient(s).", job_payload
        return f"Post saved, but email failed: {msg}", job_payload
    except Exception as exc:
        current_app.logger.warning("News feed email error: %s", exc)
        return "Post saved, but email could not be sent.", job_payload


@hr.route("/news-feed", methods=["POST"])
@jwt_required()
@hr_required
def add_news_feed_api():
    data = request.form

    title = (data.get("title") or "").strip()
    content = (data.get("content") or "").strip()
    circle = (data.get("circle") or "All").strip() or "All"
    emp_type = (data.get("emp_type") or "All").strip() or "All"
    if emp_type.lower() in ("all employees", "all"):
        emp_type = "All"
    send_email_flag = (data.get("send_email", "false").strip().lower() == "true")

    if not title or not content:
        return jsonify({
            "success": False,
            "message": "Title and content are required",
        }), 400

    try:
        _ensure_news_feeds_schema()
    except Exception:
        current_app.logger.exception("news_feeds schema ensure failed")

    filename = None
    abs_file_path = None
    try:
        if "file" in request.files:
            file = request.files["file"]
            if file and file.filename:
                import uuid as _uuid
                from .upload_tenancy import tenant_upload_rel

                filename = tenant_upload_rel(f"news/{_uuid.uuid4().hex[:12]}/{secure_filename(file.filename)}")
                if len(filename) > 500:
                    filename = filename[:500]
                upload_dir = current_app.config.get("UPLOAD_FOLDER") or os.path.join(current_app.static_folder or "static", "uploads")
                abs_file_path = os.path.join(upload_dir, *filename.split("/"))
                os.makedirs(os.path.dirname(abs_file_path), exist_ok=True)
                file.save(abs_file_path)

        news_feed = NewsFeed(
            title=title[:255],
            content=content,
            file_path=filename,
            circle=circle[:120],
            emp_type=emp_type[:120],
            tenant_id=get_current_tenant_id(),
        )
        db.session.add(news_feed)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("News feed save failed")
        return jsonify({
            "success": False,
            "message": "Could not save this news feed. Check title, circle, and try again.",
        }), 500

    email_status = None
    job_payload = None
    if send_email_flag:
        email_status, job_payload = _send_news_feed_email(
            title, content, circle, emp_type, abs_file_path, news_feed.id
        )

    response_message = "News feed posted successfully."
    if email_status:
        response_message = f"{response_message} {email_status}"

    body = {
        "success": True,
        "message": response_message,
        "news_feed": {
            "id": news_feed.id,
            "title": news_feed.title,
            "file": news_feed.file_path,
            "circle": news_feed.circle,
            "emp_type": news_feed.emp_type,
        },
        "item": _serialize_news_feed_post(news_feed),
    }
    if job_payload:
        body["async"] = True
        body["job_id"] = job_payload["id"]
        body["job"] = job_payload
    return jsonify(body), 201


@hr.route("/news-feed", methods=["GET"])
@jwt_required()
@hr_required
def list_news_feed_history():
    """List news feed posts for HR (history view)."""
    try:
        _ensure_news_feeds_schema()
    except Exception:
        current_app.logger.exception("news_feeds schema ensure failed on list")

    try:
        circle = request.args.get("circle")
        emp_type = request.args.get("emp_type")

        q = NewsFeed.query.filter(tenant_column_clause(NewsFeed.tenant_id)).order_by(
            NewsFeed.created_at.desc()
        )

        if circle and circle.lower() != "all":
            q = q.filter(NewsFeed.circle == circle)
        if emp_type and emp_type.lower() not in ("all", "all employees"):
            q = q.filter(NewsFeed.emp_type == emp_type)

        posts = q.limit(200).all()
        items = []
        for post in posts:
            try:
                items.append(_serialize_news_feed_post(post))
            except Exception:
                current_app.logger.exception("Skipped news feed row %s", getattr(post, "id", None))

        return jsonify({
            "success": True,
            "count": len(items),
            "items": items,
        }), 200
    except Exception:
        db.session.rollback()
        current_app.logger.exception("News feed history failed")
        return jsonify({
            "success": False,
            "message": "Could not load news feed history. Refresh and try again.",
            "items": [],
        }), 500


@hr.route("/news-feed/<int:post_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_news_feed(post_id):
    """Delete a news feed post (HR only)."""
    post = NewsFeed.query.filter(
        NewsFeed.id == post_id, tenant_column_clause(NewsFeed.tenant_id)
    ).first()
    if not post:
        return jsonify({"success": False, "message": "News feed post not found"}), 404

    try:
        db.session.delete(post)
        db.session.commit()
        return jsonify({"success": True, "message": "News feed post deleted"}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e) or "Failed to delete post"}), 500


@hr.route("/employee/lookup", methods=["GET"])
@jwt_required()
@hr_required
def search_employee_api_for_asset():
    """Look up a single employee by emp_id (e.g. for asset assignment). Use /employee/search for filter by emp_type and circle."""
    emp_id = request.args.get("emp_id")

    if not emp_id:
        return jsonify({
            "success": False,
            "message": "emp_id is required"
        }), 400

    # Admin is the source of truth
    admin = tenant_admin_query().filter_by(emp_id=emp_id, is_exited=False).first()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    return jsonify({
        "success": True,
        "employee": {
            "admin_id": admin.id,
            "name": admin.first_name,
            "emp_id": admin.emp_id,
            "email": admin.email,
            "circle": admin.circle,
            "emp_type": admin.emp_type
        }
    }), 200


@hr.route("/employee/<int:admin_id>/assets/assignments", defaults={"section": "assignments"})
@hr.route("/employee/<int:admin_id>/assets/loans", defaults={"section": "loans"})
@hr.route("/employee/<int:admin_id>/assets/export", defaults={"section": "export"})
@jwt_required()
@hr_required
def employee_asset_ledger(admin_id, section):
    from .employee_assets import asset_page, export_assets

    employee = get_admin_in_tenant(admin_id)
    if not employee:
        return jsonify(success=False, message="Employee not found"), 404
    return export_assets(employee) if section == "export" else asset_page(employee, section)


@hr.route("/employee/<int:admin_id>/assets", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_assets(admin_id):
    employee = get_admin_in_tenant(admin_id)
    if not employee:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    # Legacy HR-assigned assets (manual Add Assets flow)
    legacy_assets = []
    for a in Asset.query.filter_by(admin_id=admin_id).all():
        row = a.to_dict()
        row["source"] = "hr"
        row["category"] = row.get("category") or "HR Asset"
        row["status"] = "Returned" if row.get("return_date") else "Assigned"
        legacy_assets.append(row)

    # IT inventory assignments (same source as Dashboard → My Assets)
    it_assets = []
    try:
        from .it import _serialize_emp_assets

        for item in _serialize_emp_assets(employee):
            photos = item.get("photos") or []
            if not isinstance(photos, list):
                photos = []
            category = (item.get("category") or "IT Asset").strip()
            parts = [
                category,
                item.get("brand"),
                item.get("make"),
                item.get("model"),
                item.get("hwType"),
            ]
            description = " · ".join(str(p).strip() for p in parts if p and str(p).strip())
            remark_bits = []
            if item.get("assetTag"):
                remark_bits.append(f"Tag: {item['assetTag']}")
            if item.get("assetId"):
                remark_bits.append(f"Unit: {item['assetId']}")
            if item.get("serialNumber"):
                remark_bits.append(f"S/N: {item['serialNumber']}")
            if item.get("quantity"):
                remark_bits.append(f"Qty: {item['quantity']}")
            issue_raw = item.get("assignedDate") or ""
            issue_date = str(issue_raw)[:10] if issue_raw else None
            it_assets.append({
                "id": f"it-{item.get('id')}",
                "name": item.get("name") or "Asset",
                "description": description or None,
                "issue_date": issue_date,
                "return_date": None,
                "remark": " · ".join(remark_bits) if remark_bits else None,
                "images": photos,
                "admin_id": admin_id,
                "source": "it",
                "category": category,
                "status": item.get("status") or "Assigned",
                "asset_tag": item.get("assetTag"),
                "serial_number": item.get("serialNumber"),
                "quantity": item.get("quantity"),
            })
    except Exception as exc:
        current_app.logger.warning("IT assets merge for employee %s failed: %s", admin_id, exc)

    assets = legacy_assets + it_assets

    return jsonify({
        "success": True,
        "employee": {
            "id": employee.id,
            "name": employee.first_name,
            "email": employee.email,
            "emp_id": employee.emp_id,
        },
        "assets": assets,
    }), 200



@hr.route("/assign-asset", methods=["POST"])
@jwt_required()
@hr_required
def assign_asset():
    admin_id = request.form.get("admin_id")
    name = request.form.get("name")
    description = request.form.get("description")
    remark = request.form.get("remark")

    if not admin_id or not name:
        return jsonify({
            "success": False,
            "message": "admin_id and asset name are required"
        }), 400

    admin = get_admin_in_tenant(admin_id)
    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    # -------------------------
    # Handle multiple images
    # -------------------------
    uploaded_files = request.files.getlist("images")
    image_paths = []

    from .upload_tenancy import tenant_upload_rel

    upload_base = tenant_upload_rel(f"assets/{admin.id}", tenant_id_for_admin(admin))
    upload_dir = os.path.join(
        current_app.root_path, "static", "uploads", *upload_base.split("/")
    )
    os.makedirs(upload_dir, exist_ok=True)

    for file in uploaded_files:
        if file and file.filename:
            filename = secure_filename(file.filename)
            save_path = os.path.join(upload_dir, filename)
            file.save(save_path)

            image_paths.append(f"{upload_base}/{filename}")

    try:
        asset = Asset(
            name=name,
            description=description,
            remark=remark,
            admin_id=admin.id,
            image_files=",".join(image_paths),
            issue_date=date.today()
        )

        db.session.add(asset)
        db.session.commit()

    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Asset assign error: {e}")
        return jsonify({
            "success": False,
            "message": "Unable to assign asset"
        }), 500

    # -------------------------
    # Send email (NON-BLOCKING)
    # -------------------------
    send_asset_assigned_email(admin, asset)

    return jsonify({
        "success": True,
        "message": "Asset assigned successfully"
    }), 201



@hr.route("/assets/<int:asset_id>", methods=["PUT"])
@jwt_required()
@hr_required
def update_asset_api(asset_id):
    asset = Asset.query.get(asset_id)
    if not asset or not admin_id_in_tenant(asset.admin_id):
        return jsonify({
            "success": False,
            "message": "Asset not found"
        }), 404

    data = request.form

    # Existing images
    uploaded_filenames = asset.get_image_files() or []

    # -------------------------
    # Handle new images
    # -------------------------
    if "images" in request.files:
        from .upload_tenancy import tenant_upload_rel

        upload_base = tenant_upload_rel(f"assets/{asset.admin_id}", tenant_id_for_admin(asset.admin))
        upload_dir = os.path.join(
            current_app.root_path,
            "static", "uploads",
            *upload_base.split("/")
        )
        os.makedirs(upload_dir, exist_ok=True)

        for file in request.files.getlist("images"):
            if file and file.filename:
                filename = secure_filename(file.filename)
                file.save(os.path.join(upload_dir, filename))
                uploaded_filenames.append(f"{upload_base}/{filename}")

    # -------------------------
    # Update fields
    # -------------------------
    asset.name = data.get("name", asset.name)
    asset.description = data.get("description", asset.description)
    asset.remark = data.get("remark", asset.remark)

    # Dates (safe parsing)
    if data.get("issue_date"):
        asset.issue_date = datetime.fromisoformat(
            data.get("issue_date")
        ).date()

    if data.get("return_date"):
        asset.return_date = datetime.fromisoformat(
            data.get("return_date")
        ).date()
    else:
        asset.return_date = None

    asset.set_image_files(uploaded_filenames)

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Asset update failed: {e}")
        return jsonify({
            "success": False,
            "message": "Unable to update asset"
        }), 500

    # -------------------------
    # Email (reuse SAME function)
    # -------------------------
    send_asset_assigned_email(asset.admin, asset)

    return jsonify({
        "success": True,
        "message": "Asset updated successfully",
        "asset": asset.to_dict()
    }), 200


# --------------------------------------------------
# LOCATIONS (Office / Punch-in radius)
# --------------------------------------------------
def _parse_location_coordinate(value):
    """Decimal degrees, or degrees/minutes/seconds such as 28° 24' 32\" N."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text_value = str(value).strip()
    if not text_value:
        return 0.0
    try:
        return float(text_value)
    except (TypeError, ValueError):
        pass
    match = re.match(
        r"""^\s*
        ([+-]?\d+(?:\.\d+)?)
        (?:\s*[°º]\s*(\d+(?:\.\d+)?)?)?
        (?:\s*['\u2032]\s*(\d+(?:\.\d+)?)?)?
        (?:\s*(?:["\u2033])\s*)?
        \s*([NnSsEeWw])?
        \s*$
        """,
        text_value,
        re.VERBOSE,
    )
    if not match:
        raise ValueError("invalid coordinate")
    degrees = float(match.group(1))
    minutes = float(match.group(2) or 0)
    seconds = float(match.group(3) or 0)
    decimal = abs(degrees) + minutes / 60.0 + seconds / 3600.0
    if degrees < 0:
        decimal = -decimal
    hemisphere = (match.group(4) or "").upper()
    if hemisphere in ("S", "W"):
        decimal = -abs(decimal)
    return decimal


@hr.route("/locations", methods=["GET"])
@jwt_required()
@hr_required
def list_locations():
    locations = location_query().all()
    return jsonify({
        "success": True,
        "locations": [
            {
                "id": loc.id,
                "name": loc.name,
                "latitude": loc.latitude,
                "longitude": loc.longitude,
                "radius": loc.radius,
                "grace": loc.grace if getattr(loc, "grace", None) is not None else 25,
            }
            for loc in locations
        ]
    }), 200


@hr.route("/locations", methods=["POST"])
@jwt_required()
@hr_required
def create_location():
    data = request.get_json() or {}
    name = (data.get("name") or "").strip()
    lat = data.get("latitude")
    lng = data.get("longitude")
    radius = data.get("radius", 100)
    grace = data.get("grace", 25)

    if not name:
        return jsonify({"success": False, "message": "Location name is required"}), 400
    if len(name) > 255:
        return jsonify({"success": False, "message": "Location name must be 255 characters or fewer"}), 400
    try:
        lat_f = _parse_location_coordinate(lat)
        lng_f = _parse_location_coordinate(lng)
        radius_f = float(radius) if radius is not None else 100.0
        grace_f = float(grace) if grace is not None else 25.0
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid latitude, longitude, radius or grace"}), 400

    if radius_f <= 0:
        return jsonify({"success": False, "message": "Radius must be greater than 0"}), 400
    if grace_f < 0:
        return jsonify({"success": False, "message": "Grace cannot be negative"}), 400

    loc = Location(
        tenant_id=get_current_tenant_id(), name=name, latitude=lat_f, longitude=lng_f, radius=radius_f, grace=grace_f
    )
    db.session.add(loc)
    try:
        db.session.commit()
    except (DataError, OperationalError, StatementError, IntegrityError):
        db.session.rollback()
        current_app.logger.exception("create_location failed")
        return jsonify({
            "success": False,
            "message": "Could not save this location. Use a shorter name, or restart the server so the location table can be updated.",
        }), 400
    return jsonify({
        "success": True,
        "message": "Location added successfully",
        "location": {
            "id": loc.id,
            "name": loc.name,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "radius": loc.radius,
            "grace": loc.grace,
        }
    }), 201


@hr.route("/locations/<int:loc_id>", methods=["DELETE"])
@jwt_required()
@hr_required
def delete_location(loc_id):
    loc = location_query().filter(Location.id == loc_id).first()
    if not loc:
        return jsonify({"success": False, "message": "Location not found"}), 404
    db.session.delete(loc)
    db.session.commit()
    return jsonify({"success": True, "message": "Location deleted"}), 200


# --------------------------------------------------
# NOC (No Objection Certificate)
# Driven by Resignation/Separation: HR sees employees who submitted separation form
# --------------------------------------------------
@hr.route("/noc", methods=["GET"])
@jwt_required()
@hr_required
def list_noc():
    """Return employees who submitted resignation (separation form). HR sees them and takes NOC action."""
    resignations = (
        Resignation.query.join(Admin, Resignation.admin_id == Admin.id)
        .filter(admin_tenant_clause())
        .order_by(Resignation.applied_on.desc())
        .all()
    )
    result = []
    for r in resignations:
        admin = r.admin
        noc_rec = Noc.query.filter_by(admin_id=r.admin_id).order_by(Noc.noc_date.desc()).first()
        has_upload = Noc_Upload.query.filter_by(admin_id=r.admin_id).first() is not None
        if has_upload:
            noc_status = "Uploaded"
        elif noc_rec:
            noc_status = "Pending"
        else:
            noc_status = "No NOC"
        result.append({
            "resignation_id": r.id,
            "admin_id": r.admin_id,
            "emp_id": admin.emp_id if admin else "N/A",
            "name": admin.first_name if admin else "N/A",
            "email": admin.email if admin else None,
            "resignation_date": r.resignation_date.isoformat() if r.resignation_date else None,
            "reason": (r.reason or "")[:200],
            "applied_on": r.applied_on.isoformat() if getattr(r.applied_on, "isoformat", None) else str(r.applied_on),
            "noc_id": noc_rec.id if noc_rec else None,
            "noc_date": noc_rec.noc_date.isoformat() if noc_rec and noc_rec.noc_date else None,
            "noc_status": noc_status,
        })
    return jsonify({"success": True, "noc_list": result}), 200


@hr.route("/noc", methods=["POST"])
@jwt_required()
@hr_required
def create_noc():
    data = request.get_json() or {}
    admin_id = data.get("admin_id")
    noc_date_str = data.get("noc_date")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    admin = get_admin_in_tenant(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    existing = Noc.query.filter_by(admin_id=admin_id).first()
    if existing:
        return jsonify({"success": True, "message": "NOC record already exists", "noc": {"id": existing.id}}), 200
    try:
        noc_date = datetime.fromisoformat(noc_date_str).date() if noc_date_str else date.today()
    except (TypeError, ValueError):
        noc_date = date.today()
    resignation = Resignation.query.filter_by(admin_id=admin_id).first()
    if resignation and resignation.resignation_date:
        noc_date = resignation.resignation_date
    noc = Noc(admin_id=admin_id, noc_date=noc_date, status="Pending")
    db.session.add(noc)
    db.session.commit()
    return jsonify({
        "success": True,
        "message": "NOC record created",
        "noc": {"id": noc.id, "admin_id": noc.admin_id, "noc_date": noc.noc_date.isoformat(), "status": noc.status},
    }), 201


@hr.route("/leave-accrual/summary", methods=["GET"])
@jwt_required()
@hr_required
def leave_accrual_summary():
    """Quick monitoring endpoint for latest leave accrual runs."""
    from .commands.leave_accrual import ensure_leave_accrual_log_columns

    ensure_leave_accrual_log_columns()
    in_tenant = LeaveAccrualLog.admin_id.in_(tenant_admin_ids())
    latest_run_date = (
        db.session.query(db.func.max(LeaveAccrualLog.run_date)).filter(in_tenant).scalar()
    )
    empty_run = {
        "events_total": 0,
        "admins_affected": 0,
        "pl_credits": 0,
        "cl_credits": 0,
        "pl_bonuses": 0,
        "year_resets": 0,
        "skips": 0,
        "errors": 0,
    }
    if not latest_run_date:
        return jsonify(
            {
                "success": True,
                "latest_run_date": None,
                "latest_run": empty_run,
                "recent_runs": [],
                "exceptions": [],
            }
        ), 200

    run_limit = request.args.get("limit", type=int) or 7
    run_limit = max(1, min(run_limit, 31))

    def _run_stats_for_date(run_date):
        events_total = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(in_tenant, LeaveAccrualLog.run_date == run_date)
            .scalar()
            or 0
        )
        admins_affected = (
            db.session.query(db.func.count(db.distinct(LeaveAccrualLog.admin_id)))
            .filter(in_tenant, LeaveAccrualLog.run_date == run_date)
            .scalar()
            or 0
        )
        pl_credits = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                LeaveAccrualLog.event_key.like("PL%"),
            )
            .scalar()
            or 0
        )
        cl_credits = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                LeaveAccrualLog.event_key.like("CL%"),
            )
            .scalar()
            or 0
        )
        year_resets = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                LeaveAccrualLog.event_key.like("YEAR_RESET%"),
                ~LeaveAccrualLog.event_key.like("SKIP%"),
            )
            .scalar()
            or 0
        )
        pl_bonuses = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                LeaveAccrualLog.event_key.like("PL_BONUS%"),
            )
            .scalar()
            or 0
        )
        skips = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                or_(
                    LeaveAccrualLog.status == "skipped",
                    LeaveAccrualLog.event_key.like("SKIP%"),
                ),
            )
            .scalar()
            or 0
        )
        errors = (
            db.session.query(db.func.count(LeaveAccrualLog.id))
            .filter(
                in_tenant,
                LeaveAccrualLog.run_date == run_date,
                LeaveAccrualLog.status == "error",
            )
            .scalar()
            or 0
        )
        return {
            "run_date": run_date.isoformat(),
            "events_total": int(events_total),
            "admins_affected": int(admins_affected),
            "pl_credits": int(pl_credits),
            "cl_credits": int(cl_credits),
            "pl_bonuses": int(pl_bonuses),
            "year_resets": int(year_resets),
            "skips": int(skips),
            "errors": int(errors),
        }

    recent_run_dates = (
        db.session.query(LeaveAccrualLog.run_date)
        .filter(in_tenant)
        .distinct()
        .order_by(LeaveAccrualLog.run_date.desc())
        .limit(run_limit)
        .all()
    )
    recent_runs = [_run_stats_for_date(row[0]) for row in recent_run_dates if row and row[0]]

    exception_rows = (
        db.session.query(LeaveAccrualLog, Admin)
        .join(Admin, Admin.id == LeaveAccrualLog.admin_id)
        .filter(
            in_tenant,
            or_(
                LeaveAccrualLog.status.in_(("skipped", "error")),
                LeaveAccrualLog.event_key.like("SKIP%"),
            ),
        )
        .order_by(LeaveAccrualLog.run_date.desc(), LeaveAccrualLog.id.desc())
        .limit(80)
        .all()
    )
    exceptions = []
    for log_row, admin in exception_rows:
        exceptions.append(
            {
                "run_date": log_row.run_date.isoformat() if log_row.run_date else None,
                "admin_id": admin.id,
                "emp_id": admin.emp_id,
                "name": admin.first_name or admin.email,
                "event_key": log_row.event_key,
                "status": log_row.status,
                "reason_code": log_row.reason_code,
                "reason_text": log_row.reason_text,
                "amount": log_row.amount,
            }
        )

    return jsonify(
        {
            "success": True,
            "latest_run_date": latest_run_date.isoformat(),
            "latest_run": _run_stats_for_date(latest_run_date),
            "recent_runs": recent_runs,
            "exceptions": exceptions,
        }
    ), 200


@hr.route("/noc/upload", methods=["POST"])
@jwt_required()
@hr_required
def upload_noc():
    """Upload NOC document. Auto-creates Noc record if employee has Resignation but no Noc yet."""
    admin_id = request.form.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    admin = get_admin_in_tenant(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"success": False, "message": "No file provided"}), 400
    noc = Noc.query.filter_by(admin_id=admin_id).order_by(Noc.noc_date.desc()).first()
    if not noc:
        resignation = Resignation.query.filter_by(admin_id=admin_id).first()
        noc_date = resignation.resignation_date if resignation and resignation.resignation_date else date.today()
        noc = Noc(admin_id=admin_id, noc_date=noc_date, status="Pending")
        db.session.add(noc)
        db.session.flush()
    claims = get_jwt()
    emp_type = claims.get("emp_type") or "Human Resource"
    from .upload_tenancy import tenant_upload_path

    filename = secure_filename(f"{admin.emp_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{file.filename}")
    file_path, rel_path = tenant_upload_path(
        os.path.join(current_app.root_path, "static", "uploads"),
        f"noc/{filename}",
        tenant_id_for_admin(admin),
    )
    file.save(file_path)
    noc_upload = Noc_Upload(admin_id=admin_id, file_path=rel_path, emp_type_uploader=emp_type)
    db.session.add(noc_upload)
    noc.status = "Uploaded"
    db.session.commit()
    return jsonify({"success": True, "message": "NOC file uploaded successfully"}), 201


@hr.route("/noc-requests", methods=["GET"])
@jwt_required()
@hr_required
def hr_list_noc_department_requests():
    """HR panel — only Human Resource department_key rows."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    status_raw = (request.args.get("status") or "All").strip()
    items = list_noc_requests("hr", admin, status_raw)
    return jsonify({"success": True, "requests": items}), 200


@hr.route("/noc-applications", methods=["GET"])
@jwt_required()
@hr_required
def hr_list_employee_noc_applications():
    """Tenant-scoped HR view of employee NOC applications and legacy clearances."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .models.seperation import NocApplicationRequest

    from .noc_application_admin_service import admin_requests_by_application, workflow_status

    tenant_ids = tenant_admin_ids(tenant_id_for_admin(admin))
    admin_request_map = admin_requests_by_application(tenant_id_for_admin(admin))
    letters_only = request.args.get("scope") == "letters"
    query = NocApplicationRequest.query.filter(NocApplicationRequest.admin_id.in_(tenant_ids))
    if letters_only:
        query = query.filter(NocApplicationRequest.request_type != "exit_no_dues")
    rows = query.order_by(NocApplicationRequest.created_at.desc(), NocApplicationRequest.id.desc()).all()
    department_rows_by_separation = {}
    if not letters_only:
        department_rows = NocDepartmentRequest.query.filter(
            NocDepartmentRequest.admin_id.in_(tenant_ids)
        ).order_by(NocDepartmentRequest.requested_at.desc(), NocDepartmentRequest.id.desc()).all()
        for department_row in department_rows:
            department_rows_by_separation.setdefault(department_row.resignation_id, []).append(department_row)
    requests = []
    noc_department_labels = {
        "HR": "Human Resource",
        "ACCOUNTS": "Accounts",
        "MANAGER": "Reporting Manager(s)",
        "IT": "IT Department",
        "INVENTORY": "Inventory",
    }
    for row in rows:
        employee = Admin.query.get(row.admin_id)
        resignation = Resignation.query.get(row.separation_id) if row.separation_id else None
        request_type_labels = {
            "exit_no_dues": "No dues clearance (Exit)",
            "banking_bonafide": "Bonafide letter for banking purpose",
            "travel_bonafide": "Bonafide letter for visa (personal holiday)",
            "other": "Other reason",
        }
        selected_department_rows = (
            department_rows_by_separation.get(row.separation_id, [])
            if row.request_type == "exit_no_dues" else []
        )
        _adm = admin_request_map.get(row.id)
        _wf = workflow_status(row) if row.request_type != "exit_no_dues" else "exit_separation"
        requests.append({
            "id": row.id,
            "request_type": row.request_type,
            "request_label": request_type_labels.get(row.request_type, row.request_type),
            "other_reason": row.other_reason,
            "details": row.details,
            "status": row.status,
            "workflow_status": _wf,
            "admin_request_id": _adm.id if _adm else None,
            "admin_request_status": _adm.status if _adm else None,
            "can_submit_to_admin": bool(
                row.request_type != "exit_no_dues"
                and getattr(row, "hr_document_path", None)
                and _wf in ("pending_hr", "rejected")
            ),
            "hr_remarks": getattr(row, "hr_remarks", None) or "",
            "hr_document": ({
                "filename": os.path.basename(row.hr_document_path),
                "download_url": f"/api/HumanResource/noc-applications/{row.id}/download",
            } if getattr(row, "hr_document_path", None) else None),
            "created_at": isoformat_api(row.created_at) if row.created_at else None,
            "employee_name": ((employee.first_name or employee.user_name or "").strip() if employee else ""),
            "employee_id": employee.emp_id if employee else None,
            "email": employee.email if employee else None,
            "circle": employee.circle if employee else None,
            "separation_id": row.separation_id,
            "manager_status": (resignation.status or "Pending") if resignation else None,
            "departments": [
                {
                    "id": department.id,
                    "department_key": (department.department_key or "").upper(),
                    "department_label": noc_department_labels.get(
                        (department.department_key or "").upper(), department.department_key or "Department"
                    ),
                    "status": _effective_noc_row_status(department, department.resignation),
                    "requested_at": isoformat_api(department.requested_at) if department.requested_at else None,
                    "filename": os.path.basename(department.file_path) if department.file_path else None,
                    "download_url": f"/api/HumanResource/noc-requests/{department.id}/download"
                        if department.file_path else None,
                }
                for department in selected_department_rows
            ],
        })
    represented_separations = {
        item.get("separation_id") for item in requests
        if item.get("request_type") == "exit_no_dues" and item.get("separation_id")
    }
    for separation_id, clearance_rows in department_rows_by_separation.items():
        if separation_id in represented_separations or not clearance_rows:
            continue
        resignation = clearance_rows[0].resignation
        employee = clearance_rows[0].employee
        requests.append({
            "id": f"legacy-separation-{separation_id}",
            "request_type": "exit_no_dues",
            "request_label": "No dues clearance (Exit)",
            "other_reason": None,
            "details": (resignation.reason or "Department no-dues clearance request") if resignation else "Department no-dues clearance request",
            "hr_remarks": (getattr(resignation, "hr_remarks", None) or "") if resignation else "",
            "status": "Pending",
            "created_at": isoformat_api(clearance_rows[0].requested_at) if clearance_rows[0].requested_at else None,
            "employee_name": ((employee.first_name or employee.user_name or "").strip() if employee else ""),
            "employee_id": employee.emp_id if employee else None,
            "email": employee.email if employee else None,
            "circle": employee.circle if employee else None,
            "separation_id": separation_id,
            "manager_status": (resignation.status or "Pending") if resignation else None,
            "workflow_status": "exit_separation",
            "admin_request_id": None,
            "admin_request_status": None,
            "can_submit_to_admin": False,
            "departments": [{
                "id": department.id,
                "department_key": (department.department_key or "").upper(),
                "department_label": noc_department_labels.get(
                    (department.department_key or "").upper(), department.department_key or "Department"
                ),
                "status": _effective_noc_row_status(department, department.resignation),
                "requested_at": isoformat_api(department.requested_at) if department.requested_at else None,
                "filename": os.path.basename(department.file_path) if department.file_path else None,
                "download_url": f"/api/HumanResource/noc-requests/{department.id}/download"
                    if department.file_path else None,
            } for department in clearance_rows],
        })
    requests.sort(key=lambda item: (item.get("created_at") or "", str(item.get("id") or "")), reverse=True)
    return jsonify({"success": True, "requests": requests}), 200


def _get_hr_noc_application(application_id, hr_admin, *, lock=False):
    from .models.seperation import NocApplicationRequest

    tenant_ids = tenant_admin_ids(tenant_id_for_admin(hr_admin))
    query = (
        NocApplicationRequest.query.join(Admin, NocApplicationRequest.admin_id == Admin.id)
        .filter(Admin.id.in_(tenant_ids), NocApplicationRequest.id == application_id)
    )
    if lock:
        query = query.with_for_update(of=NocApplicationRequest)
    return query.first()


@hr.route("/official-email-requests", methods=["GET", "POST"])
@jwt_required()
@hr_required
def hr_official_email_requests():
    """HR: request IT to generate an official email, and track IT's response."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .official_email_service import create_official_email_request, list_official_email_requests
    from .tenant_context import get_current_tenant_id

    if request.method == "POST":
        result, message, code = create_official_email_request(admin, request.get_json(silent=True) or {})
        if result is None:
            return jsonify({"success": False, "message": message}), code
        return jsonify(result), code
    status = (request.args.get("status") or "all").strip()
    return jsonify(list_official_email_requests(get_current_tenant_id(), status_filter=status)), 200


@hr.route("/noc-applications/history", methods=["GET"])
@jwt_required()
@hr_required
def hr_noc_application_history():
    """Admin decisions for HR-submitted NOC / letter applications."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .noc_application_admin_service import list_noc_application_history

    status = (request.args.get("status") or "all").strip()
    return jsonify(list_noc_application_history(tenant_id_for_admin(admin), status_filter=status)), 200


@hr.route("/noc-applications/<int:application_id>/submit-admin", methods=["POST"])
@jwt_required()
@hr_required
def hr_submit_noc_application_to_admin(application_id):
    """Submit the HR response document and remarks together for Admin approval."""
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    application = _get_hr_noc_application(application_id, admin, lock=True)
    if not application:
        return jsonify({"success": False, "message": "NOC application not found"}), 404
    from .noc_application_admin_service import submit_noc_application_to_admin

    payload = request.get_json(silent=True, force=True)
    if payload is None and not request.get_data():
        payload = {}
    if not isinstance(payload, dict):
        return jsonify({"success": False, "message": "Provide remarks in a JSON object."}), 400
    remarks = payload.get("remarks", payload.get("hr_remarks"))
    if remarks is not None and not isinstance(remarks, str):
        return jsonify({"success": False, "message": "Remarks must be text."}), 400
    result, message, code = submit_noc_application_to_admin(application, remarks=remarks)
    if result is None:
        return jsonify({"success": False, "message": message}), code
    return jsonify(result), code


@hr.route("/noc-applications/<int:application_id>/remarks", methods=["POST"])
@jwt_required()
@hr_required
def hr_save_noc_application_remarks(application_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    application = _get_hr_noc_application(application_id, admin)
    if not application:
        return jsonify({"success": False, "message": "NOC application not found"}), 404
    if application.request_type != "exit_no_dues":
        return jsonify({
            "success": False,
            "message": "Include HR remarks when submitting the NOC response to Admin.",
        }), 409
    payload = request.get_json(silent=True) or {}
    remarks = str(payload.get("remarks") or "").strip()
    if len(remarks) > 2000:
        return jsonify({"success": False, "message": "Remarks must be 2000 characters or fewer."}), 400
    application.hr_remarks = remarks or None
    db.session.commit()
    return jsonify({"success": True, "message": "HR remarks saved.", "hr_remarks": application.hr_remarks or ""}), 200


@hr.route("/noc-applications/<int:application_id>/upload", methods=["POST"])
@jwt_required()
@hr_required
def hr_upload_noc_application_document(application_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    application = _get_hr_noc_application(application_id, admin, lock=True)
    if not application:
        return jsonify({"success": False, "message": "NOC application not found"}), 404
    if application.request_type == "exit_no_dues":
        return jsonify({"success": False, "message": "Upload exit clearance in the HR department row."}), 409
    from .noc_application_admin_service import workflow_status

    if workflow_status(application) in ("pending_admin", "approved"):
        return jsonify({
            "success": False,
            "message": "Document is locked while this NOC is with Admin or approved.",
        }), 409
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"success": False, "message": "No file provided"}), 400
    safe_name = secure_filename(file.filename)
    extension = os.path.splitext(safe_name)[1].lower()
    if extension not in {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg"}:
        return jsonify({"success": False, "message": "Upload a PDF, Word document, or image file."}), 400

    employee = Admin.query.get(application.admin_id)
    if not employee:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    from .upload_tenancy import tenant_upload_path

    filename = secure_filename(
        f"noc_application_{application.id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_name}"
    )
    absolute_path, relative_path = tenant_upload_path(
        os.path.join(current_app.root_path, "static", "uploads"),
        os.path.join("noc_applications", filename),
        tenant_id_for_admin(employee),
    )
    file.save(absolute_path)
    application.hr_document_path = relative_path
    db.session.commit()
    return jsonify({
        "success": True,
        "message": "NOC document uploaded.",
        "hr_document": {
            "filename": os.path.basename(relative_path),
            "download_url": f"/api/HumanResource/noc-applications/{application.id}/download",
        },
    }), 200


@hr.route("/noc-applications/<int:application_id>/download", methods=["GET"])
@jwt_required()
@hr_required
def hr_download_noc_application_document(application_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    application = _get_hr_noc_application(application_id, admin)
    if not application or not application.hr_document_path:
        return jsonify({"success": False, "message": "NOC document not found"}), 404
    uploads_root = os.path.realpath(os.path.join(current_app.root_path, "static", "uploads"))
    file_path = os.path.realpath(os.path.join(uploads_root, application.hr_document_path))
    if os.path.commonpath([uploads_root, file_path]) != uploads_root or not os.path.isfile(file_path):
        return jsonify({"success": False, "message": "NOC document not found"}), 404
    from .pdf_watermark import send_download_file
    return send_download_file(
        path=file_path,
        download_name=os.path.basename(application.hr_document_path),
        as_attachment=True,
    )


@hr.route("/noc-requests/<int:req_id>/upload", methods=["POST"])
@jwt_required()
@hr_required
def hr_upload_noc_department_document(req_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    file = request.files.get("file")
    out = upload_noc_document("hr", admin, req_id, file)
    code = out.pop("http", 200)
    return jsonify({k: v for k, v in out.items()}), code


@hr.route("/noc-requests/<int:req_id>/download", methods=["GET"])
@jwt_required()
@hr_required
def hr_download_noc_department_document(req_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    out = download_noc_document("hr", admin, req_id)
    if not out.get("success"):
        return jsonify({"success": False, "message": out.get("message", "Error")}), out.get("http", 400)
    from .pdf_watermark import send_download_file
    return send_download_file(
        path=out["path"],
        download_name=out["download_name"],
        as_attachment=True,
    )


@hr.route("/employee-directory", methods=["GET"])
@jwt_required()
@hr_required
def hr_employee_directory():
    """Return one dashboard page without loading employee profiles or exit data."""
    page = request.args.get("page", 1, type=int)
    if not 1 <= page <= 1000000:
        return jsonify(success=False, message="Invalid page"), 400
    query = tenant_admin_query().filter(
        func.coalesce(Admin.is_active, True) == True,
        func.coalesce(Admin.is_exited, False) == False,
    )
    for key, column in (("circle", Admin.circle), ("emp_type", Admin.emp_type)):
        value = request.args.get(key, "").strip()
        if value:
            query = query.filter(func.lower(column) == value.lower())
    term = request.args.get("q", "").strip().lower()
    if term:
        query = query.filter(or_(
            func.lower(Admin.first_name).contains(term, autoescape=True),
            func.lower(Admin.emp_id).contains(term, autoescape=True),
        ))
    rows = query.with_entities(
        Admin.id, Admin.first_name, Admin.email, Admin.emp_id, Admin.circle, Admin.emp_type
    ).order_by(Admin.first_name, Admin.id).offset((page - 1) * 4).limit(4)
    return jsonify(success=True, count=query.count(), employees=[
        dict(id=e.id, name=e.first_name, email=e.email, emp_id=e.emp_id,
             circle=e.circle, type=e.emp_type) for e in rows
    ])


@hr.route("/employee/search", methods=["GET"])
@jwt_required()
@hr_required
def search_employee_api():
    emp_type = request.args.get("emp_type")
    circle = request.args.get("circle")

    if not emp_type or not circle:
        return jsonify({
            "success": False,
            "message": "emp_type and circle are required"
        }), 400

    emp_type_norm = (emp_type or "").strip()
    circle_norm = (circle or "").strip()
    employees = (
        Admin.query.filter(
            admin_tenant_clause(),
            func.lower(func.coalesce(Admin.emp_type, "")) == emp_type_norm.lower(),
            func.lower(func.coalesce(Admin.circle, "")) == circle_norm.lower(),
            # Treat NULL as legacy-active/non-exited; exclude explicitly inactive or exited employees.
            or_(Admin.is_active == True, Admin.is_active.is_(None)),
            or_(Admin.is_exited == False, Admin.is_exited.is_(None))
        ).all()
    )

    admin_ids = [e.id for e in employees]
    desig_by_admin = {}
    if admin_ids:
        for emp_row in Employee.query.filter(Employee.admin_id.in_(admin_ids)).all():
            desig_by_admin[emp_row.admin_id] = emp_row.designation

    empty_message = (
        f"No employee exists for {emp_type_norm} in {circle_norm}. "
        "Select a different department or circle and search again."
        if not employees
        else None
    )
    return jsonify({
        "success": True,
        "count": len(employees),
        "message": empty_message,
        "employees": [
            {
                "id": e.id,
                "email": e.email,
                "user_name": e.user_name,
                "first_name": e.first_name,
                "emp_id": e.emp_id,
                "mobile": e.mobile,
                "doj": e.doj.isoformat() if e.doj else None,
                "circle": e.circle,
                "emp_type": e.emp_type,
                "designation": desig_by_admin.get(e.id),
            }
            for e in employees
        ]
    }), 200


@hr.route("/employee/by-email/<path:email_path>", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_api(email_path):
    """Get Admin (employee) by email. Uses path so URL-encoded @ and dots are preserved."""
    from .notice_settings import notice_period_days_for
    email = unquote(email_path).strip()
    admin = tenant_admin_query().filter(
        Admin.email == email,
        # Treat NULL as not-exited (older rows may have NULL in is_exited)
        or_(Admin.is_exited == False, Admin.is_exited.is_(None))
    ).first()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    emp_row = Employee.query.filter_by(admin_id=admin.id).first()

    return jsonify({
        "success": True,
        "employee": {
            "email": admin.email,
            "user_name": admin.user_name,
            "first_name": admin.first_name,
            "emp_id": admin.emp_id,
            "mobile": admin.mobile,
            "doj": admin.doj.isoformat() if admin.doj else None,
            "circle": admin.circle,
            "emp_type": admin.emp_type,
            "designation": emp_row.designation if emp_row else None,
            "notice_period_days": notice_period_days_for(admin),
            **serialize_employment_fields(admin),
        }
    }), 200


@hr.route("/employee/by-email/<path:email_path>", methods=["PUT"], endpoint="hr_update_employee")
@jwt_required()
@hr_required
def update_employee_api(email_path):
    """Update Admin (employee) by email."""
    email = re.sub(r"\s+", "", unquote(email_path)).strip().lower()
    admin = tenant_admin_query().filter(
        func.lower(func.replace(func.trim(Admin.email), " ", "")) == email,
        # Treat NULL as not-exited (older rows may have NULL in is_exited)
        or_(Admin.is_exited == False, Admin.is_exited.is_(None))
    ).first()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    data = request.get_json() or {}
    from .employee_profile_change_service import (
        prepare_profile_change,
        stage_profile_change,
        update_result_message,
    )
    from .plan_features import reserved_platform_role_error

    for field in ("emp_type", "circle"):
        reserved_err = reserved_platform_role_error(get_current_tenant_id(), str(data.get(field) or ""))
        if reserved_err:
            return jsonify(success=False, message=reserved_err), 400
    data, pending_changes, pending_error = prepare_profile_change(admin, data)
    if pending_error:
        return jsonify({"success": False, "message": pending_error}), 400
    if not data and not pending_changes:
        return jsonify({
            "success": False,
            "message": "No fields to update"
        }), 400

    if "email" in data:
        new_email = re.sub(r"\s+", "", str(data.get("email") or "")).strip().lower()
        if not new_email or "@" not in new_email:
            return jsonify({
                "success": False,
                "message": "Please enter a valid email address."
            }), 400
        current = re.sub(r"\s+", "", (admin.email or "")).strip().lower()
        if new_email != current:
            conflict = tenant_admin_query(tenant_id_for_admin(admin)).filter(
                func.lower(func.replace(func.trim(Admin.email), " ", "")) == new_email,
                Admin.id != admin.id,
            ).first()
            if conflict:
                return jsonify({
                    "success": False,
                    "message": "This email is already registered to another employee."
                }), 400
            admin.email = new_email

    if "emp_type" in data:
        proposed_emp_type = str(data.get("emp_type") or "").strip()
        if not proposed_emp_type or not _is_allowed_master_value(MASTER_TYPE_DEPARTMENT, proposed_emp_type):
            return jsonify({
                "success": False,
                "message": "Invalid employee type. Please select a configured department."
            }), 400
        admin.emp_type = proposed_emp_type[:50]

    if "circle" in data:
        proposed_circle = str(data.get("circle") or "").strip()
        if not proposed_circle or not _is_allowed_master_value(MASTER_TYPE_CIRCLE, proposed_circle):
            return jsonify({
                "success": False,
                "message": "Invalid circle. Please select a configured circle."
            }), 400
        old_circle = (admin.circle or "").strip()
        if _norm_circle_name(old_circle) != _norm_circle_name(proposed_circle):
            eff_raw = data.get("circle_effective_from")
            if not eff_raw:
                return jsonify({
                    "success": False,
                    "message": "circle_effective_from is required when changing circle (YYYY-MM-DD).",
                }), 400
            try:
                effective_from = datetime.fromisoformat(str(eff_raw).strip()[:10]).date()
            except (ValueError, TypeError):
                return jsonify({
                    "success": False,
                    "message": "Invalid circle_effective_from (YYYY-MM-DD)",
                }), 400
            hr_email = (get_jwt() or {}).get("email") or "unknown"
            ok, err = _apply_circle_transfer(
                admin,
                proposed_circle,
                effective_from,
                hr_email,
                data.get("circle_transfer_notes"),
            )
            if not ok:
                return jsonify({"success": False, "message": err}), 400
        else:
            admin.circle = proposed_circle[:50]

    if "user_name" in data:
        val = str(data.get("user_name") or "").strip()
        if val:
            admin.user_name = val[:120]

    if "first_name" in data:
        val = str(data.get("first_name") or "").strip()
        if val:
            admin.first_name = val[:150]

    if "emp_id" in data:
        val = str(data.get("emp_id") or "").strip()
        if val:
            admin.emp_id = val[:10]

    if "mobile" in data:
        val = str(data.get("mobile") or "").strip().replace(" ", "")[:15]
        if val:
            if len(val) != 10 or not val.isdigit():
                return jsonify({
                    "success": False,
                    "message": "Mobile number must be exactly 10 digits."
                }), 400
            admin.mobile = val

    if "doj" in data and data.get("doj"):
        try:
            admin.doj = datetime.fromisoformat(str(data["doj"]).strip()[:10]).date()
            if not _payload_has_employment_keys(data) and is_probation_employment(admin):
                try:
                    derived = resolve_employment_payload(
                        {
                            "probation_start_date": admin.doj.isoformat(),
                            "probation_duration_months": admin.probation_duration_months or 6,
                        },
                        doj=admin.doj,
                        existing=admin,
                    )
                    apply_employment_fields(
                        admin,
                        derived,
                        changed_by=(get_jwt() or {}).get("email"),
                        notes="DOJ change",
                        send_email=True,
                    )
                except EmploymentStatusError:
                    pass
            _sync_probation_after_doj_change(admin)
        except (ValueError, TypeError):
            return jsonify({
                "success": False,
                "message": "Invalid DOJ format (YYYY-MM-DD)"
            }), 400

    if _payload_has_employment_keys(data):
        try:
            employment_fields = resolve_employment_payload(
                data, doj=admin.doj, existing=admin, for_create=False
            )
        except EmploymentStatusError as emp_err:
            return jsonify({"success": False, "message": str(emp_err)}), 400
        apply_employment_fields(
            admin,
            employment_fields,
            changed_by=(get_jwt() or {}).get("email"),
            notes="HR employee update",
            send_email=True,
        )
        if is_probation_employment(admin):
            _sync_probation_after_doj_change(admin)

    if "designation" in data:
        proposed_desig = str(data.get("designation") or "").strip()
        if proposed_desig and not _is_valid_profile_designation(proposed_desig):
            return jsonify({
                "success": False,
                "message": "Invalid designation. Use 2–100 characters (letters, numbers, spaces, and common punctuation)."
            }), 400
        if proposed_desig:
            _upsert_employee_designation_for_admin(admin, proposed_desig)

    if "notice_period_days" in data:
        from .notice_settings import change_employee_notice
        change_employee_notice(admin, data["notice_period_days"], get_jwt().get("email"))

    if pending_changes:
        stage_profile_change(admin, pending_changes)

    db.session.commit()

    message, pending_fields = update_result_message(pending_changes)
    if data and pending_changes:
        labels = message.split(". ", 1)[-1]
        message = f"Saved the other details. {labels}"
    return jsonify({
        "success": True,
        "message": message,
        "pending_approval": bool(pending_changes),
        "pending_fields": pending_fields,
    }), 200


@hr.route("/admin-requests", methods=["POST"])
@jwt_required()
@hr_required
def create_admin_request():
    """HR writes a request that Admin reviews. It does not change employee data."""
    from .employee_profile_change_service import stage_general_request

    data = request.get_json(silent=True) or {}
    try:
        stage_general_request(data.get("subject"), data.get("details"))
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("HR admin request failed")
        return jsonify({"success": False, "message": "Could not send this request."}), 500
    return jsonify({
        "success": True,
        "pending_approval": True,
        "message": "Request sent to Admin. It stays pending until an Admin approves or rejects it.",
    }), 201


@hr.route("/employee-change-requests", methods=["GET"])
@jwt_required()
@hr_required
def list_employee_change_requests():
    """HR history of profile changes sent for Admin approval."""
    from .employee_profile_change_service import list_change_requests, request_tenant_id

    status = (request.args.get("status") or "all").strip()
    rows = list_change_requests(request_tenant_id(), status)
    return jsonify({"success": True, "requests": rows, "count": len(rows)}), 200


@hr.route("/employee-change-requests/summary", methods=["GET"])
@jwt_required()
@hr_required
def employee_change_requests_summary():
    """Badge counts for HR Request History (new Admin approvals/rejections)."""
    from .employee_profile_change_service import request_history_summary, request_tenant_id

    since = (request.args.get("since") or "").strip() or None
    summary = request_history_summary(request_tenant_id(), since=since)
    return jsonify({"success": True, "summary": summary}), 200


@hr.route("/circle-transfers", methods=["GET"])
@jwt_required()
@hr_required
def list_circle_transfers():
    """HR: list circle transfer history (optional filters)."""
    circle = (request.args.get("circle") or "").strip()
    q = (request.args.get("q") or "").strip()
    from_eff = (request.args.get("effective_from") or "").strip()
    to_eff = (request.args.get("effective_to") or "").strip()

    query = EmployeeCircleHistory.query.options(joinedload(EmployeeCircleHistory.admin)).filter(
        EmployeeCircleHistory.admin_id.in_(tenant_admin_ids())
    )
    needs_admin_join = bool(q) or (circle and circle.lower() != "all")
    if needs_admin_join:
        query = query.join(Admin, EmployeeCircleHistory.admin_id == Admin.id)
    if circle and circle.lower() != "all":
        query = query.filter(
            or_(
                db.func.lower(EmployeeCircleHistory.from_circle) == circle.lower(),
                db.func.lower(EmployeeCircleHistory.to_circle) == circle.lower(),
            )
        )
    if q:
        like = f"%{q.lower()}%"
        query = query.filter(
            or_(
                db.func.lower(Admin.first_name).like(like),
                db.func.lower(Admin.email).like(like),
                db.func.lower(db.func.coalesce(Admin.emp_id, "")).like(like),
            )
        )
    if from_eff:
        try:
            query = query.filter(EmployeeCircleHistory.effective_from >= datetime.fromisoformat(from_eff[:10]).date())
        except ValueError:
            return jsonify({"success": False, "message": "Invalid effective_from date"}), 400
    if to_eff:
        try:
            query = query.filter(EmployeeCircleHistory.effective_from <= datetime.fromisoformat(to_eff[:10]).date())
        except ValueError:
            return jsonify({"success": False, "message": "Invalid effective_to date"}), 400

    rows = query.order_by(EmployeeCircleHistory.effective_from.desc(), EmployeeCircleHistory.id.desc()).limit(500).all()
    return jsonify({
        "success": True,
        "count": len(rows),
        "transfers": [_serialize_circle_history_row(r) for r in rows],
    }), 200


@hr.route("/employee/by-email/<path:email_path>/circle-history", methods=["GET"])
@jwt_required()
@hr_required
def get_employee_circle_history(email_path):
    email = unquote(email_path).strip()
    admin = tenant_admin_query().filter(
        Admin.email == email,
        or_(Admin.is_exited == False, Admin.is_exited.is_(None)),
    ).first()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    rows = (
        EmployeeCircleHistory.query.filter_by(admin_id=admin.id)
        .order_by(EmployeeCircleHistory.effective_from.desc(), EmployeeCircleHistory.id.desc())
        .all()
    )
    return jsonify({
        "success": True,
        "employee": {
            "email": admin.email,
            "emp_id": admin.emp_id,
            "first_name": admin.first_name,
            "current_circle": admin.circle,
        },
        "history": [_serialize_circle_history_row(r, admin) for r in rows],
    }), 200


# --------------------------------------------------
# Ex-employee document sharing (time-limited link, no login)
# --------------------------------------------------
@hr.route("/ex-employee-documents/send", methods=["POST"])
@jwt_required()
@hr_required
def send_ex_employee_documents():
    mail_cfg_err = zeptomail_config_error()
    if mail_cfg_err:
        return jsonify({"success": False, "message": mail_cfg_err}), 503

    recipient_email = (request.form.get("recipient_email") or request.form.get("email") or "").strip().lower()
    email_err = personal_email_validation_error(recipient_email)
    if email_err:
        return jsonify({"success": False, "message": email_err}), 400

    display_names_raw = request.form.get("display_names") or "[]"
    try:
        display_names = json.loads(display_names_raw)
    except json.JSONDecodeError:
        return jsonify({"success": False, "message": "Invalid display_names (expect JSON array)"}), 400

    if not isinstance(display_names, list) or len(display_names) == 0:
        return jsonify({"success": False, "message": "At least one file with a display name is required"}), 400

    uploaded = request.files.getlist("files")
    if not uploaded or len(uploaded) == 0:
        return jsonify({"success": False, "message": "At least one file is required"}), 400
    if len(display_names) != len(uploaded):
        return jsonify({"success": False, "message": "Each file must have a matching display name"}), 400

    for i, name in enumerate(display_names):
        dn = str(name or "").strip()
        orig_upload = secure_filename((uploaded[i].filename or f"file_{i + 1}")) or f"document_{i + 1}"
        if not dn:
            dn = orig_upload
        else:
            dn = _ex_employee_download_name(dn, orig_upload, orig_upload)
        if len(dn) > 240:
            base, ext = os.path.splitext(dn)
            dn = (base[: max(1, 240 - len(ext))] + ext) if ext else dn[:240]
        display_names[i] = dn

    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_ex_employee_token(raw_token)
    expires_at = utc_now() + timedelta(hours=EX_EMPLOYEE_LINK_TTL_HOURS)

    created_by = None
    try:
        created_by = int(get_jwt_identity())
    except (TypeError, ValueError):
        created_by = None

    share = ExEmployeeDocShare(
        token_hash=token_hash,
        recipient_email=recipient_email,
        expires_at=expires_at,
        created_by_admin_id=created_by,
    )
    db.session.add(share)
    db.session.flush()

    from .upload_tenancy import tenant_upload_rel

    share_rel = tenant_upload_rel(f"ex_employee_docs/{share.id}", get_current_tenant_id())
    share_dir = _abs_path_from_rel(share_rel)
    os.makedirs(share_dir, exist_ok=True)

    try:
        for idx, file_storage in enumerate(uploaded):
            if not file_storage or not file_storage.filename:
                raise ValueError("Empty file upload")
            orig_name = secure_filename(file_storage.filename) or f"file_{idx + 1}"
            disk_name = f"{uuid.uuid4().hex}_{orig_name}"
            rel_path = f"{share_rel}/{disk_name}"
            abs_path = os.path.join(share_dir, disk_name)
            file_storage.save(abs_path)
            db.session.add(
                ExEmployeeDocFile(
                    share_id=share.id,
                    display_name=display_names[idx],
                    stored_rel_path=rel_path,
                )
            )
        db.session.flush()

        base_url = current_app.config.get("BASE_URL", "").rstrip("/")
        doc_link = f"{base_url}/ex-employee-documents?t={raw_token}"

        email_ok, email_msg = send_ex_employee_documents_email(
            recipient_email=recipient_email,
            doc_link=doc_link,
            document_names=list(display_names),
            valid_hours=EX_EMPLOYEE_LINK_TTL_HOURS,
        )

        if not email_ok:
            db.session.rollback()
            try:
                if os.path.isdir(share_dir):
                    for fn in os.listdir(share_dir):
                        try:
                            os.remove(os.path.join(share_dir, fn))
                        except OSError:
                            pass
                    os.rmdir(share_dir)
            except OSError:
                pass
            return jsonify(
                {
                    "success": False,
                    "message": email_msg or "Email could not be sent. Nothing was saved.",
                    "email_provider_message": email_msg or "",
                }
            ), 502

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("ex-employee document upload failed: %s", e)
        try:
            if os.path.isdir(share_dir):
                for fn in os.listdir(share_dir):
                    try:
                        os.remove(os.path.join(share_dir, fn))
                    except OSError:
                        pass
                os.rmdir(share_dir)
        except OSError:
            pass
        return jsonify({"success": False, "message": "Failed to store files. Please try again."}), 500

    return jsonify(
        {
            "success": True,
            "message": f"Documents sent. The recipient has {EX_EMPLOYEE_LINK_TTL_HOURS} hours to download using the email link.",
            "expires_at": isoformat_api(expires_at),
        }
    ), 201


@hr.route("/ex-employee-documents/public/<path:token>", methods=["GET"])
def ex_employee_documents_public_info(token):
    """Public: list files for a valid, unexpired token (no auth)."""
    token = (token or "").strip()
    if not token:
        return jsonify({"success": False, "message": "Invalid link", "expired": False}), 400
    th = _hash_ex_employee_token(token)
    share = ExEmployeeDocShare.query.filter_by(token_hash=th).first()
    if not share:
        return jsonify({"success": False, "message": "Invalid or expired link", "expired": True}), 404
    if utc_now() > share.expires_at:
        return jsonify(
            {
                "success": False,
                "message": "This download link has expired. Please contact HR for a new link.",
                "expired": True,
            }
        ), 410

    files = [
        {"id": f.id, "display_name": f.display_name}
        for f in sorted(share.files or [], key=lambda x: x.id)
    ]
    return jsonify(
        {
            "success": True,
            "expired": False,
            "expires_at": isoformat_api(share.expires_at),
            "files": files,
        }
    ), 200


@hr.route("/ex-employee-documents/public/<path:token>/download/<int:file_id>", methods=["GET"])
def ex_employee_documents_public_download(token, file_id):
    """Public: download one file (no auth)."""
    token = (token or "").strip()
    if not token:
        return jsonify({"success": False, "message": "Invalid link"}), 400
    th = _hash_ex_employee_token(token)
    share = ExEmployeeDocShare.query.filter_by(token_hash=th).first()
    if not share:
        return jsonify({"success": False, "message": "Invalid or expired link"}), 404
    if utc_now() > share.expires_at:
        return jsonify({"success": False, "message": "This link has expired"}), 410

    doc_file = ExEmployeeDocFile.query.filter_by(id=file_id, share_id=share.id).first()
    if not doc_file:
        return jsonify({"success": False, "message": "File not found"}), 404

    abs_path = _abs_path_from_rel(doc_file.stored_rel_path)
    if not os.path.isfile(abs_path):
        return jsonify({"success": False, "message": "File missing on server"}), 404

    download_name = _ex_employee_download_name(
        doc_file.display_name, doc_file.stored_rel_path, abs_path
    )
    mime, _ = mimetypes.guess_type(abs_path)
    if not mime:
        mime, _ = mimetypes.guess_type(download_name)
    from .pdf_watermark import send_download_file
    return send_download_file(
        path=abs_path,
        download_name=download_name,
        mimetype=mime or "application/octet-stream",
        as_attachment=True,
    )


@hr.route("/ex-employee-documents/history", methods=["GET"])
@jwt_required()
@hr_required
def ex_employee_documents_history():
    limit_raw = request.args.get("limit", 100)
    try:
        limit = int(limit_raw)
    except (TypeError, ValueError):
        limit = 100
    if limit < 1:
        limit = 1
    if limit > 500:
        limit = 500

    now = utc_now()
    shares = (
        ExEmployeeDocShare.query.filter(ExEmployeeDocShare.created_by_admin_id.in_(tenant_admin_ids()))
        .order_by(ExEmployeeDocShare.created_at.desc(), ExEmployeeDocShare.id.desc())
        .limit(limit)
        .all()
    )

    items = []
    for share in shares:
        files = sorted(share.files or [], key=lambda f: f.id)
        items.append(
            {
                "share_id": share.id,
                "recipient_email": share.recipient_email,
                "created_at": isoformat_api(share.created_at),
                "expires_at": isoformat_api(share.expires_at),
                "is_expired": bool(share.expires_at and now > share.expires_at),
                "document_count": len(files),
                "documents": [{"id": f.id, "display_name": f.display_name} for f in files],
            }
        )

    return jsonify({"success": True, "history": items}), 200


@hr.route("/probation-reviews", methods=["GET"])
@jwt_required()
@hr_required
def hr_probation_reviews_route():
    """List probation reviews (same as /api/probation/hr/reviews)."""
    from .probation_api import list_hr_probation_reviews

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    return list_hr_probation_reviews(admin, request.args.get("status"))


@hr.route("/probation-decision", methods=["POST"])
@jwt_required()
@hr_required
def hr_probation_decision_route():
    """Record HR probation decision (same as /api/probation/hr/decision)."""
    from .probation_api import apply_hr_probation_decision, _current_admin

    admin = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    return apply_hr_probation_decision(admin, request.get_json(silent=True, force=True))


@hr.route("/probation-reviews/<int:review_id>/close", methods=["POST"])
@jwt_required()
@hr_required
def close_overdue_probation_review_route(review_id):
    """Close one overdue probation review without changing employment status."""
    from .probation_api import close_overdue_probation_review

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Sign in to continue."}), 401
    request.get_json(silent=True, force=True)
    return close_overdue_probation_review(admin, review_id)


# Geo Analytics / Monitoring (Step 5) - visibility and tuning only; does not alter punch path.
from .geo_analytics_api import register_geo_analytics_routes

register_geo_analytics_routes(hr, hr_required)
