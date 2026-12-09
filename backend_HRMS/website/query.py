# create query,my query, view queries,department_queries,reply_query,close_query_api,etc
# search_managers_api,get_manager_contact_api,upsert_manager_contact_api


# https://www.saffopeople.com/api/query
# https://solviotec.com/api/query



from flask import Blueprint, request, jsonify, send_from_directory, current_app
from flask_jwt_extended import jwt_required, get_jwt
from functools import wraps
from datetime import datetime, timezone
from sqlalchemy import case, extract, func, or_
from sqlalchemy.orm import joinedload, noload, selectinload
from . import db
from .models.Admin_models import Admin
from .tenant_context import (
    admin_id_in_tenant,
    current_admin,
    get_current_tenant_id,
    tenant_admin_ids,
    tenant_admin_query,
    tenant_id_for_admin,
    tenant_manager_contacts,
)
from .models.query import Query, QueryReply
from .models.notification import Notification
from .email import notify_query_event
from .models.emp_detail_models import Employee
from .models.manager_model import ManagerContact
from .manager_utils import get_manager_detail
from werkzeug.utils import secure_filename
from .datetime_utils import IST, ensure_utc, isoformat_api, utc_now
import json
import os
import time
import uuid




query = Blueprint('query', __name__)

MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024


def _query_list_effective_created_at(q):
    """List views need a stable created time; legacy rows may have NULL queries.created_at."""
    if getattr(q, "created_at", None):
        return q.created_at
    from sqlalchemy import inspect as sa_inspect

    # Do not lazy-load replies on the inbox list. The repair fills NULL created_at.
    if "replies" in sa_inspect(q).unloaded:
        return None
    reps = [
        r.created_at
        for r in (getattr(q, "replies", None) or [])
        if getattr(r, "created_at", None)
    ]
    return min(reps) if reps else None


_query_repair_at = 0.0
_QUERY_REPAIR_INTERVAL_SEC = 15 * 60


def _repair_query_created_at_from_history():
    """Repair legacy query timestamps from existing historical events, never from current time."""
    global _query_repair_at
    now = time.monotonic()
    if now - _query_repair_at < _QUERY_REPAIR_INTERVAL_SEC:
        return
    _query_repair_at = now
    try:
        rows = (
            Query.query.options(selectinload(Query.replies))
            .filter(Query.created_at.is_(None))
            .all()
        )
        if not rows:
            return

        notification_dates = {
            query_id: created_at
            for query_id, created_at in (
                db.session.query(Notification.entity_id, func.min(Notification.created_at))
                .filter(
                    Notification.entity_type == "query",
                    Notification.entity_id.isnot(None),
                    Notification.created_at.isnot(None),
                )
                .group_by(Notification.entity_id)
                .all()
            )
        }

        changed = False
        for row in rows:
            candidates = []
            notification_created_at = notification_dates.get(row.id)
            if notification_created_at:
                candidates.append(notification_created_at)
            candidates.extend(
                r.created_at
                for r in (getattr(row, "replies", None) or [])
                if getattr(r, "created_at", None)
            )
            if not candidates:
                continue

            historical_created_at = min(candidates)
            if row.created_at is None or historical_created_at < row.created_at:
                row.created_at = historical_created_at
                changed = True

        if changed:
            db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("query created_at repair skipped")


UPLOADS_BASE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'uploads'))
# Legacy (pre-tenancy) attachments; new ones live in tenants/{id}/queries/ under UPLOADS_BASE.
UPLOAD_DIR = os.path.join(UPLOADS_BASE, 'queries')


def _query_upload_dir(tenant_id):
    from .upload_tenancy import tenant_upload_rel

    return os.path.join(UPLOADS_BASE, *tenant_upload_rel('queries', tenant_id).split('/'))


def _parse_query_attachments(photo_field):
    if not photo_field:
        return []
    try:
        data = json.loads(photo_field)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _attachment_display_name(stored_name):
    name = (stored_name or "").strip()
    if "_" in name:
        return name.split("_", 1)[1] or name
    return name
def _norm(value):
    return (value or "").strip().lower()


def _department_variants(department):
    """Normalize department labels for inbox filtering (strict per-department scope)."""
    d = _norm(department)
    variants = {d}
    if d in {"human resource", "human resources", "hr"}:
        variants.update({"human resource", "human resources", "hr"})
    elif d in {"it", "it department", "information technology", "engineering"}:
        variants.update({"it", "it department", "information technology", "engineering"})
    elif d == "inventory":
        variants.add("inventory")
    elif d in {"accounts", "account", "accountant"}:
        variants.update({"accounts", "account", "accountant"})
    elif d in {"admin", "administration"}:
        variants.update({"admin", "administration"})
    return list(variants)


def _canonical_inbox_department(name):
    """Canonical inbox department: Human Resource | IT | Inventory | Accounts."""
    from .plan_features import QUERY_DEPARTMENT_CANONICAL, canonical_query_department

    if not name:
        return None
    canon = canonical_query_department(name)
    if canon:
        return canon
    for label in QUERY_DEPARTMENT_CANONICAL:
        if _norm(label) == _norm(name):
            return label
    mapped = _emp_type_to_department(name)
    if mapped:
        return mapped
    return None


