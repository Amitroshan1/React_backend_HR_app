"""
Admin panel API: dashboard stats, employee list, and employee detail.
Access restricted to users with emp_type Admin / Administrator / Administration.
"""
import json
import os
from datetime import date, datetime, timedelta
from calendar import monthrange
from math import ceil

from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt, get_jwt_identity
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from . import db
from .datetime_utils import utc_now
from .models.Admin_models import Admin
from .models.attendance import LeaveApplication, Punch, WorkFromHomeApplication
from .models.query import Query
from .models.expense import ExpenseClaimHeader, ExpenseLineItem
from .models.seperation import Resignation
from .models.news_feed import PaySlip
from .models.emp_detail_models import Employee, Asset
from sqlalchemy.orm import contains_eager

from .employee_photo import photo_url_for_admin_id, prime_photo_urls
from .query_utils import apply_search, base_collation_key, list_params, list_rows, page_slice
from .tenant_context import (
    DEFAULT_TENANT_ID,
    admin_id_in_tenant,
    admin_tenant_clause,
    current_admin,
    get_admin_in_tenant,
    get_current_tenant_id,
    require_same_tenant,
    tenant_admin_ids,
)
from .models.deployed_customer import (
    DeployedCustomer,
    PLAN_ORDER,
    PLAN_LABELS,
    STATUS_ORDER,
    STATUS_LABELS,
    normalize_plan,
    normalize_status,
    slugify_company,
    suggest_database_name,
    status_can_transition,
)
from .models.subscription import CompanySubscription
from .subscription_service import (
    SubscriptionError, catalog_payload, list_subscriptions, locked_subscription,
    new_subscription, open_subscription, price_terms, save_catalog, subscription_payload,
    update_company_subscription,
)


admin_bp = Blueprint("admin", __name__)

# emp_type values that grant Admin panel access (lowercase for comparison)
ADMIN_EMP_TYPES = {"admin", "administrator", "administration"}


def _norm(value):
    return (value or "").strip().lower()


def _admin_required(fn):
    """Decorator: org Admin, Super Admin, or department Admin (HR/Accounts/Finance Admin)."""
    from functools import wraps
    from .plan_features import can_access_admin_panel
    from .module_access import is_read_request, module_denied, override_mode

    @wraps(fn)
    def wrapper(*args, **kwargs):
        claims = get_jwt()
        if not claims:
            return jsonify({"success": False, "message": "Unauthorized"}), 401
        mode = override_mode("admin")
        if mode == "blocked":
            return module_denied("admin")
        if mode == "view":
            if is_read_request() and fn.__name__ in {"get_dashboard", "list_all_leaves", "list_all_resignations"}:
                return fn(*args, **kwargs)
            return module_denied("admin")
        if not can_access_admin_panel(claims):
            return jsonify({
                "success": False,
                "message": "Admin access required"
            }), 403
        return fn(*args, **kwargs)
    return wrapper


def _customer_registry_enabled():
    return bool(current_app.config.get("SHOW_DEPLOYMENT_GUIDE"))


def _can_manage_customer_registry(claims=None):
    """Only the application-owner Super Admin on tenant 1 can register companies / CRM."""
    from .plan_features import is_platform_super_admin

    if not _customer_registry_enabled():
        return False
    if claims is None:
        claims = get_jwt() or {}
    if not is_platform_super_admin(claims):
        return False
    raw = (os.getenv("CUSTOMER_REGISTRY_EMAILS") or os.getenv("DEPLOYMENT_GUIDE_EMAILS") or "").strip()
    if not raw:
        return True
    allowed = {e.strip().lower() for e in raw.split(",") if e.strip()}
    email = (claims.get("email") or "").strip().lower()
    return email in allowed if email else False


def _base_employee_query():
    """Enabled, non-exited employees of the caller's tenant (excludes is_active=False)."""
    return Admin.query.filter(
        admin_tenant_clause(),
        db.func.coalesce(Admin.is_exited, False) == False,
        db.func.coalesce(Admin.is_active, True) == True,
    )


def _apply_scope(q, circle, emp_type):
    """Apply optional circle and emp_type filters (use 'All' or empty to skip)."""
    if circle and _norm(circle) != "all":
        q = q.filter(func.lower(func.coalesce(Admin.circle, "")) == circle.lower())
    if emp_type and _norm(emp_type) != "all":
        q = q.filter(func.lower(func.coalesce(Admin.emp_type, "")) == emp_type.lower())
    return q


def _date_iso(d):
    return d.isoformat() if d and hasattr(d, "isoformat") else (str(d) if d else None)


