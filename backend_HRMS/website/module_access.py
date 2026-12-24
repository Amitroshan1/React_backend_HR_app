"""Live, company-owned overrides for department module access."""
from __future__ import annotations

from datetime import date, datetime

from flask import has_request_context, jsonify, request
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden

from . import db
from .datetime_utils import IST, isoformat_api, utc_now
from .models.Admin_models import Admin
from .models.company_setting import EmployeeModuleAccess, EmployeeModuleAccessAudit
from .tenant_context import current_admin, tenant_admin_query, tenant_id_for_admin

MODULES = {
    "admin": ("Admin", None),
    "hr": ("HR", "hr_panel"),
    "account": ("Accounts", "account_panel"),
    "it": ("IT", "it_panel"),
    "inventory": ("Inventory", "it_panel"),
    "finance": ("Finance", "finance_panel"),
}
MODES = {"default", "view", "manage", "blocked"}


class AccessVersionConflict(ValueError):
    pass


def is_protected_admin(admin):
    from .plan_features import is_native_org_admin, is_platform_operator

    return is_platform_operator(admin) or is_native_org_admin({"emp_type": admin.emp_type})


def _policy(admin):
    return db.session.get(EmployeeModuleAccess, (tenant_id_for_admin(admin), admin.id))


def _active_mode(override):
    if not override:
        return None
    expires = override.get("expires_on")
    today = datetime.now(IST).date()
    if expires and date.fromisoformat(expires) < today:
        return None
    return override.get("mode")


def current_overrides():
    if not has_request_context():
        return {}
    cache_key = "hrms.employee_module_overrides"
    if cache_key not in request.environ:
        admin = current_admin()
        if admin is None:
            return {}
        row = None if is_protected_admin(admin) else _policy(admin)
        request.environ[cache_key] = row.overrides if row else {}
    return request.environ[cache_key]


def has_delegated_company_admin(admin):
    if admin is None or is_protected_admin(admin):
        return False
    row = _policy(admin)
    return bool(row and _active_mode(row.overrides.get("admin")) == "manage")


def has_company_admin_access(admin):
    return bool(admin and (is_protected_admin(admin) or has_delegated_company_admin(admin)))


def override_mode(module):
    overrides = current_overrides()
    if module != "admin" and _active_mode(overrides.get("admin")) == "manage":
        return None
    return _active_mode(overrides.get(module))


@event.listens_for(Session, "before_flush")
def _protect_native_admin_identities(session, _flush_context, _instances):
    """Keep native roles outside delegated access, including through employee editing."""
    if not has_request_context():
        return
    from flask_jwt_extended import get_jwt, get_jwt_identity
    from .plan_features import is_native_org_admin, is_platform_super_admin

    try:
        claims = get_jwt()
        actor_id = int(get_jwt_identity())
    except (RuntimeError, TypeError, ValueError):
        return
    if is_platform_super_admin(claims):
        return

    for target in session.new | session.dirty | session.deleted:
        if not isinstance(target, Admin):
            continue
        if target in session.dirty and not session.is_modified(target, include_collections=False):
            continue
        previous_roles = inspect(target).attrs.emp_type.history.deleted
        if not is_protected_admin(target) and not any(
            is_native_org_admin({"emp_type": role, "tenant_id": tenant_id_for_admin(target)})
            for role in previous_roles
        ):
            continue
        policy = session.get(EmployeeModuleAccess, (tenant_id_for_admin(target), actor_id))
        if policy and _active_mode(policy.overrides.get("admin")) == "manage":
            role = session.connection().scalar(select(Admin.emp_type).where(Admin.id == actor_id))
            if not is_native_org_admin({"emp_type": role}):
                raise Forbidden("Native administrator accounts must be managed by a native administrator.")


def module_denied(module):
    label = MODULES[module][0]
    return jsonify(success=False, code="MODULE_ACCESS_DENIED", message=f"Your {label} access does not allow this action."), 403


def operation_allowed(module, *, protected=False):
    mode = override_mode(module)
    if mode == "blocked":
        return False
    if mode == "view" and (not is_read_request() or protected):
        return False
    if mode == "manage" and protected:
        actor = current_admin()
        return bool(actor and role_default(actor, module))
    return True


def is_read_request():
    return request.method in ("GET", "HEAD", "OPTIONS")


def native_action_allowed(module):
    return override_mode(module) is None or operation_allowed(module, protected=is_protected_operation())


def _read_path_is_protected(path):
    """True for download/export reads. `/parcels/exports` is a list, not an export file."""
    path = (path or "").lower()
    if any(part in path for part in ("download", ".csv", ".xlsx", "/pdf", "/bank-file", "/template")):
        return True
    return any(segment == "export" or segment.startswith("export.") for segment in path.split("/"))


def is_protected_operation():
    """Protect approvals, exports and destructive/administrative actions from delegation."""
    endpoint = (request.endpoint or "").lower()
    path = (request.path or "").lower()
    if is_read_request():
        return _read_path_is_protected(path)
    if request.blueprint == "HumanResource":
        # Delegated HR operators can handle routine work. Identity, access and
        # employment changes keep their existing department authority.
        routine = ("/holidays", "/ats/requisitions", "/ats/candidates", "/assessment/invite")
        route = path.removeprefix("/api/humanresource")
        if not route.startswith(routine) or "/offer/send" in route:
            return True
    if request.blueprint == "Accounts":
        if any(term in path for term in ("settings", "policy", "/tds", "/tax-rules", "/payroll-batches", "/statutory", "/fnf-settlements", "/payroll/openings", "/expense-claims/")):
            return True
    words = ("approv", "reject", "decide", "payout", "finaliz", "submit_exit", "publish", "backfill", "delete", "confirm_paid", "generate-payslips", "password")
    return request.method == "DELETE" or any(word in endpoint or word in path for word in words)