def _inbox_department_labels(inbox_department):
    """All lowercase stored query.department values that belong to this inbox."""
    from .plan_features import QUERY_DEPARTMENT_CANONICAL, canonical_query_department

    canon = _canonical_inbox_department(inbox_department)
    if not canon:
        return []
    labels = {_norm(canon)}
    for label in QUERY_DEPARTMENT_CANONICAL:
        if canonical_query_department(label) == canon:
            labels.add(_norm(label))
    labels.update(_norm(v) for v in _department_variants(canon))
    return sorted(labels)


def _query_department_sql_filter(inbox_department):
    labels = _inbox_department_labels(inbox_department)
    if not labels:
        return Query.id.is_(None)
    return or_(
        *[
            func.lower(func.trim(func.coalesce(Query.department, ""))) == label
            for label in labels
        ]
    )


def _query_belongs_to_inbox(query_department, inbox_department):
    """True when a stored query.department belongs in the requested inbox."""
    from .plan_features import canonical_query_department

    inbox_canon = _canonical_inbox_department(inbox_department)
    if not inbox_canon:
        return False

    query_canon = canonical_query_department(query_department)
    if query_canon:
        return query_canon == inbox_canon

    labels = frozenset(_inbox_department_labels(inbox_department))
    if not labels:
        return False
    return _norm(query_department) in labels


_QUERY_MODULES = {
    "Human Resource": "hr",
    "Accounts": "account",
    "IT": "it",
    "Inventory": "inventory",
}
_QUERY_PLAN_FEATURES = {
    "hr": None,
    "account": "account_panel",
    "it": "it_panel",
    "inventory": "it_panel",
}


def _query_module_enabled(module, tenant_id):
    from .plan_features import get_plan, has_feature

    if module not in _QUERY_PLAN_FEATURES:
        return False
    feature = _QUERY_PLAN_FEATURES[module]
    if not feature:
        return True
    return has_feature(feature, get_plan(tenant_id=tenant_id))


def _stored_department(name):
    if _norm(name) == "engineering":
        return "IT"  # Legacy ticket tag, never a staff permission.
    return _canonical_inbox_department(name)


def _can_access_inbox_department(admin, inbox_department, *, write=False):
    """Use the current department role or an explicit grant, never a job title."""
    from .module_access import override_mode, role_default

    module = _QUERY_MODULES.get(_stored_department(inbox_department))
    if admin is None or not module or admin.is_active is False or admin.is_exited:
        return False
    mode = override_mode(module)
    if mode == "blocked" or (write and mode == "view"):
        return False
    if not _query_module_enabled(module, tenant_id_for_admin(admin)):
        return False
    if mode in {"manage", "view"}:
        return True
    return not can_review_all_company_queries(admin) and role_default(admin, module)


def can_review_all_company_queries(admin):
    from .module_access import has_company_admin_access

    return has_company_admin_access(admin)


def query_visibility_filter(admin, *, admin_oversight=False):
    if admin_oversight and can_review_all_company_queries(admin):
        return Query.id.isnot(None)
    if not admin:
        return Query.id.is_(None)
    return or_(
        Query.admin_id == admin.id,
        *(_query_department_sql_filter(dept) for dept in _QUERY_MODULES
          if _can_access_inbox_department(admin, dept)),
    )


def visible_query_notifications(query, admin):
    visible_ids = _tenant_queries(tenant_id_for_admin(admin)).filter(
        query_visibility_filter(admin),
    ).with_entities(Query.id)
    return query.filter(or_(Notification.notif_type != "query", Notification.entity_id.in_(visible_ids)))


def _tenant_queries(tenant_id=None):
    """Queries raised by employees of one tenant (default: the caller's)."""
    return Query.query.filter(Query.admin_id.in_(tenant_admin_ids(tenant_id)))


def _get_tenant_query(query_id):
    """Query by id, or None when missing or raised in another tenant."""
    return _tenant_queries().filter(Query.id == query_id).first()


def _department_recipients(department, exclude_admin_id=None, tenant_id=None):
    from .models.company_setting import EmployeeModuleAccess
    from .module_access import _active_mode, role_default

    module = _QUERY_MODULES.get(_stored_department(department))
    if not module or not _query_module_enabled(module, tenant_id):
        return []
    people = tenant_admin_query(tenant_id).filter(
        or_(Admin.is_active.is_(None), Admin.is_active.is_(True)),
        or_(Admin.is_exited.is_(None), Admin.is_exited.is_(False)),
        Admin.id != exclude_admin_id,
    ).outerjoin(
        EmployeeModuleAccess,
        (EmployeeModuleAccess.admin_id == Admin.id) & (EmployeeModuleAccess.tenant_id == tenant_id),
    ).add_entity(EmployeeModuleAccess)
    recipients = []
    for person, policy in people:
        if can_review_all_company_queries(person):
            continue
        mode = _active_mode((policy.overrides or {}).get(module)) if policy else None
        if (mode in {"view", "manage"} if mode is not None else role_default(person, module)):
            recipients.append(person)
    return recipients