def _as_date(value):
    """Normalize DB date/datetime/string to date."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _fmt_punch_time(dt):
    if not dt:
        return ""
    try:
        return dt.strftime("%H:%M")
    except Exception:
        return ""


def _punch_in_out_times(punch):
    """Resolve punch in/out from Punch aggregate or sessions."""
    if not punch:
        return "", ""
    pin = _fmt_punch_time(getattr(punch, "punch_in", None))
    pout = _fmt_punch_time(getattr(punch, "punch_out", None))
    if pin or pout:
        return pin, pout
    sessions = getattr(punch, "sessions", None) or []
    if not sessions:
        return "", ""
    clocks_in = [s.clock_in for s in sessions if getattr(s, "clock_in", None)]
    clocks_out = [s.clock_out for s in sessions if getattr(s, "clock_out", None)]
    pin = _fmt_punch_time(min(clocks_in)) if clocks_in else ""
    pout = _fmt_punch_time(max(clocks_out)) if clocks_out else ""
    return pin, pout


def _build_admin_punch_days(admin_id, range_start, range_end):
    """
    Build day rows (newest first) for punch in/out + approved leave/WFH.
    Includes every calendar day in [range_start, range_end].
    """
    from sqlalchemy.orm import joinedload

    if range_start > range_end:
        range_start, range_end = range_end, range_start

    punch_rows = (
        Punch.query.options(joinedload(Punch.sessions))
        .filter(
            Punch.admin_id == admin_id,
            Punch.punch_date >= range_start,
            Punch.punch_date <= range_end,
        )
        .all()
    )
    punch_map = {}
    for p in punch_rows:
        d = _as_date(p.punch_date)
        if d:
            punch_map[d] = p

    leave_rows = LeaveApplication.query.filter(
        LeaveApplication.admin_id == admin_id,
        LeaveApplication.status == "Approved",
        LeaveApplication.start_date <= range_end,
        LeaveApplication.end_date >= range_start,
    ).all()
    wfh_rows = WorkFromHomeApplication.query.filter(
        WorkFromHomeApplication.admin_id == admin_id,
        WorkFromHomeApplication.status == "Approved",
        WorkFromHomeApplication.start_date <= range_end,
        WorkFromHomeApplication.end_date >= range_start,
    ).all()

    rows = []
    day = range_end
    while day >= range_start:
        punch = punch_map.get(day)
        leave_match = next(
            (
                lv
                for lv in leave_rows
                if (ls := _as_date(lv.start_date))
                and (le := _as_date(lv.end_date))
                and ls <= day <= le
            ),
            None,
        )
        wfh_match = next(
            (
                w
                for w in wfh_rows
                if (ws := _as_date(w.start_date))
                and (we := _as_date(w.end_date))
                and ws <= day <= we
            ),
            None,
        )
        on_leave = leave_match is not None
        is_wfh = wfh_match is not None
        punch_in_s, punch_out_s = _punch_in_out_times(punch)
        rows.append({
            "id": punch.id if punch else f"day-{day.isoformat()}",
            "date": day.isoformat(),
            "punch_in": punch_in_s or "—",
            "punch_out": punch_out_s or "—",
            "on_leave": on_leave,
            "is_wfh": is_wfh,
            "leave_type": (leave_match.leave_type if leave_match else "") or "",
            "today_work": str(punch.today_work) if punch and punch.today_work else "",
        })
        day -= timedelta(days=1)
    return rows


# --------------------------------------------------
# GET /api/admin/dashboard – stats for Admin dashboard (optional circle, emp_type)
# --------------------------------------------------
@admin_bp.route("/dashboard", methods=["GET"])
@jwt_required()
@_admin_required
def get_dashboard():
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()

    # Total employees: filtered by circle / emp_type (current filter)
    q = _base_employee_query()
    q = _apply_scope(q, circle, emp_type)
    total_employees = q.count()
    company_total_employees = _base_employee_query().count()

    today = date.today()
    active_today = (
        Punch.query.join(Admin, Punch.admin_id == Admin.id)
        .filter(
            admin_tenant_clause(),
            Punch.punch_date == today,
            Punch.punch_in.isnot(None),
            db.func.coalesce(Admin.is_exited, False) == False,
            db.func.coalesce(Admin.is_active, True) == True,
        )
        .count()
    )

    # Leaves, queries, claims, resignations: every record of the caller's tenant
    in_tenant = tenant_admin_ids()
    total_leaves = LeaveApplication.query.filter(LeaveApplication.admin_id.in_(in_tenant)).count()
    from .query import query_visibility_filter

    visible_queries = query_visibility_filter(current_admin(), admin_oversight=True)
    total_queries = Query.query.filter(Query.admin_id.in_(in_tenant), visible_queries).count()
    total_claims = ExpenseClaimHeader.query.filter(ExpenseClaimHeader.admin_id.in_(in_tenant)).count()
    total_resignations = Resignation.query.filter(Resignation.admin_id.in_(in_tenant)).count()

    pending_leaves = LeaveApplication.query.filter(
        LeaveApplication.admin_id.in_(in_tenant),
        func.lower(func.coalesce(LeaveApplication.status, "")) == "pending",
    ).count()

    pending_queries = Query.query.filter(
        Query.admin_id.in_(in_tenant),
        visible_queries,
        func.lower(func.coalesce(Query.status, "")).in_(("new", "open", "pending")),
    ).count()

    pending_claims = (
        db.session.query(func.count(ExpenseLineItem.id))
        .join(ExpenseClaimHeader, ExpenseLineItem.claim_id == ExpenseClaimHeader.id)
        .filter(
            ExpenseClaimHeader.admin_id.in_(in_tenant),
            func.lower(func.coalesce(ExpenseLineItem.status, "")) == "pending",
        )
        .scalar()
        or 0
    )

    total_inventory_assets = 0
    open_tickets = 0
    pending_return_requests = 0
    try:
        from .itam.tenancy import it_tenant_clause
        from .models.it_models import ITAssetUnit, ITSupportTicket, ITAssetReturnRequest

        total_inventory_assets = (
            db.session.query(func.count(ITAssetUnit.id))
            .filter(it_tenant_clause(ITAssetUnit))
            .scalar()
            or 0
        )
        open_tickets = (
            db.session.query(func.count(ITSupportTicket.id))
            .filter(
                ITSupportTicket.requester_admin_id.in_(in_tenant),
                func.lower(ITSupportTicket.status) == "pending",
            )
            .scalar()
            or 0
        )
        pending_return_requests = (
            db.session.query(func.count(ITAssetReturnRequest.id))
            .filter(
                ITAssetReturnRequest.requester_admin_id.in_(in_tenant),
                func.lower(ITAssetReturnRequest.status) == "pending",
            )
            .scalar()
            or 0
        )
    except Exception:
        pass

    claims = get_jwt() or {}
    from .plan_features import can_access_it_or_inventory_panel

    return jsonify({
        "success": True,
        "total_employees": total_employees,
        "company_total_employees": company_total_employees,
        "active_today": active_today,
        "total_leaves": total_leaves,
        "total_queries": total_queries,
        "total_claims": total_claims,
        "total_resignations": total_resignations,
        "pending_leaves": pending_leaves,
        "pending_queries": pending_queries,
        "pending_claims": pending_claims,
        "it_inventory_access": can_access_it_or_inventory_panel(claims),
        "total_inventory_assets": total_inventory_assets,
        "open_tickets": open_tickets,
        "pending_return_requests": pending_return_requests,
        "can_manage_customers": _can_manage_customer_registry(claims),
        # Compatibility for dashboard clients served by an older frontend during rollout.
        "can_view_deployment_guide": _can_manage_customer_registry(claims),
    }), 200


def _claim_status_from_items(items):
    """Derive overall status from expense line items."""
    if not items:
        return "Pending"
    statuses = {str(i.status or "Pending") for i in items}
    if statuses == {"Approved"}:
        return "Approved"
    if statuses == {"Rejected"}:
        return "Rejected"
    if "Pending" in statuses:
        return "Pending"
    return "Partially Approved"


# --------------------------------------------------
# GET /api/admin/leaves – all leave applications (Admin org-wide)
# --------------------------------------------------
@admin_bp.route("/leaves", methods=["GET"])
@jwt_required()
@_admin_required
def list_all_leaves():
    from .module_access import override_mode

    view_only = override_mode("admin") == "view"
    status = (request.args.get("status") or "All").strip()
    params = list_params()
    q = LeaveApplication.query.join(Admin, LeaveApplication.admin_id == Admin.id).filter(
        admin_tenant_clause()
    )
    if status and _norm(status) != "all":
        q = q.filter(LeaveApplication.status == status)
    q = apply_search(q, _LEAVE_SEARCH, params.search)
    rows, pagination = list_rows(
        q,
        LeaveApplication,
        (LeaveApplication.created_at.desc(), LeaveApplication.id.desc()),
        params,
        (contains_eager(LeaveApplication.admin),),
        sort_ids_first=False,
    )
    items = []
    for row in rows:
        admin = row.admin
        items.append({
            "id": row.id,
            "employee_name": (admin.first_name or "").strip() if admin else "",
            "employee_email": admin.email if admin else "",
            "emp_id": admin.emp_id if admin else "",
            "circle": admin.circle if admin else None,
            "emp_type": admin.emp_type if admin else None,
            "leave_type": row.leave_type,
            "reason": "" if view_only else row.reason or "",
            "start_date": _date_iso(row.start_date),
            "end_date": _date_iso(row.end_date),
            "status": row.status,
            "deducted_days": row.deducted_days,
            "extra_days": row.extra_days,
            "created_at": _date_iso(row.created_at),
        })
    body = {"success": True, "requests": items}
    if pagination is not None:
        body["pagination"] = pagination
    return jsonify(body), 200


_LEAVE_SEARCH = (Admin.first_name, Admin.email, Admin.emp_id, Admin.circle, LeaveApplication.leave_type)


# --------------------------------------------------
# GET /api/admin/queries – all queries (Admin org-wide)
# --------------------------------------------------
@admin_bp.route("/queries", methods=["GET"])
@jwt_required()
@_admin_required
def list_all_queries():
    from .query import query_visibility_filter

    status = (request.args.get("status") or "All").strip()
    q = Query.query.join(Admin, Query.admin_id == Admin.id).filter(
        admin_tenant_clause(), query_visibility_filter(current_admin(), admin_oversight=True),
    )
    if status and _norm(status) != "all":
        q = q.filter(Query.status == status)
    rows = q.order_by(Query.created_at.desc(), Query.id.desc()).all()
    items = []
    for row in rows:
        admin = row.admin
        items.append({
            "id": row.id,
            "employee_name": (admin.first_name or "").strip() if admin else "",
            "employee_email": admin.email if admin else "",
            "emp_id": admin.emp_id if admin else "",
            "title": row.title or "",
            "department": row.department or "",
            "query_text": (row.query_text or "")[:500],
            "status": row.status or "",
            "created_at": _date_iso(row.created_at),
        })
    return jsonify({"success": True, "requests": items}), 200


# --------------------------------------------------
# GET /api/admin/queries/<query_id> – single query with replies (chat) for Admin View
# --------------------------------------------------
@admin_bp.route("/queries/<int:query_id>", methods=["GET"])
@jwt_required()
@_admin_required
def get_query_detail(query_id):
    import json as _json
    from .query import _tenant_queries, query_visibility_filter

    query_obj = _tenant_queries().filter(
        Query.id == query_id, query_visibility_filter(current_admin(), admin_oversight=True),
    ).first()
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404

    attachments = []
    if query_obj.photo:
        try:
            attachments = _json.loads(query_obj.photo)
        except (_json.JSONDecodeError, TypeError):
            attachments = []

    admin = query_obj.admin
    chat_messages = [
        {
            "text": query_obj.query_text or "",
            "user_type": "EMPLOYEE",
            "created_at": _date_iso(query_obj.created_at),
            "by": (admin.first_name or admin.email or "") if admin else "",
        }
    ]
    replies = sorted(
        query_obj.replies,
        key=lambda r: (r.created_at or date(2000, 1, 1)),
    )
    for r in replies:
        reply_admin = r.admin
        chat_messages.append({
            "text": r.reply_text or "",
            "user_type": r.user_type or "",
            "created_at": _date_iso(r.created_at),
            "by": (reply_admin.first_name or reply_admin.email or "") if reply_admin else "",
        })

    return jsonify({
        "success": True,
        "query": {
            "id": query_obj.id,
            "title": query_obj.title or "",
            "department": query_obj.department or "",
            "status": query_obj.status or "",
            "created_at": _date_iso(query_obj.created_at),
            "attachments": attachments,
        },
        "chat_messages": chat_messages,
    }), 200


# --------------------------------------------------
# GET /api/admin/claims – all expense claims (Admin org-wide)
# --------------------------------------------------
@admin_bp.route("/claims", methods=["GET"])
@jwt_required()
@_admin_required
def list_all_claims():
    status = (request.args.get("status") or "All").strip()
    rows = (
        ExpenseClaimHeader.query.filter(ExpenseClaimHeader.admin_id.in_(tenant_admin_ids()))
        .order_by(ExpenseClaimHeader.id.desc())
        .all()
    )
    items = []
    for row in rows:
        line_items = ExpenseLineItem.query.filter_by(claim_id=row.id).order_by(ExpenseLineItem.sr_no.asc()).all()
        derived_status = _claim_status_from_items(line_items)
        if status and _norm(status) != "all" and derived_status.lower() != status.lower():
            continue
        admin = row.admin
        items.append({
            "id": row.id,
            "employee_name": row.employee_name or ((admin.first_name or "").strip() if admin else ""),
            "employee_email": row.email or (admin.email if admin else ""),
            "emp_id": row.emp_id or (admin.emp_id if admin else ""),
            "circle": admin.circle if admin else None,
            "emp_type": admin.emp_type if admin else None,
            "project_name": row.project_name or "",
            "country_state": row.country_state or "",
            "travel_from_date": _date_iso(row.travel_from_date),
            "travel_to_date": _date_iso(row.travel_to_date),
            "status": derived_status,
            "line_items": [
                {
                    "id": li.id,
                    "sr_no": li.sr_no,
                    "date": _date_iso(li.date),
                    "purpose": li.purpose,
                    "amount": li.amount,
                    "currency": li.currency,
                    "status": li.status,
                }
                for li in line_items
            ],
        })
    return jsonify({"success": True, "requests": items}), 200


# --------------------------------------------------
# GET /api/admin/resignations – all resignations (Admin org-wide)
# --------------------------------------------------
@admin_bp.route("/resignations", methods=["GET"])
@jwt_required()
@_admin_required
def list_all_resignations():
    from .module_access import override_mode

    view_only = override_mode("admin") == "view"
    status = (request.args.get("status") or "All").strip()
    q = Resignation.query.join(Admin, Resignation.admin_id == Admin.id).filter(
        admin_tenant_clause()
    )
    if status and _norm(status) != "all":
        q = q.filter(Resignation.status == status)
    rows = q.order_by(Resignation.applied_on.desc(), Resignation.id.desc()).all()
    items = []
    for row in rows:
        admin = row.admin
        items.append({
            "id": row.id,
            "employee_name": (admin.first_name or "").strip() if admin else "",
            "employee_email": admin.email if admin else "",
            "emp_id": admin.emp_id if admin else "",
            "circle": admin.circle if admin else None,
            "emp_type": admin.emp_type if admin else None,
            "resignation_date": _date_iso(row.resignation_date),
            "reason": "" if view_only else row.reason or "",
            "status": row.status or "",
            "applied_on": _date_iso(row.applied_on),
        })
    return jsonify({"success": True, "requests": items}), 200


def _employee_list_row(row):
    return {
        "id": row.id,
        "emp_id": row.emp_id or "",
        "name": (row.first_name or "").strip() or row.email or "",
        "email": row.email or "",
        "designation": (row.emp_type or "").strip(),
        "circle": (row.circle or "").strip(),
        "emp_type": (row.emp_type or "").strip(),
        "mobile": (row.mobile or "").strip(),
        "doj": _date_iso(row.doj),
        "employment_status": (row.employment_status or "").strip(),
        "is_active": True if row.is_active is None else bool(row.is_active),
    }


def _with_photos(employees):
    prime_photo_urls(e["id"] for e in employees)
    for e in employees:
        photo = photo_url_for_admin_id(e["id"])
        e["photo"] = photo
        e["photo_url"] = photo
    return employees


# Employee directory screen (frontend/src/pages/Admin/Employee.jsx): keep these rules in step.
_EMPLOYMENT_STATUS_LABELS = {
    "active": "Active",
    "inactive": "Inactive",
    "on_probation": "On probation",
    "review_pending": "Review in progress",
    "awaiting_hr": "Awaiting HR decision",
    "confirmed": "Confirmed",
    "extended": "Probation extended",
    "failed": "Probation not cleared",
}
_DIRECTORY_SORTS = ("name", "emp_id", "emp_type", "circle", "doj", "status")
_DIRECTORY_SEARCH = ("name", "emp_id", "email", "mobile", "emp_type", "circle")


def _employment_status_key(e):
    if e["is_active"] is False:
        return "inactive"
    return e["employment_status"] or "active"


def _employment_status_label(key):
    if key in _EMPLOYMENT_STATUS_LABELS:
        return _EMPLOYMENT_STATUS_LABELS[key]
    text = (key or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Active"


def _employee_directory(employees):
    """
    view=directory: type / in_circle / status filters, q search and sort / dir applied here,
    plus facets (counts and choices over all employees). Paging follows API_PAGINATION_V1.
    """
    sort = (request.args.get("sort") or "name").strip()
    if sort not in _DIRECTORY_SORTS:
        return jsonify({"success": False, "message": "sort must be one of: " + ", ".join(_DIRECTORY_SORTS)}), 400
    descending = (request.args.get("dir") or "asc").strip().lower() == "desc"
    emp_type = (request.args.get("type") or "").strip() or "All"
    circle = (request.args.get("in_circle") or "").strip() or "All"
    status = (request.args.get("status") or "").strip() or "All"
    needle = (request.args.get("q") or "").strip().lower()

    type_counts = {}
    for e in employees:
        key = e["emp_type"] or "Unassigned"
        type_counts[key] = type_counts.get(key, 0) + 1
    facets = {
        "total": len(employees),
        "typeCounts": type_counts,
        "types": sorted({e["emp_type"] for e in employees if e["emp_type"]}),
        "circles": sorted({e["circle"] for e in employees if e["circle"]}),
        "statuses": sorted({_employment_status_key(e) for e in employees}),
    }

    rows = [
        e for e in employees
        if (emp_type == "All" or (e["emp_type"] or "Unassigned") == emp_type)
        and (circle == "All" or e["circle"] == circle)
        and (status == "All" or _employment_status_key(e) == status)
        and (not needle or any(needle in (e[k] or "").lower() for k in _DIRECTORY_SEARCH))
    ]

    def sort_value(e):
        if sort == "status":
            return _employment_status_label(_employment_status_key(e))
        return e[sort] or ""

    rows.sort(key=lambda e: base_collation_key(sort_value(e), numeric=True), reverse=descending)
    page, pagination = page_slice(rows, list_params())
    body = {"success": True, "count": len(rows), "employees": _with_photos(page), "facets": facets}
    if pagination is not None:
        body["pagination"] = pagination
    return jsonify(body), 200


# --------------------------------------------------
# GET /api/admin/employees – list employees (optional circle, emp_type)
# --------------------------------------------------
@admin_bp.route("/employees", methods=["GET"])
@jwt_required()
@_admin_required
def list_employees():
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()

    q = _base_employee_query()
    q = _apply_scope(q, circle, emp_type)
    rows = q.order_by(Admin.first_name.asc(), Admin.id.asc()).all()
    employees = [_employee_list_row(row) for row in rows]
    if (request.args.get("view") or "").strip() == "directory":
        return _employee_directory(employees)

    employees = _with_photos(employees)
    return jsonify({
        "success": True,
        "count": len(employees),
        "employees": employees,
    }), 200


# --------------------------------------------------
# GET /api/admin/employees/<id> – single employee detail for EmployeeDetails page
# --------------------------------------------------
@admin_bp.route("/employees/<int:admin_id>", methods=["GET"])
@jwt_required()
@_admin_required
def get_employee_detail(admin_id):
    admin = get_admin_in_tenant(admin_id)
    if not admin or admin.is_exited:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    employee_detail = Employee.query.filter_by(admin_id=admin_id).first()

    # Leaves
    leaves = LeaveApplication.query.filter_by(admin_id=admin_id).order_by(
        LeaveApplication.start_date.desc()
    ).all()
    leaves_data = [
        {
            "id": la.id,
            "type": la.leave_type,
            "status": la.status,
            "startDate": _date_iso(la.start_date),
            "endDate": _date_iso(la.end_date),
        }
        for la in leaves
    ]

    from .query import query_visibility_filter

    # Queries — latest 5 this viewer may read.
    queries = (
        Query.query.filter_by(admin_id=admin_id).filter(query_visibility_filter(current_admin(), admin_oversight=True))
        .order_by(Query.created_at.desc(), Query.id.desc())
        .limit(5)
        .all()
    )
    queries_data = [
        {
            "id": q.id,
            "title": q.title or "",
            "department": q.department or "",
            "status": q.status or "",
            "created_at": _date_iso(q.created_at) if q.created_at else None,
            "query_text": ((q.query_text or "")[:200]),
        }
        for q in queries
    ]

    # Claims (headers; status from first line item if any)
    claim_headers = ExpenseClaimHeader.query.filter_by(admin_id=admin_id).order_by(
        ExpenseClaimHeader.travel_from_date.desc()
    ).all()
    claims_data = []
    for ch in claim_headers:
        first_line = ExpenseLineItem.query.filter_by(claim_id=ch.id).first()
        status = (first_line.status if first_line else "Pending") or "Pending"
        claims_data.append({
            "id": ch.id,
            "type": "Travel",
            "status": status,
            "startDate": _date_iso(ch.travel_from_date),
            "endDate": _date_iso(ch.travel_to_date),
        })

    # Resignations
    resignations = Resignation.query.filter_by(admin_id=admin_id).order_by(
        Resignation.resignation_date.desc()
    ).all()
    resignations_data = [
        {
            "id": r.id,
            "type": "Resignation",
            "status": r.status,
            "startDate": _date_iso(r.resignation_date),
            "endDate": _date_iso(r.resignation_date),
        }
        for r in resignations
    ]

    # Punches: last 5 calendar days with punch in/out + leave/WFH flags
    today = date.today()
    punches_data = _build_admin_punch_days(admin_id, today - timedelta(days=4), today)

    # Payslips (newest uploaded/generated first)
    payslips = PaySlip.query.filter_by(admin_id=admin_id).order_by(
        PaySlip.id.desc()
    ).all()
    month_names = (
        "", "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    )
    month_name_to_num = {name.lower(): i for i, name in enumerate(month_names) if name}

    def _payslip_month_parts(raw_month):
        raw = str(raw_month or "").strip()
        if raw.isdigit():
            m = int(raw)
            if 1 <= m <= 12:
                return m, month_names[m]
            return None, raw or "—"
        key = raw.lower()
        if key in month_name_to_num:
            m = month_name_to_num[key]
            return m, month_names[m]
        # Truncated / alternate labels e.g. "Jan"
        for name, num in month_name_to_num.items():
            if name.startswith(key) or key.startswith(name[:3]):
                return num, month_names[num]
        return None, raw or "—"

    payslips_data = []
    for ps in payslips:
        try:
            y = int(ps.year) if ps.year and str(ps.year).strip().isdigit() else None
        except (TypeError, ValueError):
            y = None
        m_num, m_label = _payslip_month_parts(ps.month)
        period_date = None
        if y and m_num:
            try:
                period_date = date(y, m_num, 1).isoformat()
            except ValueError:
                period_date = None
        payslips_data.append({
            "id": ps.id,
            "month": m_label,
            "month_num": m_num,
            "year": str(ps.year or "").strip() or "—",
            "date": period_date,
            "file_path": ps.file_path or "",
        })

    # Assets — all currently assigned IT inventory + legacy HR assets
    assets_data = []
    try:
        from .it import _serialize_emp_assets
        for row in _serialize_emp_assets(admin):
            assets_data.append({
                "id": row.get("id"),
                "name": row.get("name") or "—",
                "category": row.get("category") or "—",
                "status": row.get("status") or "Assigned",
                "assignedDate": row.get("assignedDate"),
                "serialNumber": row.get("serialNumber") or "",
                "assetTag": row.get("assetTag") or row.get("assetId") or "",
                "quantity": row.get("quantity"),
            })
    except Exception:
        assets_data = []

    legacy_assets = Asset.query.filter_by(admin_id=admin_id).all()
    for a in legacy_assets:
        assets_data.append({
            "id": f"hr-{a.id}",
            "name": a.name or "—",
            "category": "HR Asset",
            "status": "Returned" if a.return_date else "Assigned",
            "assignedDate": _date_iso(a.issue_date),
            "serialNumber": "",
            "assetTag": "",
            "quantity": None,
            "returnDate": _date_iso(a.return_date),
            "remark": a.remark or "",
        })

    # Profile fields for UI (match frontend expectations: id, name, email, designation, phone, gender, dob, address, photo)
    name = (admin.first_name or "").strip() or admin.email or ""
    emp = employee_detail
    return jsonify({
        "success": True,
        "employee": {
            "id": admin.id,
            "emp_id": admin.emp_id or "",
            "name": name,
            "email": admin.email or "",
            "designation": (admin.emp_type or "").strip(),
            "circle": (admin.circle or "").strip(),
            "phone": (admin.mobile or (emp.mobile if emp else "") or ""),
            "gender": (emp.gender if emp else "") or "",
            "dob": _date_iso(emp.dob) if emp and emp.dob else "",
            "address": (emp.present_address_line1 if emp else "") or (emp.permanent_address_line1 if emp else "") or "",
            "photo": photo_url_for_admin_id(admin_id),
            "photo_url": photo_url_for_admin_id(admin_id),
            "leaves": leaves_data,
            "queries": queries_data,
            "claims": claims_data,
            "resignations": resignations_data,
            "punches": punches_data,
            "payslips": payslips_data,
            "assets": assets_data,
        },
    }), 200


# --------------------------------------------------
# GET /api/admin/employees/<id>/punches – month (or last N days) punch ledger
# --------------------------------------------------
@admin_bp.route("/employees/<int:admin_id>/punches", methods=["GET"])
@jwt_required()
@_admin_required
def get_employee_punches(admin_id):
    admin = get_admin_in_tenant(admin_id)
    if not admin or admin.is_exited:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    today = date.today()
    days_arg = (request.args.get("days") or "").strip()
    month_arg = (request.args.get("month") or "").strip()
    year_arg = (request.args.get("year") or "").strip()

    if days_arg:
        try:
            n = max(1, min(31, int(days_arg)))
        except ValueError:
            n = 5
        range_end = today
        range_start = today - timedelta(days=n - 1)
        month = range_end.month
        year = range_end.year
    else:
        try:
            month = int(month_arg) if month_arg else today.month
            year = int(year_arg) if year_arg else today.year
        except ValueError:
            return jsonify({"success": False, "message": "Invalid month or year"}), 400
        if month < 1 or month > 12 or year < 2000 or year > 2100:
            return jsonify({"success": False, "message": "Invalid month or year"}), 400
        range_start = date(year, month, 1)
        range_end = date(year, month, monthrange(year, month)[1])

    rows = _build_admin_punch_days(admin_id, range_start, range_end)
    name = (admin.first_name or "").strip() or admin.email or ""
    return jsonify({
        "success": True,
        "employee": {
            "id": admin.id,
            "emp_id": admin.emp_id or "",
            "name": name,
        },
        "month": month,
        "year": year,
        "from_date": range_start.isoformat(),
        "to_date": range_end.isoformat(),
        "punches": rows,
    }), 200


# --------------------------------------------------
# Customer registry access (vendor master instance only)
# --------------------------------------------------
@admin_bp.route("/deployment-guide/access", methods=["GET"])
@admin_bp.route("/customers/access", methods=["GET"])
@jwt_required()
@_admin_required
def customer_registry_access():
    return jsonify({
        "success": True,
        "can_manage_customers": _can_manage_customer_registry(),
        "can_view_deployment_guide": _can_manage_customer_registry(),
    }), 200


def _customers_access_denied():
    return jsonify({
        "success": False,
        "message": "Customer registry is not available on this instance",
    }), 403


@admin_bp.route("/mailboxes", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def company_mailboxes():
    """The signed-in admin's own company mailboxes. Other companies are not addressable."""
    from .models.tenant import Tenant

    tenant = db.session.get(Tenant, get_current_tenant_id())
    if tenant is None:
        return jsonify({"success": False, "message": "Company not found"}), 404
    from .company_mailbox import display_mailboxes, mailbox_columns_for_plan

    allowed = mailbox_columns_for_plan(tenant.plan)
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        mailboxes, mailbox_error = _parse_tenant_mailboxes(data, plan=tenant.plan, restrict_to_plan=True)
        if mailbox_error:
            return jsonify({"success": False, "message": mailbox_error}), 400
        for column, value in mailboxes.items():
            setattr(tenant, column, value)
        db.session.commit()
    return jsonify({
        "success": True,
        "company": tenant.name,
        "plan": (tenant.plan or "essential").lower(),
        "allowed": allowed,
        "uses_env_fallback": tenant.id == DEFAULT_TENANT_ID,
        "mailboxes": display_mailboxes(tenant),
    }), 200


