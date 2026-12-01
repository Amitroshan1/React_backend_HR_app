"""
Helper utilities for ManagerContact: resolve emails from admin_id, exclude applicant for self-approval prevention.
"""
from sqlalchemy import func, or_

from .models.manager_model import ManagerContact
from .tenant_context import (
    DEFAULT_TENANT_ID,
    get_admin_in_tenant,
    tenant_id_for_admin,
    tenant_manager_contacts,
)


def manager_contacts_for(admin):
    """ManagerContact query limited to the employee's tenant."""
    return tenant_manager_contacts(tenant_id_for_admin(admin))


def find_manager_contact(admin):
    """Employee-specific row (user_email) first, else the circle + emp_type group row."""
    if not admin:
        return None
    contacts = manager_contacts_for(admin)
    contact = None
    if getattr(admin, "email", None):
        contact = contacts.filter_by(user_email=admin.email).first()
    if not contact:
        contact = manager_contacts_for(admin).filter_by(
            circle_name=admin.circle,
            user_type=admin.emp_type,
        ).first()
    return contact


def _contact_tenant_id(contact):
    tid = getattr(contact, "tenant_id", None)
    return int(tid) if tid is not None else DEFAULT_TENANT_ID


def _norm_circle(value):
    return (value or "").strip().lower()


def _norm_email(value):
    return (value or "").strip().lower()


def _emp_type_canon(value):
    """
    Map common role labels to one bucket so e.g. HR, Human Resource, Human Resources match
    manager_contacts.user_type and admins.emp_type even when wording differs.
    """
    t = (value or "").strip().lower().replace("-", " ")
    t = " ".join(t.split())
    if t in ("hr", "human resource", "human resources"):
        return "hr"
    if t in ("account", "accounts", "accountant"):
        return "accounts"
    return t


def circles_equivalent(a, b):
    return _norm_circle(a) == _norm_circle(b)


def emp_types_equivalent(a, b):
    return _emp_type_canon(a) == _emp_type_canon(b)


def _it_family(value):
    """IT and Inventory share one approval chain. Inventory is not its own master department."""
    t = _emp_type_canon(value)
    if t in ("it", "it department", "information technology", "inventory"):
        return "it"
    return t


def emp_types_share_manager_chain(a, b):
    """Same department, or IT/Inventory, which HR assigns under one chain."""
    if emp_types_equivalent(a, b):
        return True
    return _it_family(a) == _it_family(b) == "it"


def manager_scope_matches_contact(manager_admin, contact):
    """
    Strict manager scope check:
    - manager's Admin.circle must match ManagerContact.circle_name
    - manager's Admin.emp_type must match ManagerContact.user_type (canonical)
    - if ManagerContact.user_email is set, it must match manager email
    """
    if not manager_admin or not contact:
        return False
    if not circles_equivalent(getattr(manager_admin, "circle", None), getattr(contact, "circle_name", None)):
        return False
    if not emp_types_equivalent(getattr(manager_admin, "emp_type", None), getattr(contact, "user_type", None)):
        return False
    contact_user_email = _norm_email(getattr(contact, "user_email", None))
    if contact_user_email:
        return contact_user_email == _norm_email(getattr(manager_admin, "email", None))
    return True


def _linked_manager_admin(contact, admin_id):
    """Resolve L1/L2/L3 admin in the contact tenant, including a same-tenant Session.get fallback."""
    admin = get_admin_in_tenant(admin_id, _contact_tenant_id(contact))
    if admin:
        return admin
    try:
        from . import db
        from .models.Admin_models import Admin

        admin = db.session.get(Admin, int(admin_id))
    except (TypeError, ValueError):
        return None
    if not admin:
        return None
    if tenant_id_for_admin(admin) != _contact_tenant_id(contact):
        return None
    return admin