def count_new_queries_for_department_staff(emp_type, admin=None):
    """
    Legacy: count of queries with status New in the viewer's department inbox.
    Prefer count_department_query_unread for header badges.
    """
    if admin is None and emp_type is None:
        return 0
    department = _resolve_department_for_inbox(admin) if admin else _emp_type_to_department(emp_type)
    if not department:
        return 0
    return _tenant_queries(tenant_id_for_admin(admin) if admin else None).filter(
        func.lower(func.coalesce(Query.status, "")) == "new",
        _query_department_sql_filter(department),
    ).count()


def count_department_query_unread(admin_id, emp_type=None):
    """Unread query notifications for department inbox badge (new queries + employee replies)."""
    if not admin_id:
        return 0
    admin = db.session.get(Admin, admin_id)
    if not admin:
        return 0
    if _resolve_department_for_inbox(admin) is None:
        return 0
    return visible_query_notifications(Notification.query.filter_by(
        recipient_admin_id=admin_id, notif_type="query", is_read=False,
    ), admin).count()


def _unread_counts_by_query_id(admin_id, query_ids):
    if not admin_id or not query_ids:
        return {}
    rows = (
        db.session.query(Notification.entity_id, func.count(Notification.id))
        .filter(
            Notification.recipient_admin_id == admin_id,
            Notification.notif_type == "query",
            Notification.is_read.is_(False),
            Notification.entity_type == "query",
            Notification.entity_id.in_(query_ids),
        )
        .group_by(Notification.entity_id)
        .all()
    )
    return {int(qid): int(cnt) for qid, cnt in rows if qid is not None}


def _emp_type_to_department(emp_type):
    normalized = _norm(emp_type)
    if normalized in {"human resource", "human resources", "hr"}:
        return "Human Resource"
    if normalized == "inventory":
        return "Inventory"
    if normalized in {"it", "it department", "engineering"}:
        return "IT"
    if normalized in {"admin", "administration"}:
        return "Administration"
    if normalized in {"accounts", "account", "accountant"}:
        return "Accounts"
    return None


def _resolve_department_for_inbox(admin):
    """Prefer the home department, then an explicitly granted inbox."""
    if not admin:
        return None
    primary = _canonical_inbox_department(admin.emp_type)
    if primary and _can_access_inbox_department(admin, primary):
        return primary
    return next((dept for dept in _QUERY_MODULES if _can_access_inbox_department(admin, dept)), None)


def _can_access_query(admin, query_obj, *, write=False):
    if not admin or not admin_id_in_tenant(query_obj.admin_id, tenant_id_for_admin(admin)):
        return False
    if query_obj.admin_id == admin.id:
        return True
    return _can_access_inbox_department(admin, query_obj.department, write=write)


def _create_notifications_for_admins(admins, title, body, query_id):
    if not admins:
        return
    for recipient in admins:
        db.session.add(
            Notification(
                recipient_admin_id=recipient.id,
                notif_type="query",
                title=title,
                body=body,
                entity_type="query",
                entity_id=query_id,
            )
        )


def _create_query_notification_to_owner(query_obj, title, body, actor_admin_id=None):
    if actor_admin_id and query_obj.admin_id == actor_admin_id:
        return
    db.session.add(
        Notification(
            recipient_admin_id=query_obj.admin_id,
            notif_type="query",
            title=title,
            body=body,
            entity_type="query",
            entity_id=query_obj.id,
        )
    )





@query.route("/queries", methods=["POST"])
@jwt_required()
def create_query_api():
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "User not found"}), 404

    data = request.form if request.form else request.get_json(silent=True)
    if not hasattr(data, "get"):
        return jsonify(success=False, message="Provide the query details."), 400
    title, query_text = (data.get(name) for name in ("title", "query_text"))
    if not all(isinstance(value, str) and value.strip() for value in (title, query_text)):
        return jsonify(success=False, message="A title and message are required."), 400
    title, query_text = title.strip(), query_text.strip()

    from .plan_features import canonical_query_department, is_allowed_query_department, plan_forbidden_response

    submitted = []
    for key in ("department", "departments"):
        values = request.form.getlist(key) if request.form else data.get(key, [])
        if not isinstance(values, list):
            values = [values]
        for value in values:
            if not isinstance(value, str) or not value.strip():
                return jsonify(success=False, message="Choose one valid department."), 400
            submitted.extend(value.split(","))
    departments = {canonical_query_department(value) for value in submitted}
    if len(departments) != 1 or None in departments:
        return jsonify(success=False, message="Select exactly one department for this query."), 400
    department = departments.pop()
    if not is_allowed_query_department(department):
        return plan_forbidden_response("query_hr_and_accounts" if department == "Accounts" else "query_all_departments")

    files = [file for file in request.files.getlist("files") if file and file.filename]
    saved_files = []

    if files:
        for file in files:
            file.seek(0, os.SEEK_END)
            size = file.tell()
            file.seek(0)
            if size > MAX_FILE_SIZE_BYTES:
                return jsonify({
                    "success": False,
                    "message": f"{file.filename} exceeds 2MB limit"
                }), 413

        upload_dir = _query_upload_dir(tenant_id_for_admin(admin))
        os.makedirs(upload_dir, exist_ok=True)
        for file in files:
            safe_name = secure_filename(file.filename) or "attachment"
            unique_name = f"{uuid.uuid4().hex}_{safe_name}"
            file.save(os.path.join(upload_dir, unique_name))
            saved_files.append(unique_name)

    query_obj = Query(
        admin_id=admin.id, title=title, department=department, query_text=query_text,
        created_at=utc_now(), photo=json.dumps(saved_files) if saved_files else None,
    )
    db.session.add(query_obj)
    db.session.flush()
    query_id = query_obj.id
    recipients = _department_recipients(department, exclude_admin_id=admin.id, tenant_id=tenant_id_for_admin(admin))
    _create_notifications_for_admins(
        recipients, title=f"New Query: {title}",
        body=f"{admin.first_name or admin.email} raised a query for {department}.", query_id=query_id,
    )
    db.session.commit()
    notify_query_event(query_obj, action="created")

    return jsonify(
        success=True, message=f"Query created for {department}",
        query_id=query_id, query_ids=[query_id], departments=[department],
    ), 201