@admin_bp.route("/document-branding", methods=["GET", "PUT"], defaults={"preview": False})
@admin_bp.route("/document-branding/preview", methods=["POST"], defaults={"preview": True})
@jwt_required()
@_admin_required
def company_document_branding(preview):
    from .document_branding import (
        MAX_IMAGE_BYTES, BrandingVersionConflict, get_branding_settings, preview_branding, publish_branding,
    )
    from .models.tenant import Tenant
    from .plan_features import is_org_admin
    from .tenant_context import tenant_id_for_admin

    actor = current_admin()
    if not actor or not is_org_admin({**get_jwt(), "emp_type": actor.emp_type}):
        return jsonify(success=False, message="Company Admin access is required."), 403
    tenant = db.session.get(Tenant, tenant_id_for_admin(actor))
    if not tenant:
        return jsonify(success=False, message="Company not found."), 404
    if request.method == "GET":
        return jsonify(success=True, branding=get_branding_settings(tenant))
    if request.content_length and request.content_length > MAX_IMAGE_BYTES * 2 + 32_768:
        return jsonify(success=False, message="Each branding image must be 2 MB or smaller."), 413
    try:
        changes = json.loads(request.form.get("settings", "null"))
        if preview:
            from flask import send_file

            pdf = preview_branding(tenant, changes, request.files, request.form.get("kind", "payslip"))
            response = send_file(pdf, mimetype="application/pdf", download_name="branding-preview.pdf")
            response.headers["Cache-Control"] = "private, no-store"
            return response
        return jsonify(success=True, branding=publish_branding(tenant, actor, changes, request.files))
    except BrandingVersionConflict as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 409
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400