def contact_has_other_manager(contact, employee):
    """
    True when L1/L2/L3 names someone other than the employee.

    A linked admin counts even when that admin has no email: approval is by id.
    The employee's own id or email never counts (no self-approval).
    """
    if not contact or not employee:
        return False
    self_id = getattr(employee, "id", None)
    self_email = _norm_email(getattr(employee, "email", None))
    for level in ("l1", "l2", "l3"):
        admin_id = getattr(contact, f"{level}_admin_id", None)
        if not admin_id or admin_id == self_id:
            continue
        admin = _linked_manager_admin(contact, admin_id)
        if not admin:
            continue
        if self_email and _norm_email(admin.email) == self_email:
            continue
        return True
    return False


def reporting_manager_detail(contact, employee=None):
    """First assigned manager: L1, then L2, then L3. Used on dashboard and profile."""
    if not contact:
        return None
    self_id = getattr(employee, "id", None) if employee is not None else None
    self_email = _norm_email(getattr(employee, "email", None)) if employee is not None else ""
    for level in ("l1", "l2", "l3"):
        detail = get_manager_detail(contact, level)
        if not detail.get("id"):
            continue
        if self_id and detail["id"] == self_id:
            continue
        if self_email and _norm_email(detail.get("email")) == self_email:
            continue
        return detail
    return None


def _circle_key_clause():
    return func.lower(func.trim(func.coalesce(ManagerContact.circle_name, "")))


def _contacts_for_circle(admin, circle_key):
    if not circle_key:
        return []
    return manager_contacts_for(admin).filter(_circle_key_clause() == circle_key).all()


def _split_specific_and_group(rows, target_email):
    specific = []
    groups = []
    for row in rows:
        email = _norm_email(row.user_email)
        if target_email and email == target_email:
            specific.append(row)
        elif not (row.user_email or "").strip():
            groups.append(row)
    return specific, groups


def _first_serving(rows, employee, target_email):
    """Employee-specific row first, then the circle/department group row. Skip empty rows."""
    specific, groups = _split_specific_and_group(rows, target_email)
    preferred_circle = _norm_circle(getattr(employee, "circle", None))
    serving = [row for row in specific + groups if contact_has_other_manager(row, employee)]
    if preferred_circle:
        for row in serving:
            if _norm_circle(row.circle_name) == preferred_circle:
                return row
    return serving[0] if serving else None


def _first_legacy(rows, target_email):
    """Previous lookup: specific row, else group row, even when no manager is filled in."""
    specific, groups = _split_specific_and_group(rows, target_email)
    if specific:
        return specific[0]
    return groups[0] if groups else None


def resolve_manager_contact_for_employee(target_admin):
    """
    Find ManagerContact for an employee.

    Prefer a row that actually names another person as L1/L2/L3:
    1. Same circle + department, employee-specific row, else the group row.
    2. An employee-specific row for this email when circle/department on the
       profile no longer match the row HR saved (blank circle, circle changed).
    3. Same circle under the shared IT/Inventory chain, when the exact
       department has no manager. Inventory is not a master department, so
       HR assigns that chain as IT.
    An empty employee-specific row must not hide a group row that has a manager.
    """
    if not target_admin:
        return None
    circle_key = _norm_circle(getattr(target_admin, "circle", None))
    emp_type = (getattr(target_admin, "emp_type", None) or "").strip()
    target_email = _norm_email(getattr(target_admin, "email", None))

    exact = []
    if circle_key and emp_type:
        exact = [
            row for row in _contacts_for_circle(target_admin, circle_key)
            if emp_types_equivalent(row.user_type, emp_type)
        ]
        serving = _first_serving(exact, target_admin, target_email)
        if serving:
            return serving

    if circle_key and emp_type:
        related = [
            row for row in _contacts_for_circle(target_admin, circle_key)
            if emp_types_share_manager_chain(row.user_type, emp_type)
            and not emp_types_equivalent(row.user_type, emp_type)
        ]
        serving = _first_serving(related, target_admin, target_email)
        if serving:
            return serving

    if target_email:
        emailed = manager_contacts_for(target_admin).filter(
            func.lower(func.trim(func.coalesce(ManagerContact.user_email, ""))) == target_email
        ).all()
        serving = _first_serving(emailed, target_admin, target_email)
        if serving:
            return serving

    if not circle_key and emp_type:
        pooled = [
            row for row in manager_contacts_for(target_admin).all()
            if not (row.user_email or "").strip()
            and emp_types_share_manager_chain(row.user_type, emp_type)
            and contact_has_other_manager(row, target_admin)
        ]
        if len(pooled) == 1:
            return pooled[0]

    if exact:
        return _first_legacy(exact, target_email)
    return None


