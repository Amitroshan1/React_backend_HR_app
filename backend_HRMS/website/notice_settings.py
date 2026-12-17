"""Keep employment terms independent of later changes to new-hire policy."""
from __future__ import annotations

import json
from typing import Optional

_NAMESPACE = "notice"
_LEGACY_DAYS = 30
_DEFAULT_DAYS = 90


def _company_store():
    from . import company_settings
    return company_settings if company_settings.available() else None


def validate_days(value):
    if type(value) is not int or not 1 <= value <= 365:
        raise ValueError("Notice period must be a whole number from 1 to 365 days.")
    return value


def _document(tenant_id):
    # A failed read must never silently become a new contractual default.
    store = _company_store()
    if store is None:
        return {}
    from .models.company_setting import CompanySetting

    row = CompanySetting.query.filter_by(tenant_id=store.settings_tenant_id(tenant_id),
                                         namespace=_NAMESPACE).first()
    return json.loads(row.data) if row else {}


def load_notice_settings(tenant_id: Optional[int] = None) -> dict:
    saved = _document(tenant_id)
    # Older documents always wrote 30 even though admins could not set a default.
    return {"default_days": saved.get("new_hire_days", _DEFAULT_DAYS),
            "by_circle": saved.get("by_circle", {})}


def _norm_circle(value) -> str:
    return " ".join(str(value or "").strip().split()).casefold()


def save_notice_settings(updates: dict, tenant_id: Optional[int] = None, *, admin_id=None) -> dict:
    store = _company_store()
    if store is None:
        raise RuntimeError("Notice settings can only be saved inside the app")
    saved = _document(tenant_id)
    # Freeze the pre-upgrade rules once, without rewriting employee records.
    saved.setdefault("legacy_by_circle", dict(saved.get("by_circle", {})))
    if not isinstance(updates, dict):
        raise ValueError("Invalid notice settings")
    if "default_days" in updates:
        saved["new_hire_days"] = validate_days(updates["default_days"])
    if "by_circle" in updates:
        rules = updates["by_circle"]
        if not isinstance(rules, dict):
            raise ValueError("Invalid circle rules")
        saved["by_circle"] = {name.strip(): validate_days(days)
                              for name, days in rules.items() if name.strip()}
    store.save_settings(_NAMESPACE, store.settings_tenant_id(tenant_id), saved, admin_id=admin_id)
    return load_notice_settings(tenant_id)


def circle_employee_counts(tenant_id: Optional[int] = None) -> dict:
    """How many Admin rows in this tenant sit in each circle (no other tenant)."""
    from .tenant_context import tenant_admin_query

    counts = {}
    for admin in tenant_admin_query(tenant_id).all():
        raw = str(getattr(admin, "circle", None) or "").strip()
        if not raw:
            continue
        counts[_norm_circle(raw)] = counts.get(_norm_circle(raw), 0) + 1
        counts[raw] = counts.get(_norm_circle(raw), 0)
    return counts


def _circle_days(rules, circle):
    key = _norm_circle(circle)
    return next((int(days) for name, days in rules.items() if key and _norm_circle(name) == key), None)


def hiring_policy(circle, tenant_id=None):
    settings = load_notice_settings(tenant_id)
    days = _circle_days(settings["by_circle"], circle)
    return {"days": days or settings["default_days"], "source": "circle" if days else "default"}


def legacy_days(circle, tenant_id):
    saved = _document(tenant_id)
    rules = saved.get("legacy_by_circle", saved.get("by_circle", {}))
    return _circle_days(rules, circle) or _LEGACY_DAYS


def notice_period_days_for(admin=None, circle=None, tenant_id=None):
    if admin is None:
        return hiring_policy(circle, tenant_id)["days"]
    from .tenant_context import tenant_id_for_admin

    return getattr(admin, "notice_period_days", None) or legacy_days(
        getattr(admin, "circle", None), tenant_id or tenant_id_for_admin(admin))


def signup_notice(data, circle, tenant_id):
    days = data.get("notice_period_days")
    if "notice_period_days" in data:
        validate_days(days)
    if data.get("candidate_id"):
        from .ats_service import get_candidate
        offer = get_candidate(int(data["candidate_id"]), tenant_id).offer
        if offer and offer.notice_period_days:
            if (offer.accepted_at or offer.acceptance_token_hash) and days and days != offer.notice_period_days:
                raise ValueError("Notice period must match the issued offer.")
            if days is None or days == offer.notice_period_days:
                return offer.notice_period_days, "offer"
    # Explicit HR terms do not depend on the policy service being available.
    if days is not None and data.get("notice_source") == "custom":
        return days, "custom"
    policy = hiring_policy(circle, tenant_id)
    if days and days != policy["days"]:
        if data.get("notice_source") in ("circle", "default"):
            raise ValueError("Notice policy changed. Refresh and review the new notice period.")
        return days, "custom"
    return policy["days"], policy["source"]


def change_employee_notice(admin, days, actor):
    from . import db
    from .models.Admin_models import AuditLog
    from .models.seperation import Resignation

    previous = notice_period_days_for(admin)
    if previous == validate_days(days):
        return
    # Older resignations did not store their own term.
    Resignation.query.filter_by(admin_id=admin.id, notice_period_days=None).update(
        {Resignation.notice_period_days: previous})
    admin.notice_period_days = days
    db.session.add(AuditLog(action=f"Notice period: {previous} to {days} days",
                            performed_by=actor, target_email=admin.email))
