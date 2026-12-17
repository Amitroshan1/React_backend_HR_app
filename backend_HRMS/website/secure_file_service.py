"""
Production-ready private upload access.

Goals:
  - Block anonymous /static/uploads enumeration (IDOR via guessable names).
  - Keep legitimate HRMS access working via JWT and short-lived signed URLs
    (signed URLs support <img src> / email links without Authorization headers).
  - Dual-resolve files from UPLOADS_ROOT and legacy website/static/uploads.
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes
import os
import re
import time
from typing import Optional, Tuple
from urllib.parse import quote

from flask import current_app, jsonify, request, send_file
from flask_jwt_extended import decode_token, verify_jwt_in_request, get_jwt

from .models.Admin_models import Admin
from .tenant_context import current_admin

# Profile photo filenames: profile_{admin_id}_{emp_slug}.ext
_PROFILE_PHOTO_RE = re.compile(r"^profile_(\d+)_", re.IGNORECASE)
# Profile KYC docs: profile/{admin_id}_{field}_...
_PROFILE_DOC_RE = re.compile(r"^profile/(\d+)_", re.IGNORECASE)

PRIVILEGED_EMP_TYPES = {
    "account",
    "accounts",
    "accountant",
    "hr",
    "human resource",
    "admin",
    "it",
}


def _secret() -> str:
    return (
        current_app.config.get("JWT_SECRET_KEY")
        or current_app.config.get("SECRET_KEY")
        or "change-me"
    )


def file_sign_ttl_seconds() -> int:
    try:
        return max(60, int(current_app.config.get("FILE_SIGN_TTL_SECONDS") or 3600))
    except (TypeError, ValueError):
        return 3600


def normalize_upload_rel(path: str) -> str:
    """Normalize to a relative upload key (no leading static/uploads/)."""
    raw = (path or "").replace("\\", "/").strip()
    if not raw:
        return ""
    # Absolute URL → path
    if raw.startswith("http://") or raw.startswith("https://"):
        try:
            from urllib.parse import urlparse

            raw = urlparse(raw).path or ""
        except Exception:
            pass
    raw = raw.lstrip("/")
    for prefix in ("static/uploads/", "uploads/"):
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
            break
    parts = [p for p in raw.split("/") if p and p not in {".", ".."}]
    return "/".join(parts)


def static_uploads_root() -> str:
    return os.path.abspath(os.path.join(current_app.static_folder or "static", "uploads"))


def private_uploads_root() -> str:
    root = current_app.config.get("UPLOADS_ROOT")
    if root and str(root).strip():
        return os.path.abspath(str(root).strip())
    # Default: backend_HRMS/uploads (sibling of website/)
    return os.path.abspath(os.path.join(current_app.root_path, "..", "uploads"))


def _upload_lookup_keys(rel: str) -> list[str]:
    """Stored keys plus common profile/tenant prefixes used by older rows."""
    from .upload_tenancy import split_tenant_rel

    prefix, inner = split_tenant_rel(rel)
    if inner.startswith("expenses/"):
        # Never substitute a same-named profile document for a missing receipt.
        if prefix is not None:
            return [rel]
        from .upload_tenancy import tenant_upload_rel
        return [rel, tenant_upload_rel(rel)]

    keys = [rel]
    base = rel.rsplit("/", 1)[-1]
    if "/" not in rel:
        keys.append(f"profile/{base}")
    tid = None
    try:
        from .tenant_context import get_current_tenant_id

        tid = get_current_tenant_id()
    except Exception:
        tid = None
    if tid not in (None, ""):
        try:
            tid = int(tid)
        except (TypeError, ValueError):
            tid = None
    if tid is not None:
        keys.append(f"tenants/{tid}/{rel}")
        keys.append(f"tenants/{tid}/profile/{base}")
        if rel.startswith("profile/"):
            keys.append(f"tenants/{tid}/{rel}")
    seen = []
    for key in keys:
        if key and key not in seen and ".." not in key.split("/"):
            seen.append(key)
    return seen


def resolve_upload_abs_path(rel: str) -> Optional[str]:
    """
    Find file on disk. Checks private UPLOADS_ROOT first, then legacy static/uploads.
    Returns absolute path or None.
    """
    rel = normalize_upload_rel(rel)
    if not rel or ".." in rel.split("/"):
        return None

    priv = private_uploads_root()
    static_root = static_uploads_root()
    candidates = []
    for key in _upload_lookup_keys(rel):
        parts = key.split("/")
        candidates.append(os.path.join(priv, *parts))
        candidates.append(os.path.join(static_root, *parts))

    for abs_path in candidates:
        abs_path = os.path.abspath(abs_path)
        # Containment check
        if not (
            abs_path.startswith(priv + os.sep)
            or abs_path.startswith(static_root + os.sep)
            or abs_path == priv
            or abs_path == static_root
        ):
            continue
        if os.path.isfile(abs_path):
            return abs_path

    from .upload_tenancy import split_tenant_rel
    if split_tenant_rel(rel)[1].startswith("expenses/"):
        return None

    # Last resort: find the stored filename under this tenant's upload folders.
    found = _find_upload_by_basename(rel.rsplit("/", 1)[-1], priv, static_root)
    if found:
        return found
    return None


def _safe_under_root(abs_path: str, priv: str, static_root: str) -> bool:
    abs_path = os.path.abspath(abs_path)
    return (
        abs_path.startswith(priv + os.sep)
        or abs_path.startswith(static_root + os.sep)
        or abs_path == priv
        or abs_path == static_root
    )


def _find_upload_by_basename(base: str, priv: str, static_root: str) -> Optional[str]:
    """Match upload_docs filenames that were stored without their folder prefix."""
    base = (base or "").strip()
    if not base or base in {".", ".."} or "/" in base or "\\" in base:
        return None
    tid = None
    try:
        from .tenant_context import get_current_tenant_id

        tid = get_current_tenant_id()
        if tid not in (None, ""):
            tid = int(tid)
    except Exception:
        tid = None
    dirs = [
        os.path.join(priv, "profile"),
        os.path.join(static_root, "profile"),
        priv,
        static_root,
    ]
    if tid is not None:
        dirs.extend(
            [
                os.path.join(priv, "tenants", str(tid), "profile"),
                os.path.join(static_root, "tenants", str(tid), "profile"),
                os.path.join(priv, "tenants", str(tid)),
                os.path.join(static_root, "tenants", str(tid)),
            ]
        )
    stem = os.path.splitext(base)[0]
    for folder in dirs:
        if not os.path.isdir(folder):
            continue
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if name != base and not name.startswith(stem):
                continue
            abs_path = os.path.join(folder, name)
            if os.path.isfile(abs_path) and _safe_under_root(abs_path, priv, static_root):
                return os.path.abspath(abs_path)
    return None


def is_privileged_admin(admin: Optional[Admin], claims: Optional[dict] = None) -> bool:
    if not admin:
        return False
    emp = (getattr(admin, "emp_type", None) or "").strip().lower()
    if emp in PRIVILEGED_EMP_TYPES:
        return True
    try:
        from .plan_features import can_access_accounts_panel, is_org_admin

        c = claims or {}
        return bool(is_org_admin(c) or can_access_accounts_panel(c))
    except Exception:
        return False


def _admin_from_jwt() -> Tuple[Optional[Admin], Optional[dict], Optional[tuple]]:
    """Return (admin, claims, error_response)."""
    try:
        verify_jwt_in_request(optional=False)
    except Exception:
        return None, None, (jsonify({"success": False, "message": "Unauthorized"}), 401)
    claims = get_jwt() or {}
    admin = current_admin()
    if not admin:
        return None, claims, (jsonify({"success": False, "message": "Unauthorized user"}), 401)
    return admin, claims, None


def try_admin_from_optional_jwt() -> Tuple[Optional[Admin], Optional[dict]]:
    try:
        verify_jwt_in_request(optional=True)
        claims = get_jwt() or {}
        if not claims:
            return None, None
        return current_admin(), claims
    except Exception:
        return None, None


def authorize_upload_access(admin: Admin, rel: str, claims: Optional[dict] = None) -> Tuple[bool, str]:
    """
    Return (allowed, reason).
    Legitimate in-app roles keep access; anonymous callers never reach here.
    """
    rel = normalize_upload_rel(rel)
    if not rel:
        return False, "Invalid path"

    from .upload_tenancy import split_tenant_rel, upload_in_admin_tenant

    # Company boundary first: privileged roles only see their own tenant's files.
    if not upload_in_admin_tenant(admin, rel):
        return False, "Access denied"
    # Folder rules match the path inside the tenant folder; rows store the full path.
    full_rel = rel
    _, rel = split_tenant_rel(rel)

    privileged = is_privileged_admin(admin, claims)
    from .module_access import has_company_admin_access, operation_allowed, role_default
    from .plan_features import can_access_accounts_panel, can_access_finance_panel, can_access_hr_operations, can_access_inventory_panel, can_access_it_panel

    can_access_payroll_files = any(
        (has_company_admin_access(admin) or role_default(admin, module))
        and operation_allowed(module, protected=True)
        for module in ("account", "finance", "hr")
    )

    # --- Payslips / Form16 / Tax (mirror Accounts.serve_uploaded_file) ---
    if rel.startswith("payslips/"):
        from .models.news_feed import PaySlip
        from .sensitive_data_auth import require_sensitive_for_employee

        payslip = PaySlip.query.filter_by(file_path=full_rel).first()
        if not payslip:
            # Allow privileged browse of orphan files; deny others
            return (True, "ok") if can_access_payroll_files else (False, "Payslip not found")
        if not can_access_payroll_files and payslip.admin_id != admin.id:
            return False, "Access denied"
        blocked = require_sensitive_for_employee(admin, payslip.admin_id)
        if blocked:
            return False, "Sensitive verification required"
        return True, "ok"

    if rel.startswith("form16/"):
        from .models.news_feed import Form16
        from .sensitive_data_auth import require_sensitive_for_employee

        row = Form16.query.filter_by(file_path=full_rel).first()
        if row:
            if not can_access_payroll_files and row.admin_id != admin.id:
                return False, "Access denied"
            blocked = require_sensitive_for_employee(admin, row.admin_id)
            if blocked:
                return False, "Sensitive verification required"
        elif not can_access_payroll_files:
            return False, "Access denied"
        return True, "ok"

    if rel.startswith("tax_declarations/"):
        from .models.employee_tax_declaration import TaxDeclarationDocument
        from .tenant_context import admin_id_in_tenant
        from .sensitive_data_auth import require_sensitive_for_employee

        doc = TaxDeclarationDocument.query.filter_by(file_path=full_rel).first()
        decl = doc.declaration if doc else None
        if not decl or not admin_id_in_tenant(decl.admin_id):
            return False, "File not found"
        if decl.admin_id != admin.id:
            return (True, "ok") if can_access_payroll_files else (False, "Access denied")
        if require_sensitive_for_employee(admin, decl.admin_id):
            return False, "Sensitive verification required"
        return True, "ok"

    if rel.startswith("signatures/"):
        parts = rel.split("/")
        if len(parts) >= 2 and parts[1].isdigit():
            owner_id = int(parts[1])
            if privileged or admin.id == owner_id:
                return True, "ok"
        return False, "Access denied"

    if rel.startswith("daily_checkout/"):
        parts = rel.split("/")
        if can_access_it_panel(claims) and operation_allowed("it", protected=True):
            return True, "ok"
        if len(parts) >= 2 and parts[1].isdigit():
            from .models.daily_checkout import DailyCheckoutRequest

            req = DailyCheckoutRequest.query.get(int(parts[1]))
            if req and int(req.requester_admin_id) == int(admin.id):
                return True, "ok"
        return False, "Access denied"

    # --- Profile KYC docs ---
    m_doc = _PROFILE_DOC_RE.match(rel)
    if m_doc:
        owner_id = int(m_doc.group(1))
        if privileged or admin.id == owner_id:
            return True, "ok"
        return False, "Access denied"

    # --- Profile photos (org directory: any logged-in user) ---
    base = rel.split("/")[-1]
    m_photo = _PROFILE_PHOTO_RE.match(base)
    if m_photo and "/" not in rel.rstrip(base).strip("/"):
        return True, "ok"
    if rel.startswith("profile/") and not m_doc:
        # other files under profile/
        return (True, "ok") if privileged else (False, "Access denied")

    # --- Expenses / policies / news-style public-ish company docs ---
    if rel.startswith("inventory_purchase/"):
        from .inventory_purchase import _can_manager_act, _normalize_source, _parse_attachments
        from .models.inventory_purchase_request import InventoryPurchaseRequest
        from .tenant_context import tenant_id_for_admin

        rows = InventoryPurchaseRequest.query.filter_by(tenant_id=tenant_id_for_admin(admin)).filter(
            InventoryPurchaseRequest.attachments_json.contains(full_rel, autoescape=True),
        )
        for row in rows:
            if not any(normalize_upload_rel(item.get("path")) == full_rel for item in _parse_attachments(row.attachments_json)):
                continue
            module = _normalize_source(row.source)
            stock_check = can_access_it_panel if module == "it" else can_access_inventory_panel
            if (row.requested_by_admin_id == admin.id and operation_allowed(module, protected=True)) or _can_manager_act(admin, row):
                return True, "ok"
            if (stock_check(claims) and operation_allowed(module, protected=True)) or (
                can_access_finance_panel(claims) and operation_allowed("finance", protected=True)
            ):
                return True, "ok"
        return False, "Access denied"

    if rel.lower().startswith("expenses/"):
        from .models.expense import ExpenseClaimHeader, ExpenseLineItem
        from .expense_utils import claim_attachment_keys
        from .tenant_context import tenant_admin_ids, tenant_id_for_admin
        names = claim_attachment_keys(full_rel)
        owners = ExpenseClaimHeader.query.join(ExpenseLineItem).filter(
            ExpenseLineItem.Attach_file.in_(names),
            ExpenseClaimHeader.admin_id.in_(tenant_admin_ids(tenant_id_for_admin(admin))),
        ).all()
        if not owners:
            return False, "Receipt not found"
        if ((can_access_accounts_panel(claims) and operation_allowed("account", protected=True))
                or (can_access_finance_panel(claims) and operation_allowed("finance", protected=True))
                or has_company_admin_access(admin)):
            return True, "ok"
        from .manager import _is_manager_for_target
        if all(row.admin_id == admin.id or _is_manager_for_target(admin, row.admin) for row in owners):
            return True, "ok"
        return False, "Access denied"

    if rel.startswith("policies/"):
        return True, "ok"

    # News feed attachments often stored as bare filename or news/...
    if rel.startswith("news/") or rel.startswith("news_feed/"):
        return True, "ok"

    # --- Sensitive HR-only ---
    if rel.startswith(("noc/", "noc_department/", "noc_applications/", "ex_employee_docs/")):
        allow_hr = can_access_hr_operations(claims) and operation_allowed("hr", protected=True)
        return (True, "ok") if allow_hr else (False, "Access denied")

    if rel.startswith(("assessment_selfies/", "assessment_recordings/", "assessment/")):
        emp = (getattr(admin, "emp_type", None) or "").strip().lower()
        if emp in ("hr", "human resource", "admin") or privileged:
            return True, "ok"
        return False, "Access denied"

    # Legacy links obey the same inbox permissions as the department views.
    if rel.lower().startswith("queries/"):
        from .models.query import Query
        from .query import _parse_query_attachments, _tenant_queries, query_visibility_filter
        from .tenant_context import tenant_id_for_admin

        filename = rel.split("/", 1)[1]
        if not filename or "/" in filename:
            return False, "Access denied"
        rows = _tenant_queries(tenant_id_for_admin(admin)).filter(
            query_visibility_filter(admin, admin_oversight=True), Query.photo.contains(filename, autoescape=True),
        )
        return (True, "ok") if any(filename in _parse_query_attachments(row.photo) for row in rows) else (False, "Access denied")

    if rel.startswith(("itam/inventory/", "itam/units/", "itam/parcels/")):
        from .plan_features import can_access_it_or_inventory_panel

        if can_access_it_or_inventory_panel(claims):
            return True, "ok"

    # Unknown prefix: privileged only (same as Accounts /file/)
    if privileged:
        return True, "ok"
    # Bare filenames under uploads (legacy photos already handled; other bare files)
    if "/" not in rel:
        # Treat as potentially public org media for authenticated users (news images etc.)
        return True, "ok"
    return False, "Access denied"


def _sign_payload(rel: str, exp: int) -> str:
    msg = f"{normalize_upload_rel(rel)}|{exp}".encode("utf-8")
    return hmac.new(_secret().encode("utf-8"), msg, hashlib.sha256).hexdigest()


def make_signature(rel: str, exp: Optional[int] = None) -> Tuple[str, int]:
    rel = normalize_upload_rel(rel)
    if exp is None:
        exp = int(time.time()) + file_sign_ttl_seconds()
    return _sign_payload(rel, exp), exp


def verify_signature(rel: str, exp: str | int, sig: str) -> bool:
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return False
    if exp_i < int(time.time()):
        return False
    expected = _sign_payload(rel, exp_i)
    return hmac.compare_digest(expected, (sig or "").strip())


def build_signed_file_url(rel: str, ttl: Optional[int] = None) -> str:
    """
    Relative URL usable in <img src> / <a href> without JWT header.
    Points at /api/files/signed/... so nginx can proxy API only.
    """
    rel = normalize_upload_rel(rel)
    if not rel:
        return ""
    ttl = ttl if ttl is not None else file_sign_ttl_seconds()
    exp = int(time.time()) + int(ttl)
    sig, exp = make_signature(rel, exp)
    # Encode path segments but keep slashes
    encoded = "/".join(quote(p, safe="") for p in rel.split("/"))
    return f"/api/files/signed/{encoded}?exp={exp}&sig={sig}"


def build_auth_file_url(rel: str) -> str:
    """JWT-bearing fetch URL (frontend adds Authorization)."""
    rel = normalize_upload_rel(rel)
    if not rel:
        return ""
    encoded = "/".join(quote(p, safe="") for p in rel.split("/"))
    return f"/api/files/content/{encoded}"


def file_requires_current_access(rel: str) -> bool:
    from .upload_tenancy import split_tenant_rel

    _, inner = split_tenant_rel(rel)
    return inner.lower().startswith("queries/") or inner.startswith((
        "payslips/", "form16/", "tax_declarations/", "signatures/", "daily_checkout/",
        "inventory_purchase/", "noc/", "noc_department/", "noc_applications/", "ex_employee_docs/",
    ))


def secure_public_url_for_upload(rel_or_url: str) -> str:
    """
    Convert a stored path or legacy /static/uploads/... URL into a signed URL.
    Safe to embed in JSON API responses for photos and displayable media.
    """
    rel = normalize_upload_rel(rel_or_url)
    if not rel:
        return ""
    return build_signed_file_url(rel)


def guess_mimetype(abs_path: str) -> str:
    mt, _ = mimetypes.guess_type(abs_path)
    return mt or "application/octet-stream"


def send_resolved_upload(rel: str, as_attachment: bool = False):
    abs_path = resolve_upload_abs_path(rel)
    if not abs_path:
        return jsonify({"success": False, "message": "File not found"}), 404

    name = os.path.basename(abs_path)
    return send_file(
        abs_path,
        mimetype=guess_mimetype(abs_path),
        as_attachment=as_attachment,
        download_name=name,
        conditional=True,
    )


def serve_upload_with_request_auth(rel: str):
    """
    Serve upload if request has valid signature OR valid JWT with authorization.
    Used by /api/files/* and protected /static/uploads/*.
    """
    rel = normalize_upload_rel(rel)
    if not rel:
        return jsonify({"success": False, "message": "Invalid file path"}), 400

    exp = request.args.get("exp")
    sig = request.args.get("sig")
    if exp and sig and verify_signature(rel, exp, sig) and not file_requires_current_access(rel):
        return send_resolved_upload(rel)

    admin, claims, err = _admin_from_jwt()
    if err:
        # Soft message for browsers hitting static URL without login
        return err
    ok, reason = authorize_upload_access(admin, rel, claims)
    if not ok:
        return jsonify({"success": False, "message": reason or "Access denied"}), 403
    return send_resolved_upload(rel)
