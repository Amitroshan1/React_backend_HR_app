"""Authenticated / signed file download API."""

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt

from .models.Admin_models import Admin
from .secure_file_service import (
    authorize_upload_access,
    build_signed_file_url,
    file_requires_current_access,
    normalize_upload_rel,
    send_resolved_upload,
    verify_signature,
)
from .tenant_context import current_admin
from .upload_tenancy import split_tenant_rel

files_bp = Blueprint("files", __name__)


def _current_admin():
    claims = get_jwt() or {}
    return current_admin(), claims


@files_bp.route("/signed/<path:relative_path>", methods=["GET"])
def serve_signed_file(relative_path):
    """
    Short-lived HMAC URL for <img src> / email links (no Authorization header).
    Query: exp=<unix>&sig=<hex>
    """
    rel = normalize_upload_rel(relative_path)
    exp = request.args.get("exp")
    sig = request.args.get("sig")
    if not exp or not sig or not verify_signature(rel, exp, sig):
        return jsonify({"success": False, "message": "Invalid or expired file link"}), 401
    if file_requires_current_access(rel):
        from .secure_file_service import _admin_from_jwt

        admin, claims, error = _admin_from_jwt()
        if error:
            return error
        allowed, reason = authorize_upload_access(admin, rel, claims)
        if not allowed:
            return jsonify(success=False, message=reason), 403
    return send_resolved_upload(rel)


@files_bp.route("/content/<path:relative_path>", methods=["GET"])
@jwt_required()
def serve_content_file(relative_path):
    """JWT download — same auth rules as Accounts /file/ for payslips etc."""
    admin, claims = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    rel = normalize_upload_rel(relative_path)
    _, inner = split_tenant_rel(rel)

    # Sensitive OTP for own payslip/form16/tax (parity with Accounts.serve_uploaded_file)
    if inner.startswith(("payslips/", "form16/", "tax_declarations/")):
        from .sensitive_data_auth import require_sensitive_for_employee
        from .models.news_feed import PaySlip, Form16

        target_id = admin.id
        if inner.startswith("payslips/"):
            row = PaySlip.query.filter_by(file_path=rel).first()
            if row:
                target_id = row.admin_id
        elif inner.startswith("form16/"):
            row = Form16.query.filter_by(file_path=rel).first()
            if row:
                target_id = row.admin_id
        elif inner.startswith("tax_declarations/"):
            parts = inner.split("/")
            if len(parts) >= 2 and parts[1].isdigit():
                target_id = None
                from .models.employee_tax_declaration import EmployeeTaxDeclaration

                decl = EmployeeTaxDeclaration.query.get(int(parts[1]))
                if decl:
                    target_id = decl.admin_id
        if target_id is not None:
            blocked = require_sensitive_for_employee(admin, target_id)
            if blocked:
                return blocked

    ok, reason = authorize_upload_access(admin, rel, claims)
    if not ok:
        return jsonify({"success": False, "message": reason or "Access denied"}), 403
    return send_resolved_upload(rel)


@files_bp.route("/sign", methods=["POST"])
@jwt_required()
def mint_signed_url():
    """Mint a signed URL for a path the caller is allowed to access."""
    admin, claims = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    data = request.get_json(silent=True) or {}
    rel = normalize_upload_rel(data.get("path") or data.get("file_path") or "")
    if not rel:
        return jsonify({"success": False, "message": "path is required"}), 400
    ok, reason = authorize_upload_access(admin, rel, claims)
    if not ok:
        return jsonify({"success": False, "message": reason or "Access denied"}), 403
    ttl = data.get("ttl")
    try:
        ttl_i = int(ttl) if ttl is not None else None
    except (TypeError, ValueError):
        ttl_i = None
    url = build_signed_file_url(rel, ttl=ttl_i)
    return jsonify({"success": True, "url": url, "path": rel}), 200


@files_bp.route("/resolve", methods=["GET"])
@jwt_required()
def resolve_legacy_static_path():
    """
    Convert legacy /static/uploads/... to a signed URL for the current user.
    Helps frontends that still hold old paths.
    """
    admin, claims = _current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    raw = (request.args.get("path") or "").strip()
    rel = normalize_upload_rel(raw)
    if not rel:
        return jsonify({"success": False, "message": "path is required"}), 400
    ok, reason = authorize_upload_access(admin, rel, claims)
    if not ok:
        return jsonify({"success": False, "message": reason or "Access denied"}), 403
    return jsonify({"success": True, "url": build_signed_file_url(rel), "path": rel}), 200