#for employee to view all queries
@query.route("/queries/my", methods=["GET"])
@jwt_required()
def my_queries():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "User not found"}), 404
    _repair_query_created_at_from_history()

    page = int(request.args.get("page", 1))
    limit = int(request.args.get("limit", 10))

    pagination = (
        Query.query.options(selectinload(Query.replies))
        .filter_by(admin_id=admin.id)
        .order_by(Query.created_at.desc())
        .paginate(page=page, per_page=limit, error_out=False)
    )

    queries_out = []
    unread_map = _unread_counts_by_query_id(admin.id, [q.id for q in pagination.items])
    for q in pagination.items:
        eff = _query_list_effective_created_at(q)
        unread = unread_map.get(q.id, 0)
        queries_out.append(
            {
                "id": q.id,
                "title": q.title,
                "department": q.department,
                "query_text": q.query_text,
                "status": q.status,
                "created_at": isoformat_api(eff),
                "unread_reply_count": unread,
                "has_unread_reply": unread > 0,
                "attachments": _parse_query_attachments(q.photo),
            }
        )

    return jsonify(
        {
            "success": True,
            "total": pagination.total,
            "queries": queries_out,
        }
    ), 200





_QUERY_CLOSED_NOTICE_PREFIX = "Your query has been closed by "


def _query_closer_name(admin):
    profile = admin.employee_details
    return (
        ((profile.name or "").strip() if profile else "")
        or (admin.first_name or "").strip()
        or (admin.user_name or "").strip()
        or (admin.email or "").strip()
        or None
    )


def _legacy_query_closers(queries, tenant_id):
    owners = {
        row.id: row.admin_id for row in queries
        if (row.status or "").strip().lower() == "closed" and not row.closed_by_name
    }
    if not owners:
        return {}

    notices = Notification.query.filter(
        Notification.notif_type == "query",
        Notification.entity_type == "query",
        Notification.entity_id.in_(owners),
        Notification.title.startswith("Query Closed: "),
        Notification.body.startswith(_QUERY_CLOSED_NOTICE_PREFIX),
    ).order_by(Notification.id).all()
    emails = {}
    for notice in notices:
        if notice.recipient_admin_id == owners[notice.entity_id]:
            email = notice.body.removeprefix(_QUERY_CLOSED_NOTICE_PREFIX).removesuffix(".")
            emails.setdefault(notice.entity_id, email.strip().lower())
    if not emails:
        return {}

    people = tenant_admin_query(tenant_id).options(joinedload(Admin.employee_details)).filter(
        func.lower(func.trim(Admin.email)).in_(set(emails.values()))
    )
    names = {person.email.strip().lower(): _query_closer_name(person) for person in people}
    return {query_id: names.get(email) for query_id, email in emails.items()}


def _serialize_department_inbox_query(q, unread_map, legacy_closers):
    adm = q.admin
    eff_created = _query_list_effective_created_at(q)
    unread = unread_map.get(q.id, 0)
    employee_email = adm.email if adm else None
    employee_name = (
        ((adm.first_name or "").strip() if adm else "")
        or employee_email
        or "Employee"
    )
    return {
        "id": q.id,
        "title": q.title,
        "department": q.department,
        "query_text": q.query_text,
        "employee": employee_email,
        "employee_name": employee_name,
        "employee_email": employee_email,
        "emp_id": (adm.emp_id if adm else None) or "",
        "status": q.status,
        "closed_by_name": q.closed_by_name or legacy_closers.get(q.id),
        "created_at": isoformat_api(eff_created),
        "unread_reply_count": unread,
        "has_unread_reply": unread > 0,
    }


_DEPARTMENT_INBOX_PAGE_SIZE = 20