@admin_bp.route("/module-access", methods=["GET"], defaults={"employee_id": None})
@admin_bp.route("/module-access/assigned", methods=["GET"], defaults={"employee_id": None, "assigned": True})
@admin_bp.route("/module-access/<int:employee_id>", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def company_module_access(employee_id, assigned=False):
    from sqlalchemy import case, or_

    from .module_access import MODULES, AccessVersionConflict, describe_access, has_company_admin_access, is_protected_admin, save_access
    from .models.company_setting import EmployeeModuleAccess
    from .tenant_context import tenant_admin_query, tenant_id_for_admin

    actor = current_admin()
    if not has_company_admin_access(actor):
        return jsonify(success=False, message="Company Admin access is required."), 403
    tenant_id = tenant_id_for_admin(actor)
    employees = tenant_admin_query(tenant_id)

    def summary(employee):
        return {"id": employee.id, "name": (employee.first_name or "").strip() or employee.email or "",
                "emp_id": employee.emp_id, "department": employee.emp_type, "email": employee.email}

    if assigned:
        after_id = request.args.get("after_id", default=0, type=int)
        page_size = 25
        rows = employees.join(EmployeeModuleAccess, EmployeeModuleAccess.admin_id == Admin.id).add_entity(
            EmployeeModuleAccess,
        ).filter(
            EmployeeModuleAccess.tenant_id == tenant_id,
            EmployeeModuleAccess.admin_id > after_id,
            or_(*(EmployeeModuleAccess.overrides[key]["mode"].as_string().in_(("view", "manage", "blocked"))
                  for key in MODULES)),
        ).order_by(EmployeeModuleAccess.admin_id).limit(page_size + 1).all()
        assignments = []
        for employee, policy in rows[:page_size]:
            access = describe_access(employee, access_row=policy)
            modules = {key: value for key, value in access["modules"].items() if value["mode"] != "default"}
            if modules:
                assignments.append({"employee": summary(employee), "version": access["version"], "modules": modules})
        next_after_id = rows[page_size - 1][0].id if len(rows) > page_size else None
        return jsonify(success=True, assignments=assignments, next_after_id=next_after_id)

    if employee_id is None:
        search = (request.args.get("q") or "").strip()[:100]
        if len(search) < 2:
            return jsonify(success=True, employees=[], has_more=False)
        fields = (Admin.first_name, Admin.user_name, Admin.emp_id, Admin.email)
        matches = employees.filter(or_(*(field.icontains(search, autoescape=True) for field in fields)))
        exact = or_(*(func.lower(field) == search.lower() for field in fields))
        page_size = 20
        rows = matches.order_by(case((exact, 0), else_=1), Admin.first_name, Admin.id).limit(page_size + 1).all()
        return jsonify(success=True, employees=[summary(row) for row in rows[:page_size]], has_more=len(rows) > page_size)
    target = employees.filter(Admin.id == employee_id).first()
    if target is None:
        return jsonify(success=False, message="Employee not found."), 404
    try:
        access = (save_access(actor, target, request.get_json(silent=True)) if request.method == "PUT"
                  else describe_access(target, history=True))
    except AccessVersionConflict as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 409
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400
    return jsonify(success=True, employee=summary(target), **access)


@admin_bp.route("/notice-settings", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def company_notice_settings():
    from .cache import active_master_names
    from .notice_settings import circle_employee_counts, load_notice_settings, save_notice_settings

    tid = get_current_tenant_id()
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        admin = current_admin()
        try:
            saved = save_notice_settings(data, tid, admin_id=admin.id if admin else None)
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400
        return jsonify({
            "success": True,
            "notice": saved,
            "circles": active_master_names(tid, "circle"),
            "circle_counts": circle_employee_counts(tid),
        }), 200
    return jsonify({
        "success": True,
        "notice": load_notice_settings(tid),
        "circles": active_master_names(tid, "circle"),
        "circle_counts": circle_employee_counts(tid),
    }), 200


@admin_bp.route("/work-schedule", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def company_work_schedule():
    from sqlalchemy.exc import SQLAlchemyError
    from .module_access import has_company_admin_access
    from .work_schedule import describe_schedule, prepare_schedule

    actor = current_admin()
    if not has_company_admin_access(actor):
        return jsonify(success=False, message="Company Admin access is required."), 403
    tenant_id = get_current_tenant_id()
    try:
        if request.method == "GET":
            return jsonify(success=True, **describe_schedule(tenant_id))
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(success=False, message="Provide the department schedule."), 400
        preview_only = data.get("preview") is True
        preview = prepare_schedule(tenant_id, data, saving=not preview_only, actor_id=actor.id)
        return jsonify(success=True, **describe_schedule(tenant_id), preview=preview)
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Work Schedule database request failed for tenant %s", tenant_id)
        return jsonify(success=False, message="Work Schedule could not verify company or payroll records. Try again or contact support."), 503


@admin_bp.route("/approval-settings", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def approval_settings_api():
    """Per-company switches for which HR actions wait for Admin approval."""
    from .approval_settings import load_approval_settings, save_approval_settings, settings_payload
    from .models.Admin_models import AuditLog

    tid = get_current_tenant_id()
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        updates = data.get("settings") if isinstance(data.get("settings"), dict) else data
        before = load_approval_settings(tid)
        try:
            actor_id = int(get_jwt_identity())
        except (TypeError, ValueError):
            actor_id = None
        after = save_approval_settings(updates, tid, admin_id=actor_id)
        changed = [k for k in after if before.get(k) != after.get(k)]
        if changed:
            admin = current_admin()
            db.session.add(AuditLog(
                action=f"APPROVAL_SETTINGS|{','.join(changed)}"[:100],
                performed_by=getattr(admin, "email", None) or str(get_jwt_identity()),
                target_email=f"tenant:{tid}",
            ))
            db.session.commit()
        return jsonify({"success": True, **settings_payload(tid)}), 200
    return jsonify({"success": True, **settings_payload(tid)}), 200


def _parse_plan(value):
    return normalize_plan(value)


def _parse_status(value):
    return normalize_status(value)


def _parse_date(value):
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _unique_slug(desired: str, *, exclude_id=None, tenant_id=None) -> str:
    """Ensure slug is unique on vendor master; append -2, -3, … if needed."""
    from .models.tenant import Tenant

    base = slugify_company(desired) if desired else "company"
    # Prefer underscore slug already from slugify; keep as-is.
    candidate = base[:64]
    n = 2
    while True:
        q = DeployedCustomer.query.filter_by(slug=candidate)
        if exclude_id is not None:
            q = q.filter(DeployedCustomer.id != exclude_id)
        tenants = Tenant.query.filter_by(slug=candidate)
        if tenant_id is not None:
            tenants = tenants.filter(Tenant.id != tenant_id)
        if q.first() is None and tenants.first() is None:
            return candidate
        suffix = f"_{n}"
        candidate = f"{base[: max(1, 64 - len(suffix))]}{suffix}"
        n += 1


def _silo_provision_legacy_enabled():
    """DB-per-company provision is retired; only with SILO_PROVISION_LEGACY=1."""
    return bool(current_app.config.get("SILO_PROVISION_LEGACY"))


def _unique_tenant_slug(desired: str, *, exclude_id=None) -> str:
    from .models.tenant import Tenant, slugify_tenant

    base = slugify_tenant(desired) if desired else "company"
    candidate = base[:64]
    n = 2
    while True:
        q = Tenant.query.filter_by(slug=candidate)
        if exclude_id is not None:
            q = q.filter(Tenant.id != exclude_id)
        if q.first() is None:
            return candidate
        suffix = f"_{n}"
        candidate = f"{base[: max(1, 64 - len(suffix))]}{suffix}"
        n += 1


def _sync_tenant_from_customer(row, *, create=False, update_country=False, tenant=None):
    """
    Bridge: DeployedCustomer create/update → Tenant (shared-DB source of truth).
    Returns the Tenant row (created or updated).
    """
    from .models.tenant import Tenant, normalize_tenant_plan, normalize_tenant_status
    from .datetime_utils import utc_now

    slug = (row.slug or "").strip() or _unique_tenant_slug(row.company_name)
    plan = normalize_tenant_plan(row.plan) or "essential"
    status = normalize_tenant_status(row.status) or "active"

    if tenant is None:
        tenant = Tenant.query.filter_by(slug=slug).first()
    if tenant is None and not create:
        # Match by name if slug drifted
        tenant = Tenant.query.filter_by(name=row.company_name).first()

    if tenant is None:
        # Avoid colliding with seeded default slug
        if slug == "default" and Tenant.query.get(1) is not None:
            slug = _unique_tenant_slug(row.company_name or "company")
        tenant = Tenant(
            name=row.company_name,
            slug=slug,
            plan=plan,
            status=status,
            contact_email=row.contact_email,
            country=row.country,
            notes=row.notes,
        )
        db.session.add(tenant)
    else:
        tenant.name = row.company_name or tenant.name
        if row.slug and row.slug != tenant.slug:
            tenant.slug = row.slug
        tenant.plan = plan
        from .cache import NS_PLAN, bump

        bump(NS_PLAN, tenant.id)
        tenant.status = status
        if row.contact_email is not None:
            tenant.contact_email = row.contact_email
        if update_country:
            tenant.country = row.country
        if row.notes is not None:
            tenant.notes = row.notes
        tenant.updated_at = utc_now()
    return tenant


def _parse_tenant_mailboxes(data, plan=None, restrict_to_plan=False):
    """Mailbox columns present in the payload as {column: value or None}."""
    from .company_mailbox import mailbox_columns_for_plan
    from .models.tenant import TENANT_MAILBOX_COLUMNS

    allowed = set(mailbox_columns_for_plan(plan)) if restrict_to_plan else set(TENANT_MAILBOX_COLUMNS)
    out = {}
    for column in TENANT_MAILBOX_COLUMNS:
        if column not in data or column not in allowed:
            continue
        value = (data.get(column) or "").strip().lower() or None
        if value and ("@" not in value or len(value) > 200):
            return None, f"Invalid {column.replace('_', ' ')}"
        out[column] = value
    return out, None


FIRST_TENANT_ADMIN_EMP_ID = "ADM0001"


def _seed_tenant_admin(tenant, *, email, first_name, mobile, performed_by):
    """First company Admin of a newly registered tenant (logs in with email OTP)."""
    from .models.Admin_models import AuditLog
    from .models.attendance import LeaveBalance

    admin = Admin(
        tenant_id=tenant.id,
        email=email,
        first_name=first_name or "Company Admin",
        mobile=mobile,
        emp_id=FIRST_TENANT_ADMIN_EMP_ID,
        emp_type="Admin",
        doj=date.today(),
        is_active=True,
        is_exited=False,
    )
    db.session.add(admin)
    db.session.flush()
    db.session.add(LeaveBalance(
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
    ))
    db.session.add(AuditLog(
        action="CREATE_TENANT_ADMIN",
        performed_by=performed_by,
        target_email=email,
    ))
    return admin


def _registry_meta():
    plans = [{"id": k, "label": v, "notes": ""} for k, v in PLAN_LABELS.items()]
    statuses = [{"id": s, "label": STATUS_LABELS[s]} for s in STATUS_ORDER]
    return plans, statuses


@admin_bp.route("/subscription-catalog", methods=["GET", "PUT"])
@jwt_required()
@_admin_required
def platform_subscription_catalog():
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    if request.method == "GET":
        return jsonify(success=True, catalog=catalog_payload())
    try:
        catalog = save_catalog(request.get_json(silent=True))
        db.session.commit()
    except SubscriptionError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), exc.status
    except IntegrityError:
        db.session.rollback()
        return jsonify(success=False, message="The catalog changed. Reload before saving."), 409
    return jsonify(success=True, catalog=catalog)


# --------------------------------------------------
# Deployed customers (vendor master) — shared-DB SaaS bridge
# --------------------------------------------------
@admin_bp.route("/customers", methods=["GET"])
@jwt_required()
@_admin_required
def list_deployed_customers():
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    rows = (
        DeployedCustomer.query.order_by(
            DeployedCustomer.company_name.asc()
        ).all()
    )
    from .datetime_utils import isoformat_api
    from .models.tenant import Tenant
    from .models.tenant_kyb import TenantKybInvite

    tenants = {t.slug: t for t in Tenant.query.all() if t.slug}
    subscriptions, seat_counts = list_subscriptions()
    latest_invite = {}
    for invite in TenantKybInvite.query.order_by(TenantKybInvite.id.desc()).all():
        if invite.tenant_id not in latest_invite:
            latest_invite[invite.tenant_id] = invite
    plans, statuses = _registry_meta()
    counts = {s: 0 for s in STATUS_ORDER}
    kyc_counts = {}
    customers = []
    pack_statuses = {"submitted", "needs_fix", "verified"}
    for r in rows:
        key = normalize_status(r.status) or "provisioning"
        counts[key] = counts.get(key, 0) + 1
        payload = r.to_dict()
        tenant = tenants.get(r.slug)
        kyc = (tenant.kyc_status or "not_required") if tenant else "not_required"
        payload["kyc_status"] = kyc
        payload["tenant_id"] = tenant.id if tenant else None
        if tenant:
            payload["subscription"] = subscription_payload(
                subscriptions.get(tenant.id), key, seat_counts.get(tenant.id, 0)
            )
        invite = latest_invite.get(tenant.id) if tenant else None
        payload["kyb_revision"] = invite.revision if invite else None
        payload["kyb_submitted_at"] = isoformat_api(invite.submitted_at) if invite else None
        payload["kyb_reviewed_at"] = isoformat_api(invite.reviewed_at) if invite else None
        payload["kyb_invite_status"] = invite.status if invite else None
        payload["kyb_has_pack"] = kyc in pack_statuses
        kyc_counts[payload["kyc_status"]] = kyc_counts.get(payload["kyc_status"], 0) + 1
        customers.append(payload)
    return jsonify({
        "success": True,
        "customers": customers,
        "plans": plans,
        "statuses": statuses,
        "counts": counts,
        "kyc_counts": kyc_counts,
        "phase": 1,
        "phase_label": "Shared-DB SaaS — register company (creates tenant row)",
        "architecture": "shared_db",
        "silo_provision_legacy": _silo_provision_legacy_enabled(),
    }), 200


@admin_bp.route("/customers", methods=["POST"])
@jwt_required()
@_admin_required
def create_deployed_customer():
    """
    Platform admin: register company + plan.
    Creates a Tenant row in the shared DB (primary path). DeployedCustomer is a UI bridge.
    """
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(success=False, message="Enter company registration details."), 400
    company_name = (data.get("company_name") or "").strip()
    if not company_name:
        return jsonify({"success": False, "message": "Company name is required"}), 400
    if len(company_name) > 200:
        return jsonify({"success": False, "message": "Company name is too long"}), 400

    plan = _parse_plan(data.get("plan"))
    if not plan:
        return jsonify({
            "success": False,
            "message": "Plan must be basic, essential, or enterprise",
        }), 400

    def _truthy(value):
        if value is True or value is False:
            return value
        return str(value or "").strip().lower() in ("1", "true", "yes", "on")

    send_kyb_invite = _truthy(data.get("send_kyb_invite"))
    skip_kyb = _truthy(data.get("skip_kyb"))
    if send_kyb_invite and skip_kyb:
        return jsonify({
            "success": False,
            "message": "Choose either Send onboarding link or Skip KYB, not both",
        }), 400

    kyb_email = (data.get("kyb_email") or data.get("contact_email") or data.get("admin_email") or "").strip().lower()
    if send_kyb_invite and (not kyb_email or "@" not in kyb_email or len(kyb_email) > 200):
        return jsonify({
            "success": False,
            "message": "Onboarding email is required to send the verification link",
        }), 400

    status_raw = data.get("status")
    if send_kyb_invite:
        status = "provisioning"
    elif status_raw is None or str(status_raw).strip() == "":
        # Shared-DB: no silo DB to wait for — default active
        status = "active"
    else:
        status = _parse_status(status_raw)
        if not status:
            return jsonify({
                "success": False,
                "message": (
                    "Status must be provisioning, active, suspended, or cancelled"
                ),
            }), 400

    slug_in = (data.get("slug") or "").strip().lower()
    slug = _unique_slug(slug_in or company_name)

    db_name = (data.get("database_name") or "").strip() or None
    # Shared-DB: database_name is informational only (legacy field)
    if not db_name and _silo_provision_legacy_enabled():
        db_name = suggest_database_name(company_name, slug=slug)

    admin_email = (data.get("admin_email") or "").strip().lower() or None
    admin_name = (data.get("admin_name") or "").strip()[:150] or None
    admin_mobile = (data.get("admin_mobile") or "").strip().replace(" ", "")[:15] or None
    if (admin_name or admin_mobile) and not admin_email:
        return jsonify({"success": False, "message": "Admin email is required to create the company admin"}), 400
    if admin_email and ("@" not in admin_email or len(admin_email) > 120):
        return jsonify({"success": False, "message": "Invalid admin email"}), 400

    contact = (data.get("contact_email") or "").strip().lower() or admin_email
    if contact and "@" not in contact:
        return jsonify({"success": False, "message": "Invalid contact email"}), 400
    country = (data.get("country") or "").strip()
    if len(country) > 100:
        return jsonify({"success": False, "message": "Country must be 100 characters or fewer"}), 400

    try:
        subscription = new_subscription(plan, data, country, status)
    except SubscriptionError as exc:
        return jsonify(success=False, message=str(exc)), exc.status
    if subscription is not None:
        if not admin_email:
            return jsonify(success=False, message="The initial company Admin is required for a subscription."), 400
        if not country:
            return jsonify(success=False, message="Select the company country before setting subscription terms."), 400

    row = DeployedCustomer(
        company_name=company_name,
        slug=slug,
        plan=plan,
        app_url=(data.get("app_url") or "").strip() or None,
        database_name=db_name,
        contact_email=contact,
        country=country or None,
        notes=(data.get("notes") or "").strip() or None,
        status=status,
        go_live_date=_parse_date(data.get("go_live_date")),
    )
    db.session.add(row)
    db.session.flush()
    tenant = _sync_tenant_from_customer(row, create=True, update_country=True)
    tenant_admin = None
    if admin_email:
        db.session.flush()
        tenant_admin = _seed_tenant_admin(
            tenant,
            email=admin_email,
            first_name=admin_name,
            mobile=admin_mobile,
            performed_by=(get_jwt() or {}).get("email") or "platform",
        )
    if subscription is not None:
        db.session.flush()
        subscription.tenant_id = tenant.id
        subscription.setup_admin_id = tenant_admin.id if tenant_admin else None
        db.session.add(subscription)
    kyb_raw = None
    kyb_invite = None
    kyb_email_sent = False
    kyb_email_error = ""
    if skip_kyb:
        tenant.kyc_status = "skipped"
    elif send_kyb_invite:
        from .tenant_kyb_service import issue_kyb_invite, kyb_link

        actor_id = None
        try:
            actor_id = int(get_jwt_identity())
        except (TypeError, ValueError):
            actor_id = None
        kyb_invite, kyb_raw = issue_kyb_invite(
            tenant=tenant, to_email=kyb_email, actor_id=actor_id
        )
        tenant.status = "provisioning"
        row.status = "provisioning"
    db.session.commit()
    if kyb_raw:
        from .email import send_company_kyb_invite_email

        kyb_email_sent, kyb_email_error = send_company_kyb_invite_email(
            to_email=kyb_email,
            company_name=company_name,
            raw_token=kyb_raw,
            **({"valid_days": subscription.setup_days} if subscription else {}),
        )
        if not kyb_email_sent:
            current_app.logger.error(
                "KYB invite not emailed for tenant %s to %s: %s",
                tenant.id,
                kyb_email,
                kyb_email_error,
            )
    payload = row.to_dict()
    payload["tenant_id"] = tenant.id
    payload["subscription"] = subscription_payload(subscription, row.status)
    body = {
        "success": True,
        "message": (
            "Company registered with its first admin (tenant created in shared database)"
            if tenant_admin
            else "Company registered (tenant created in shared database)"
        ),
        "customer": payload,
        "tenant": tenant.to_dict(),
    }
    if tenant_admin:
        body["tenant_admin"] = {
            "id": tenant_admin.id,
            "email": tenant_admin.email,
            "emp_id": tenant_admin.emp_id,
            "first_name": tenant_admin.first_name,
            "emp_type": tenant_admin.emp_type,
        }
    if send_kyb_invite and kyb_invite is not None:
        from .tenant_kyb_service import kyb_link

        body["kyb"] = {
            "status": "invite_sent",
            "email": kyb_email,
            "email_sent": bool(kyb_email_sent),
            "email_error": kyb_email_error or "",
            "invite_url": kyb_link(kyb_raw) if kyb_raw else "",
            "expires_at": kyb_invite.expires_at.isoformat() if kyb_invite.expires_at else None,
        }
        if not kyb_email_sent:
            body["message"] = (
                (body["message"] or "Company registered")
                + ". Verification email could not be sent — copy the onboarding link from this response."
            )
    elif skip_kyb:
        body["kyb"] = {"status": "skipped"}
    return jsonify(body), 201


@admin_bp.route("/customers/<int:customer_id>", methods=["GET"])
@jwt_required()
@_admin_required
def get_deployed_customer(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .models.tenant import Tenant

    tenant = Tenant.query.filter_by(slug=row.slug).first() if row.slug else None
    if tenant is None and (row.company_name or "").strip():
        tenant = Tenant.query.filter_by(name=row.company_name.strip()).first()
    plans, statuses = _registry_meta()
    customer = row.to_dict()
    if tenant:
        customer["kyc_status"] = tenant.kyc_status or "not_required"
        customer["tenant_id"] = tenant.id
        customer["subscription"] = subscription_payload(
            db.session.get(CompanySubscription, tenant.id), row.status
        )
    kyb = None
    if tenant:
        from .tenant_kyb_service import kyb_review_payload

        kyb = kyb_review_payload(tenant)
        kyb.pop("success", None)
    return jsonify({
        "success": True,
        "customer": customer,
        "tenant": tenant.to_dict() if tenant else None,
        "kyb": kyb,
        "plans": plans,
        "statuses": statuses,
        "silo_provision_legacy": _silo_provision_legacy_enabled(),
    }), 200


@admin_bp.route("/customers/<int:customer_id>/kyb-invite", methods=["POST"])
@jwt_required()
@_admin_required
def resend_customer_kyb_invite(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .models.tenant import Tenant
    from .tenant_kyb_service import KybError, issue_kyb_invite, kyb_link
    from .email import send_company_kyb_changes_email, send_company_kyb_invite_email

    tenant = Tenant.query.filter_by(slug=row.slug).first()
    if tenant is None:
        return jsonify({"success": False, "message": "Tenant not found"}), 404
    if (tenant.kyc_status or "").lower() == "verified":
        return jsonify({"success": False, "message": "KYB is already verified"}), 409
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or ("kyb_email" in data and not isinstance(data["kyb_email"], str)):
        return jsonify(success=False, message="Enter a valid onboarding email."), 400
    actor_id = None
    try:
        actor_id = int(get_jwt_identity())
    except (TypeError, ValueError):
        actor_id = None
    try:
        invite, raw = issue_kyb_invite(tenant=tenant, to_email=data.get("kyb_email"), actor_id=actor_id, resend=True)
    except KybError as exc:
        db.session.rollback()
        return jsonify(success=False, message=exc.message), exc.status_code
    tenant.status = "provisioning"
    row.status = "provisioning"
    db.session.commit()
    if invite.status == "needs_fix":
        sent, err = send_company_kyb_changes_email(
            to_email=invite.sent_to_email, company_name=tenant.name, raw_token=raw, note=invite.review_note,
        )
    else:
        sent, err = send_company_kyb_invite_email(
            to_email=invite.sent_to_email, company_name=tenant.name, raw_token=raw,
            **({"valid_days": max(1, ceil((invite.expires_at - utc_now()).total_seconds() / 86400))}
               if db.session.get(CompanySubscription, tenant.id) else {}),
        )
    return jsonify({
        "success": True,
        "kyb": {
            "status": invite.status,
            "email": invite.sent_to_email,
            "email_sent": bool(sent),
            "email_error": err or "",
            "invite_url": kyb_link(raw),
        },
        "tenant": tenant.to_dict(),
    }), 200


def _customer_tenant_or_404(row):
    from .models.tenant import Tenant
    from .tenant_kyb_service import KybError

    tenant = Tenant.query.filter_by(slug=row.slug).first() if row.slug else None
    if tenant is None:
        raise KybError("Tenant not found", status_code=404)
    return tenant


@admin_bp.route("/customers/<int:customer_id>/kyb", methods=["GET"])
@jwt_required()
@_admin_required
def get_customer_kyb(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .tenant_kyb_service import KybError, kyb_review_payload

    try:
        tenant = _customer_tenant_or_404(row)
        payload = kyb_review_payload(tenant)
        payload["customer"] = row.to_dict()
        payload["customer"]["kyc_status"] = tenant.kyc_status or "not_required"
        payload["customer"]["tenant_id"] = tenant.id
        return jsonify(payload), 200
    except KybError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status_code


@admin_bp.route("/customers/<int:customer_id>/kyb/approve", methods=["POST"])
@jwt_required()
@_admin_required
def approve_customer_kyb(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .tenant_kyb_service import KybError, approve_kyb

    try:
        actor_id = None
        try:
            actor_id = int(get_jwt_identity())
        except (TypeError, ValueError):
            actor_id = None
        tenant = _customer_tenant_or_404(row)
        payload = approve_kyb(tenant=tenant, actor_id=actor_id)
        payload["customer"] = row.to_dict()
        return jsonify(payload), 200
    except KybError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status_code


@admin_bp.route("/customers/<int:customer_id>/kyb/request-changes", methods=["POST"])
@jwt_required()
@_admin_required
def request_customer_kyb_changes(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .tenant_kyb_service import KybError, request_kyb_changes

    data = request.get_json(silent=True) or {}
    try:
        actor_id = None
        try:
            actor_id = int(get_jwt_identity())
        except (TypeError, ValueError):
            actor_id = None
        tenant = _customer_tenant_or_404(row)
        payload, _raw = request_kyb_changes(
            tenant=tenant, note=data.get("note") or "", actor_id=actor_id
        )
        payload["customer"] = row.to_dict()
        return jsonify(payload), 200
    except KybError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status_code


@admin_bp.route("/customers/<int:customer_id>/kyb/documents/<int:doc_id>", methods=["GET"])
@jwt_required()
@_admin_required
def download_customer_kyb_document(customer_id, doc_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from flask import send_file
    from .tenant_kyb_service import KybError, kyb_document_abs_path, kyb_document_for_admin

    try:
        tenant = _customer_tenant_or_404(row)
        doc = kyb_document_for_admin(tenant=tenant, doc_id=doc_id)
        path = kyb_document_abs_path(doc)
        return send_file(
            path,
            as_attachment=True,
            download_name=doc.original_filename or f"{doc.doc_type}.bin",
            mimetype=doc.content_type or "application/octet-stream",
        )
    except KybError as exc:
        return jsonify({"success": False, "message": exc.message}), exc.status_code


@admin_bp.route("/customers/<int:customer_id>", methods=["PATCH"])
@jwt_required()
@_admin_required
def update_deployed_customer(customer_id):
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(success=False, message="Enter company changes."), 400
    from .models.tenant import Tenant

    bound_tenant = Tenant.query.filter_by(slug=row.slug).first() if row.slug else None
    if bound_tenant is None and row.company_name:
        bound_tenant = Tenant.query.filter_by(name=row.company_name).first()
    if bound_tenant is not None and bound_tenant.id == DEFAULT_TENANT_ID:
        return jsonify(success=False, message="The platform workspace cannot be managed as a customer."), 409
    subscription = locked_subscription(db.session, bound_tenant.id) if bound_tenant else None
    if subscription is not None:
        db.session.refresh(row, with_for_update=True)
        db.session.refresh(bound_tenant, with_for_update=True)
    previous_status = row.status
    previous_plan = row.plan

    if "plan" in data:
        new_plan = _parse_plan(data.get("plan"))
        if not new_plan:
            return jsonify({
                "success": False,
                "message": "Invalid plan",
            }), 400
        current = (row.plan or "basic").lower()
        if current not in PLAN_ORDER:
            current = "basic"
        # Allow same plan; upgrades only for higher tiers (no silent downgrade).
        if new_plan not in row.upgrade_options() and new_plan != current:
            return jsonify({
                "success": False,
                "message": "Can only upgrade to a higher plan or keep the current plan",
            }), 400
        row.plan = new_plan
        from .cache import NS_PLAN, bump
        if bound_tenant is not None:
            bump(NS_PLAN, bound_tenant.id)

    if "company_name" in data:
        name = (data.get("company_name") or "").strip()
        if name:
            row.company_name = name

    if "slug" in data:
        slug_in = (data.get("slug") or "").strip().lower()
        if slug_in and slug_in != row.slug:
            row.slug = _unique_slug(slug_in, exclude_id=row.id, tenant_id=bound_tenant.id if bound_tenant else None)

    if "app_url" in data:
        row.app_url = (data.get("app_url") or "").strip() or None
    if "database_name" in data:
        row.database_name = (data.get("database_name") or "").strip() or None
    if "contact_email" in data:
        contact = (data.get("contact_email") or "").strip() or None
        if contact and "@" not in contact:
            return jsonify({"success": False, "message": "Invalid contact email"}), 400
        row.contact_email = contact
    if "country" in data:
        country = (data.get("country") or "").strip()
        if len(country) > 100:
            return jsonify({"success": False, "message": "Country must be 100 characters or fewer"}), 400
        row.country = country or None
    if "notes" in data:
        row.notes = (data.get("notes") or "").strip() or None

    if "status" in data:
        new_status = _parse_status(data.get("status"))
        if not new_status:
            return jsonify({
                "success": False,
                "message": (
                    "Status must be provisioning, active, suspended, or cancelled"
                ),
            }), 400
        if not status_can_transition(row.status, new_status):
            return jsonify({
                "success": False,
                "message": (
                    f"Cannot change status from {row.status} to {new_status}"
                ),
            }), 400
        if new_status == "active":
            kyc = (getattr(bound_tenant, "kyc_status", None) or "not_required").lower()
            if kyc in ("invite_sent", "in_progress", "submitted", "needs_fix"):
                return jsonify({
                    "success": False,
                    "message": "Complete KYB review (Approve) before activating this company",
                }), 409
        row.status = new_status

    if "go_live_date" in data:
        row.go_live_date = _parse_date(data.get("go_live_date"))

    mailboxes, mailbox_error = _parse_tenant_mailboxes(data, plan=row.plan)
    if mailbox_error:
        return jsonify({"success": False, "message": mailbox_error}), 400

    try:
        if subscription is not None:
            update_company_subscription(subscription, row, previous_status, previous_plan, data)
        elif data.get("subscription_action"):
            raise SubscriptionError("This company has no subscription terms.", 409)
    except SubscriptionError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), exc.status
    tenant = _sync_tenant_from_customer(row, update_country="country" in data, tenant=bound_tenant)
    for column, value in mailboxes.items():
        setattr(tenant, column, value)
    db.session.commit()
    payload = row.to_dict()
    payload["tenant_id"] = tenant.id if tenant else None
    payload["subscription"] = subscription_payload(subscription, row.status)
    return jsonify({
        "success": True,
        "message": "Customer updated",
        "customer": payload,
        "tenant": tenant.to_dict() if tenant else None,
    }), 200


@admin_bp.route("/customers/<int:customer_id>/env-template", methods=["GET"])
@jwt_required()
@_admin_required
def customer_env_template(customer_id):
    """Legacy silo: download generated .env (requires SILO_PROVISION_LEGACY=1)."""
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    if not _silo_provision_legacy_enabled():
        return jsonify({
            "success": False,
            "message": (
                "Silo .env templates are retired. Shared-DB SaaS uses one app/.env. "
                "Set SILO_PROVISION_LEGACY=1 only for legacy dedicated-hosting."
            ),
            "architecture": "shared_db",
        }), 403
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .customer_provisioning import env_template_only

    return jsonify(env_template_only(row)), 200


@admin_bp.route("/customers/<int:customer_id>/provision", methods=["POST"])
@jwt_required()
@_admin_required
def provision_deployed_customer(customer_id):
    """
    Legacy silo provision (DB-per-company). Disabled unless SILO_PROVISION_LEGACY=1.

    Primary path is shared-DB: register company → Tenant row (no MySQL CREATE).
    """
    if not _can_manage_customer_registry():
        return _customers_access_denied()
    if not _silo_provision_legacy_enabled():
        return jsonify({
            "success": False,
            "message": (
                "Silo provisioning is retired. New companies use shared-DB multi-tenancy "
                "(one database, tenant_id). Set SILO_PROVISION_LEGACY=1 only for "
                "legacy dedicated-hosting exceptions. See docs/SHARED_DB_MULTI_TENANCY.md"
            ),
            "architecture": "shared_db",
        }), 403
    row = DeployedCustomer.query.get(customer_id)
    if not row:
        return jsonify({"success": False, "message": "Customer not found"}), 404
    from .models.tenant import Tenant

    tenant = Tenant.query.filter_by(slug=row.slug).first() if row.slug else None
    if tenant and db.session.get(CompanySubscription, tenant.id):
        return jsonify(success=False, message="Manage this shared workspace from its subscription settings."), 409

    data = request.get_json(silent=True) or {}
    from .customer_provisioning import ProvisionError, provision_customer, provision_enabled

    if not provision_enabled():
        return jsonify({
            "success": False,
            "message": "Set PROVISION_ENABLED=1 on the vendor master to allow provisioning",
        }), 403

    def _flag(key, default=True):
        if key not in data:
            return default
        return bool(data.get(key))

    try:
        result = provision_customer(
            row,
            create_database=_flag("create_database", True),
            create_schema=_flag("create_schema", True),
            seed_admin=_flag("seed_admin", True),
            create_uploads=_flag("create_uploads", True),
            mark_active=_flag("mark_active", False),
            admin_email=(data.get("admin_email") or "").strip() or None,
            admin_name=(data.get("admin_name") or "").strip() or None,
            dry_run=data.get("dry_run"),
        )
        return jsonify(result), 200
    except ProvisionError as e:
        return jsonify({"success": False, "message": e.message}), e.status_code
    except Exception as e:
        current_app.logger.exception("PROVISION_FAILED customer_id=%s", customer_id)
        return jsonify({
            "success": False,
            "message": f"Provisioning failed: {e}",
        }), 500


@admin_bp.route("/employee-change-requests", methods=["GET"])
@jwt_required()
@_admin_required
def list_employee_change_requests():
    from .employee_profile_change_service import list_change_requests, request_tenant_id

    status = (request.args.get("status") or "pending").strip()
    rows = list_change_requests(request_tenant_id(), status)
    return jsonify({"success": True, "requests": rows, "count": len(rows)}), 200


@admin_bp.route("/employee-change-requests/<int:request_id>", methods=["GET"])
@jwt_required()
@_admin_required
def get_employee_change_request(request_id):
    from .employee_profile_change_service import get_change_request, request_tenant_id, serialize_change_request

    row = get_change_request(request_tenant_id(), request_id)
    if row is None:
        return jsonify({"success": False, "message": "Request not found"}), 404
    return jsonify({"success": True, "request": serialize_change_request(row)}), 200


@admin_bp.route("/employee-change-requests/<int:request_id>/decide", methods=["POST"])
@jwt_required()
@_admin_required
def decide_employee_change_request(request_id):
    from .employee_profile_change_service import decide_profile_change, get_change_request, request_tenant_id

    row = get_change_request(request_tenant_id(), request_id)
    if row is None:
        return jsonify({"success": False, "message": "Request not found"}), 404
    body = request.get_json() or {}
    payload, message, status = decide_profile_change(
        row,
        body.get("decision"),
        body.get("note") or "",
    )
    if payload is None:
        return jsonify({"success": False, "message": message}), status
    return jsonify({"success": True, "message": "Decision saved.", "request": payload}), status


@admin_bp.route("/loan-policy", methods=["GET","PUT"])
@jwt_required()
@_admin_required
def asset_loan_policy():
    from .daily_checkout.cases import policy, save_policy, Error
    from .plan_features import is_org_admin, is_platform_super_admin
    actor = current_admin()
    if not actor or not (is_org_admin({**get_jwt(),"emp_type":actor.emp_type}) or is_platform_super_admin(get_jwt())):
        return jsonify(success=False, message="Company administrator required."),403
    if request.method == "PUT":
        try:
            save_policy(request.get_json(silent=True), current_admin())
        except Error as exc:
            return jsonify(success=False,message=exc.message),400
    return jsonify(success=True,settings=policy())