def _resolve_email_from_contact(contact, level):
    """Get email for L1/L2/L3 from linked Admin only."""
    admin_id = getattr(contact, f"{level}_admin_id", None)
    if not admin_id:
        return ""
    admin = _linked_manager_admin(contact, admin_id)
    if admin and admin.email:
        return (admin.email or "").strip()
    return ""


def get_manager_emails(contact, exclude_email=None):
    """
    Return list of manager emails from ManagerContact (via l*_admin_id -> Admin.email).
    Excludes exclude_email (applicant) to prevent self-approval.
    """
    if not contact:
        return []
    emails = []
    for level in ("l1", "l2", "l3"):
        email = _resolve_email_from_contact(contact, level)
        if email and _norm_email(email) != _norm_email(exclude_email):
            emails.append(email)
    return list(dict.fromkeys(emails))


def is_manager_in_contact(contact, admin_or_email):
    """
    Check if admin (or email string) is L1/L2/L3 in this contact.

    An Admin matches by id only, and only within the contact's tenant: emails are
    unique per tenant, so an email match could point at another company's manager.
    """
    if not contact:
        return False
    if hasattr(admin_or_email, "id") and getattr(admin_or_email, "id", None):
        if tenant_id_for_admin(admin_or_email) != _contact_tenant_id(contact):
            return False
        aid = admin_or_email.id
        return any(
            getattr(contact, f"{level}_admin_id", None) == aid for level in ("l1", "l2", "l3")
        )
    email = (admin_or_email or "").strip()
    if not email:
        return False
    emails = [e.lower() for e in get_manager_emails(contact)]
    return email.lower() in emails


def get_manager_detail(contact, level):
    """
    Get {id, name, email, mobile} for L1/L2/L3 from linked Admin only.
    Inactive/exited admins are not surfaced.
    """
    admin_id = getattr(contact, f"{level}_admin_id", None)
    if admin_id:
        admin = _linked_manager_admin(contact, admin_id)
        if admin and getattr(admin, "is_active", True) and not getattr(admin, "is_exited", False):
            return {
                "id": admin.id,
                "name": (admin.first_name or admin.email or ""),
                "email": (admin.email or "").strip(),
                "mobile": (admin.mobile or "").strip(),
            }

    return {
        "id": None,
        "name": "",
        "email": "",
        "mobile": "",
    }


def user_has_manager_access(admin):
    """
    Return True if admin is configured as L1/L2/L3 on any ManagerContact row (l*_admin_id only).

    Authorization for each employee is enforced separately via resolve_manager_contact_for_employee
    + is_manager_in_contact.
    """
    if not admin:
        return False
    admin_id = getattr(admin, "id", None)
    if not admin_id:
        return False
    rows = manager_contacts_for(admin).filter(
        or_(
            ManagerContact.l1_admin_id == admin_id,
            ManagerContact.l2_admin_id == admin_id,
            ManagerContact.l3_admin_id == admin_id,
        )
    ).all()
    if not rows:
        return False
    # Manager panel access is assignment-based: if user is linked as L1/L2/L3 in any
    # ManagerContact row, grant manager access. Per-employee authorization still uses
    # resolve_manager_contact_for_employee + is_manager_in_contact.
    return True


def manager_can_view_nhq_engineering_team_attendance(manager_admin):
    """NHQ + Engineering managers only: team attendance tab on Manager panel."""
    if not manager_admin:
        return False
    return circles_equivalent(
        getattr(manager_admin, "circle", None), "NHQ"
    ) and emp_types_equivalent(
        getattr(manager_admin, "emp_type", None), "Engineering"
    )