def _load_department_inbox_queries(admin, department, *, paginate):
    """Load an authorized department's matching queries in display order."""
    _repair_query_created_at_from_history()

    labels = [
        label for label in _inbox_department_labels(department)
        if _query_belongs_to_inbox(label, department)
    ]
    q = _tenant_queries(tenant_id_for_admin(admin)).filter(
        func.lower(func.trim(func.coalesce(Query.department, ""))).in_(labels)
    )

    reply_created_at_subquery = (
        db.session.query(func.min(QueryReply.created_at))
        .filter(QueryReply.query_id == Query.id)
        .correlate(Query)
        .scalar_subquery()
    )
    effective_created_at = func.coalesce(Query.created_at, reply_created_at_subquery)

    search = (request.args.get("search") or "").strip().lower()
    status = (request.args.get("status") or "all").strip().lower()
    if len(search) > 150:
        return None, (jsonify(success=False, message="Employee search must be 150 characters or fewer."), 400)
    if status not in {"all", "new", "open", "in_progress", "closed"}:
        return None, (jsonify(success=False, message="Status must be All, New, In Progress, or Closed."), 400)

    normalized_status = func.lower(func.trim(func.coalesce(Query.status, "")))
    closed = normalized_status == "closed"
    if status == "new":
        # The inbox labels Open as In Progress and defaults legacy statuses to New.
        q = q.filter(normalized_status.notin_(("open", "closed")))
    elif status == "closed":
        q = q.filter(closed)
    elif status == "in_progress":
        q = q.filter(normalized_status == "open")
    elif status == "open":
        q = q.filter(~closed)

    if search:
        now = utc_now()
        local_now = ensure_utc(now).astimezone(IST)
        month_index = local_now.year * 12 + (local_now.month - 1)
        year, month_index = divmod(month_index - 2, 12)
        start = datetime(year, month_index + 1, 1, tzinfo=IST)
        start_utc = start.astimezone(timezone.utc).replace(tzinfo=None)
        q = q.filter(effective_created_at >= start_utc, effective_created_at <= now)
        q = q.filter(Query.admin.has(or_(*(
            func.lower(func.coalesce(field, "")).contains(search, autoescape=True)
            for field in (Admin.first_name, Admin.email, Admin.emp_id)
        ))))

    month_str = "" if search else (request.args.get("month") or "").strip()
    if month_str:
        try:
            year_m, month_m = map(int, month_str.split("-"))
            if not (1 <= month_m <= 12):
                raise ValueError()
            q = q.filter(
                extract("year", effective_created_at) == year_m,
                extract("month", effective_created_at) == month_m,
            )
        except ValueError:
            return None, (
                jsonify({"success": False, "message": "Invalid month format. Use YYYY-MM"}),
                400,
            )

    circle_param = (request.args.get("circle") or "").strip()
    if circle_param:
        circle_param_lower = circle_param.lower()
        q = q.filter(
            Query.admin.has(
                func.lower(func.trim(func.coalesce(Admin.circle, ""))) == circle_param_lower
            )
        )

    pagination = None
    if paginate:
        per_page = _DEPARTMENT_INBOX_PAGE_SIZE
        total = q.count()
        pages = max(1, (total + per_page - 1) // per_page)
        requested_page = request.args.get("page", default=1, type=int)
        page = min(max(1, requested_page), pages)
        pagination = {"page": page, "per_page": per_page, "total": total, "pages": pages}

    status_order = (
        case((closed, 2), (normalized_status == "open", 1), else_=0)
        if paginate else case((closed, 1), else_=0)
    )
    q = q.options(joinedload(Query.admin), noload(Query.replies)).order_by(
        status_order.asc(),
        effective_created_at.desc(),
        Query.id.desc(),
    )
    if pagination:
        q = q.offset((page - 1) * per_page).limit(per_page)
    queries = q.all()
    return (queries, pagination), None


def _department_inbox_response(admin, department, *, paginate=True):
    loaded, error = _load_department_inbox_queries(admin, department, paginate=paginate)
    if error:
        return error
    queries, pagination = loaded
    unread_map = _unread_counts_by_query_id(admin.id, [row.id for row in queries])
    legacy_closers = _legacy_query_closers(queries, tenant_id_for_admin(admin))
    return jsonify({
        "success": True,
        "inbox": _canonical_inbox_department(department) or department,
        "queries": [_serialize_department_inbox_query(q, unread_map, legacy_closers) for q in queries],
        **({"pagination": pagination} if pagination else {}),
    }), 200


#department to view all queries
@query.route("/queries", methods=["GET"])
@jwt_required()
def department_queries():
    try:
        admin = current_admin()
        if not admin:
            return jsonify({"success": False, "message": "User not found"}), 404

        requested = (request.args.get("department") or "").strip()
        if requested:
            department = _canonical_inbox_department(requested)
            if not department:
                return jsonify({"success": False, "message": "Invalid department"}), 400
            if not _can_access_inbox_department(admin, department):
                return jsonify({"success": False, "message": "Unauthorized"}), 403
        else:
            department = _resolve_department_for_inbox(admin)
            if not department:
                return jsonify({"success": False, "message": "Unauthorized"}), 403
            department = _canonical_inbox_department(department) or department

        return _department_inbox_response(admin, department)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("department_queries failed")
        return jsonify({"success": False, "message": "Failed to load department queries"}), 500


@query.route("/queries/it-inbox", methods=["GET"])
@jwt_required()
def it_department_queries():
    """IT ticket inbox only — hard-scoped; used by IT Open Tickets panel."""
    try:
        admin = current_admin()
        if not admin:
            return jsonify({"success": False, "message": "User not found"}), 404

        department = "IT"
        if not _can_access_inbox_department(admin, department):
            return jsonify({"success": False, "message": "Unauthorized"}), 403

        return _department_inbox_response(admin, department, paginate=False)
    except Exception:
        db.session.rollback()
        current_app.logger.exception("it_department_queries failed")
        return jsonify({"success": False, "message": "Failed to load IT queries"}), 500


@query.route("/queries/<int:query_id>/mark-read", methods=["POST"])
@jwt_required()
def mark_query_notifications_read(query_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "User not found"}), 404

    query_obj = _get_tenant_query(query_id)
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404
    if not _can_access_query(admin, query_obj):
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    rows = Notification.query.filter_by(
        recipient_admin_id=admin.id,
        notif_type="query",
        entity_type="query",
        entity_id=query_id,
        is_read=False,
    ).all()
    for row in rows:
        row.is_read = True
    db.session.commit()

    return jsonify({
        "success": True,
        "updated": len(rows),
        "unread_reply_count": 0,
        "has_unread_reply": False,
    }), 200