def role_default(admin, module):
    from . import plan_features as plans

    if is_protected_admin(admin):
        return True
    if module == "admin":
        return plans.is_department_admin_emp_type(admin.emp_type or "")
    checks = {
        "hr": plans.is_hr_department,
        "account": plans.is_accounts_department,
        "it": plans.is_it_department,
        "inventory": plans.is_inventory_department,
        "finance": plans.is_finance_department,
    }
    role = (admin.emp_type or "").strip().lower().replace("-", " ")
    return bool(checks[module](role) or (module == "hr" and role in {"human resource", "human resources"}))


def describe_access(admin, *, history=False, access_row=None):
    from .plan_features import get_plan, has_feature

    tenant_id = tenant_id_for_admin(admin)
    protected = is_protected_admin(admin)
    row = None if protected else (access_row if access_row is not None else _policy(admin))
    overrides = row.overrides if row else {}
    delegated_admin = _active_mode(overrides.get("admin")) == "manage"
    plan = get_plan(tenant_id=tenant_id)
    modules = {}
    for key, (label, feature) in MODULES.items():
        saved = overrides.get(key) or {"mode": "default"}
        mode = _active_mode(saved) or "default"
        available = feature is None or key == "hr" or has_feature(feature, plan=plan)
        inherited = role_default(admin, key)
        effective = "unavailable" if not available else ("manage" if delegated_admin else mode)
        if effective == "default":
            effective = "role" if inherited else "blocked"
        modules[key] = {
            "label": label, "available": available, "role_default": inherited,
            "mode": saved["mode"], "expires_on": saved.get("expires_on"),
            "expired": saved["mode"] != "default" and mode == "default", "effective": effective,
        }
    result = {"version": row.version if row else 0, "protected": protected, "modules": modules}
    if history:
        events = EmployeeModuleAccessAudit.query.filter_by(tenant_id=tenant_id, admin_id=admin.id)
        result["history"] = [
            {"id": event.id, "actor": event.actor_name, "changes": event.changes, "at": isoformat_api(event.created_at)}
            for event in events.order_by(EmployeeModuleAccessAudit.id.desc()).limit(20)
        ]
    return result


def session_module_access(admin):
    from .plan_features import is_platform_operator

    platform = is_platform_operator(admin)
    modules = None if platform else describe_access(admin)["modules"]
    admin_access = modules["admin"]["effective"] if modules else "role"
    return {
        "module_access": {key: platform or modules[key]["effective"] in {"role", "manage", "view"} for key in MODULES},
        "admin_view_only": admin_access == "view",
        "company_admin_manage": admin_access == "manage",
        "is_platform_super_admin": platform,
    }


def save_access(actor, target, data):
    if tenant_id_for_admin(actor) != tenant_id_for_admin(target):
        raise ValueError("Employee is outside this company.")
    if not isinstance(data, dict) or not isinstance(data.get("changes"), dict):
        raise ValueError("Provide the modules to update.")
    changes = data["changes"]
    if not set(changes) <= MODULES.keys():
        raise ValueError("Choose a supported module.")
    tenant_id = tenant_id_for_admin(actor)
    # Serialize changes even when the employee has no existing overrides.
    target = tenant_admin_query(tenant_id).filter(Admin.id == target.id).populate_existing().with_for_update().first()
    if target is None:
        raise AccessVersionConflict("The employee is no longer available in this company.")
    if is_protected_admin(target):
        raise ValueError("Company administrator access is managed separately.")
    if target.id == actor.id and has_delegated_company_admin(actor):
        raise ValueError("Another company administrator must change your delegated access.")
    row = EmployeeModuleAccess.query.filter_by(tenant_id=tenant_id, admin_id=target.id).populate_existing().with_for_update().first()
    current = dict(row.overrides) if row else {}
    version = row.version if row else 0
    if type(data.get("version")) is not int or data["version"] != version:
        raise AccessVersionConflict("Access changed since you opened it. Reload before saving.")
    available = describe_access(target)["modules"]
    audit = {}
    for module, selection in changes.items():
        if not isinstance(selection, dict) or not isinstance(selection.get("mode"), str) or selection["mode"] not in MODES:
            raise ValueError(f"Choose a valid access setting for {MODULES[module][0]}.")
        mode = selection["mode"]
        expires = selection.get("expires_on") or None
        if expires:
            try:
                expiry = date.fromisoformat(expires)
                if expiry.isoformat() != expires or expiry < datetime.now(IST).date():
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValueError("Expiry must be today or a later date.") from exc
        if mode in {"view", "manage"} and not available[module]["available"]:
            raise ValueError(f"{MODULES[module][0]} is unavailable on the company plan.")
        previous = current.get(module)
        next_value = {"mode": mode, "expires_on": expires} if mode != "default" else None
        if previous == next_value:
            continue
        if next_value:
            current[module] = next_value
        else:
            current.pop(module, None)
        audit[module] = {"from": previous, "to": next_value}
    if audit:
        if row is None:
            row = EmployeeModuleAccess(tenant_id=tenant_id, admin_id=target.id)
            db.session.add(row)
        row.overrides = current
        row.version = version + 1
        db.session.add(EmployeeModuleAccessAudit(
            tenant_id=tenant_id, admin_id=target.id, actor_admin_id=actor.id,
            actor_name=(actor.first_name or actor.email or "Company Admin")[:150], changes=audit,
        ))
        db.session.commit()
    return describe_access(target, history=True)