#chat history for a query
@query.route("/queries/<int:query_id>", methods=["GET"])
@jwt_required()
def query_details(query_id):
    admin = current_admin()
    query_obj = _get_tenant_query(query_id)
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404
    if not _can_access_query(admin, query_obj):
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    attachments = _parse_query_attachments(query_obj.photo)
    query_admin = query_obj.admin
    query_author = (
        (query_admin.first_name if query_admin else None)
        or (query_admin.email if query_admin else None)
        or "Employee"
    )
    closed_by_name = query_obj.closed_by_name or _legacy_query_closers(
        [query_obj], tenant_id_for_admin(admin)
    ).get(query_id)

    chat_messages = [
        {
            "text": query_obj.query_text,
            "user_type": "EMPLOYEE",
            "created_at": isoformat_api(query_obj.created_at),
            "by": query_author,
        }
    ]
    chat_messages.extend([
        {
            "text": r.reply_text,
            "user_type": r.user_type,
            "created_at": isoformat_api(r.created_at),
            "by": (
                (r.admin.first_name if r.admin else None)
                or (r.admin.email if r.admin else None)
                or "User"
            ),
        } for r in query_obj.replies
    ])

    return jsonify({
        "success": True,
        "query": {
            "id": query_obj.id,
            "title": query_obj.title,
            "department": query_obj.department,
            "status": query_obj.status,
            "closed_by_name": closed_by_name,
            "employee_name": query_author,
            "employee_email": query_admin.email if query_admin else None,
            "emp_id": query_admin.emp_id if query_admin else None,
            "created_at": isoformat_api(query_obj.created_at),
            "attachments": attachments
        },
        "chat_messages": chat_messages
    }), 200





@query.route("/queries/<int:query_id>/files/<path:filename>", methods=["GET"])
@jwt_required()
def download_query_file(query_id, filename):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "User not found"}), 404

    query_obj = _get_tenant_query(query_id)
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404
    if not _can_access_query(admin, query_obj):
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    stored = (filename or "").strip()
    if not stored or stored != secure_filename(stored) or ".." in stored:
        return jsonify({"success": False, "message": "Invalid file name"}), 400

    allowed = _parse_query_attachments(query_obj.photo)
    if stored not in allowed:
        return jsonify({"success": False, "message": "File not found"}), 404

    owner = db.session.get(Admin, query_obj.admin_id)
    upload_dir = next(
        (
            d for d in (_query_upload_dir(tenant_id_for_admin(owner)), UPLOAD_DIR)
            if os.path.isfile(os.path.join(d, stored))
        ),
        None,
    )
    if upload_dir is None:
        return jsonify({"success": False, "message": "File not found"}), 404
    file_path = os.path.join(upload_dir, stored)

    try:
        from .pdf_watermark import is_pdf_download, send_download_file
        if is_pdf_download(stored):
            return send_download_file(path=file_path, download_name=stored, as_attachment=False)
        return send_from_directory(upload_dir, stored, as_attachment=False)
    except Exception:
        current_app.logger.exception("download_query_file failed for %s", stored)
        return jsonify({"success": False, "message": "Unable to open file"}), 500


#reply to a query
@query.route("/queries/<int:query_id>/reply", methods=["POST"])
@jwt_required()
def reply_query(query_id):
    admin = current_admin()
    query_obj = _get_tenant_query(query_id)
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404
    if not _can_access_query(admin, query_obj, write=True):
        return jsonify({"success": False, "message": "Unauthorized"}), 403

    data = request.get_json() or {}
    reply_text = data.get("reply_text")

    if not reply_text:
        return jsonify({"success": False, "message": "reply_text required"}), 400

    user_type = "EMPLOYEE" if query_obj.admin_id == admin.id else "DEPARTMENT"

    reply = QueryReply(
        query_id=query_id,
        admin_id=admin.id,
        reply_text=reply_text,
        user_type=user_type,
        created_at=utc_now(),
    )

    if query_obj.status == "New":
        _tenant_queries(tenant_id_for_admin(admin)).filter(
            Query.id == query_id, Query.status == "New",
        ).update({Query.status: "Open"}, synchronize_session=False)

    db.session.add(reply)

    if user_type == "DEPARTMENT":
        _create_query_notification_to_owner(
            query_obj=query_obj,
            title=f"Reply on Query: {query_obj.title}",
            body=f"{admin.first_name or admin.email} replied to your query.",
            actor_admin_id=admin.id,
        )
    else:
        recipients = _department_recipients(query_obj.department, exclude_admin_id=admin.id, tenant_id=tenant_id_for_admin(admin))
        _create_notifications_for_admins(
            recipients,
            title=f"Employee Reply: {query_obj.title}",
            body=f"{admin.first_name or admin.email} replied on a {query_obj.department} query.",
            query_id=query_obj.id,
        )

    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Reply added"
    }), 201





# close query: query owner (employee) or department staff for that department

@query.route("/queries/<int:query_id>/close", methods=["POST"])
@jwt_required()
def close_query_api(query_id):
    closed_by_admin = current_admin()
    query_obj = _get_tenant_query(query_id)

    if not closed_by_admin:
        return jsonify({"success": False, "message": "User not found"}), 404
    if not query_obj:
        return jsonify({"success": False, "message": "Query not found"}), 404

    if not _can_access_query(closed_by_admin, query_obj, write=True):
        return jsonify(success=False, message="Unauthorized"), 403
    tenant_id = tenant_id_for_admin(closed_by_admin)
    closed_by_name = _query_closer_name(closed_by_admin)
    updated = _tenant_queries(tenant_id).filter(
        Query.id == query_id,
        func.lower(func.trim(func.coalesce(Query.status, ""))) != "closed",
    ).update({
        Query.status: "Closed",
        Query.closed_by_name: closed_by_name,
    }, synchronize_session=False)
    if not updated:
        db.session.refresh(query_obj, with_for_update=True)
        closed_by_name = query_obj.closed_by_name or _legacy_query_closers([query_obj], tenant_id).get(query_id)
        return jsonify(success=True, message="Query already closed", status="Closed", closed_by_name=closed_by_name), 200

    _create_query_notification_to_owner(
        query_obj=query_obj,
        title=f"Query Closed: {query_obj.title}",
        body=f"{_QUERY_CLOSED_NOTICE_PREFIX}{closed_by_admin.email}.",
        actor_admin_id=closed_by_admin.id,
    )

    db.session.commit()

    notify_query_event(query_obj, action="closed")
    return jsonify({
        "success": True,
        "message": "Query closed and notification sent",
        "status": "Closed",
        "closed_by_name": closed_by_name,
    }), 200


def _manager_setup_required(fn):
    """HR, company admin, or someone already set as L1/L2/L3. Not every employee."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        from .manager_utils import user_has_manager_access
        from .plan_features import can_access_hr_operations

        if not can_access_hr_operations(get_jwt()) and not user_has_manager_access(current_admin()):
            return jsonify({"success": False, "message": "Manager or HR access required"}), 403
        return fn(*args, **kwargs)

    return wrapper





@query.route("/api/managers/employees", methods=["GET"])
@jwt_required()
@_manager_setup_required
def list_employees_for_manager_picker():
    """List active employees for L1/L2/L3 typeahead. Returns empty when q is empty; when q is set, returns up to 50 matches."""
    search = (request.args.get("q") or "").strip().lower()
    if not search:
        return jsonify({"success": True, "employees": []}), 200
    q = tenant_admin_query().filter_by(is_active=True, is_exited=False).filter(
        db.or_(
            func.lower(func.coalesce(Admin.first_name, "")).contains(search),
            func.lower(func.coalesce(Admin.email, "")).contains(search),
            func.lower(func.coalesce(Admin.emp_id, "")).contains(search),
        )
    )
    admins = q.order_by(Admin.first_name.asc()).limit(50).all()
    return jsonify({
        "success": True,
        "employees": [
            {
                "id": a.id,
                "name": a.first_name or a.email or "",
                "email": a.email or "",
                "emp_id": a.emp_id or "",
                "mobile": a.mobile or "",
            }
            for a in admins
        ]
    }), 200


@query.route("/api/managers/search", methods=["GET"])
@jwt_required()
@_manager_setup_required
def search_managers_api():

    circle = request.args.get("circle")
    emp_type = request.args.get("emp_type")
    identifier = request.args.get("identifier")

    admins = []

    if circle and emp_type:
        if identifier:
            admins = tenant_admin_query().filter(
                Admin.circle == circle,
                Admin.emp_type == emp_type,
                (Admin.email == identifier) | (Admin.emp_id == identifier)
            ).all()
        else:
            admins = tenant_admin_query().filter_by(
                circle=circle,
                emp_type=emp_type
            ).all()

    elif identifier:
        admins = tenant_admin_query().filter(
            (Admin.email == identifier) | (Admin.emp_id == identifier)
        ).all()

    if not admins:
        return jsonify({
            "success": False,
            "message": "No matching employees found"
        }), 404

    return jsonify({
        "success": True,
        "count": len(admins),
        "employees": [
            {
                "id": a.id,
                "name": a.first_name,
                "email": a.email,
                "emp_id": a.emp_id,
                "circle": a.circle,
                "emp_type": a.emp_type
            } for a in admins
        ]
    }), 200



@query.route("/api/managers/contact", methods=["GET"])
@jwt_required()
@_manager_setup_required
def get_manager_contact_api():
    """Get manager contact for circle + emp_type (+ optional user_email).
    Tries employee-specific row first; if not found, falls back to group-level (user_email null/empty)
    so existing names show in Update Manager form. Uses case-insensitive match for circle/user_type."""
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()
    user_email_param = (request.args.get("user_email") or "").strip() or None

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle and emp_type are required"
        }), 400

    circle_lower = circle.lower()
    emp_type_lower = emp_type.lower()
    contact = None

    # 1) Try employee-specific row (exact user_email)
    if user_email_param:
        contact = tenant_manager_contacts().filter(
            func.lower(ManagerContact.circle_name) == circle_lower,
            func.lower(ManagerContact.user_type) == emp_type_lower,
            func.lower(func.trim(func.coalesce(ManagerContact.user_email, ""))) == user_email_param.lower(),
        ).first()
    # 2) Fall back to group-level (user_email null or '') so form shows existing L1/L2/L3
    if not contact:
        contact = tenant_manager_contacts().filter(
            func.lower(ManagerContact.circle_name) == circle_lower,
            func.lower(ManagerContact.user_type) == emp_type_lower,
            (ManagerContact.user_email.is_(None)) | (ManagerContact.user_email == "")
        ).first()

    if not contact:
        return jsonify({
            "success": True,
            "exists": False,
            "data": None
        }), 200

    l1 = get_manager_detail(contact, "l1")
    l2 = get_manager_detail(contact, "l2")
    l3 = get_manager_detail(contact, "l3")
    return jsonify({
        "success": True,
        "exists": True,
        "data": {
            "circle_name": contact.circle_name,
            "user_type": contact.user_type,
            "user_email": contact.user_email or "",
            "l1_admin_id": contact.l1_admin_id,
            "l2_admin_id": contact.l2_admin_id,
            "l3_admin_id": contact.l3_admin_id,
            "l1": {"id": l1["id"], "name": l1["name"], "mobile": l1["mobile"], "email": l1["email"]},
            "l2": {"id": l2["id"], "name": l2["name"], "mobile": l2["mobile"], "email": l2["email"]},
            "l3": {"id": l3["id"], "name": l3["name"], "mobile": l3["mobile"], "email": l3["email"]},
        }
    }), 200



@query.route("/api/managers/contact", methods=["POST"])
@jwt_required()
@_manager_setup_required
def upsert_manager_contact_api():
    """Upsert manager contact. Uses case-insensitive lookup so we update existing row
    even if case differs; normalizes circle_name/user_type for new rows."""
    data = request.get_json() or {}

    circle = (data.get("circle_name") or "").strip()
    emp_type = (data.get("user_type") or "").strip()
    user_email_raw = data.get("user_email")
    user_email = (user_email_raw if user_email_raw is not None else "").strip() or None

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle_name and user_type are required"
        }), 400

    ids = [
        int(x) if x is not None and str(x).strip() else None
        for x in (data.get("l1_admin_id"), data.get("l2_admin_id"), data.get("l3_admin_id"))
    ]
    if ids[0] and ids[1] and ids[0] == ids[1]:
        return jsonify({"success": False, "message": "L1 and L2 must be different people"}), 400
    if ids[0] and ids[2] and ids[0] == ids[2]:
        return jsonify({"success": False, "message": "L1 and L3 must be different people"}), 400
    if ids[1] and ids[2] and ids[1] == ids[2]:
        return jsonify({"success": False, "message": "L2 and L3 must be different people"}), 400
    if any(aid and not admin_id_in_tenant(aid) for aid in ids):
        return jsonify({"success": False, "message": "Manager not found"}), 404

    circle_lower = circle.lower()
    emp_type_lower = emp_type.lower()
    tenant_id = get_current_tenant_id()
    contact = None

    if user_email:
        # Employee-specific: find or create row for this email
        contact = tenant_manager_contacts().filter(
            func.lower(ManagerContact.circle_name) == circle_lower,
            func.lower(ManagerContact.user_type) == emp_type_lower,
            func.lower(func.trim(func.coalesce(ManagerContact.user_email, ""))) == user_email.lower(),
        ).first()
        if not contact:
            contact = ManagerContact(
                tenant_id=tenant_id, circle_name=circle, user_type=emp_type, user_email=user_email
            )
            db.session.add(contact)
    else:
        # Group-level: find or create row with user_email null/empty
        contact = tenant_manager_contacts().filter(
            func.lower(ManagerContact.circle_name) == circle_lower,
            func.lower(ManagerContact.user_type) == emp_type_lower,
            (ManagerContact.user_email.is_(None)) | (ManagerContact.user_email == "")
        ).first()
        if not contact:
            contact = ManagerContact(
                tenant_id=tenant_id, circle_name=circle, user_type=emp_type, user_email=None
            )
            db.session.add(contact)

    for level in ("l1", "l2", "l3"):
        admin_id = data.get(f"{level}_admin_id")
        admin_id = int(admin_id) if admin_id is not None and str(admin_id).strip() else None
        setattr(contact, f"{level}_admin_id", admin_id)

    try:
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Manager contact saved successfully"
        }), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": str(e)
        }), 500
