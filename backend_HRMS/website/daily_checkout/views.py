"""Day-use Assets HTTP API — separate from long-term /assignments and /return-requests."""

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt, jwt_required, verify_jwt_in_request

from ..datetime_utils import isoformat_api
from ..itam.tenancy import it_get, it_query
from ..models.Admin_models import Admin
from ..models.daily_checkout import DailyCheckoutDocument, DailyCheckoutRequest
from ..models.it_models import ITAssetUnit
from ..plan_features import can_access_it_panel, can_access_inventory_panel, has_feature, plan_forbidden_response
from ..tenant_context import current_admin
from . import service as svc
from .service import DailyCheckoutError, serialize_request, serialize_signature
from .state import DEFAULT_HW_TYPES, OPEN_STATUSES

daily_checkout_bp = Blueprint("daily_checkout", __name__)

EMPLOYEE_ENDPOINTS = {
    "daily_checkout.me",
    "daily_checkout.loan_cases",
    "daily_checkout.meta",
    "daily_checkout.upload_signature",
    "daily_checkout.create_request_view",
    "daily_checkout.list_mine",
    "daily_checkout.get_request",
    "daily_checkout.cancel_view",
    "daily_checkout.return_view",
    "daily_checkout.download_document",
    "daily_checkout.acknowledge_view",
}


def _current_admin():
    return current_admin()


def _ok(payload=None, message="OK", code=200):
    body = {"success": True, "message": message}
    if payload:
        body.update(payload)
    return jsonify(body), code


def _err(message, code=400):
    return jsonify({"success": False, "message": message}), code


def _staff_access(*, protected=True):
    from ..module_access import operation_allowed

    claims = get_jwt() or {}
    return any(check(claims) and operation_allowed(module, protected=protected)
               for module, check in (("it", can_access_it_panel), ("inventory", can_access_inventory_panel)))


@daily_checkout_bp.before_request
def _guard():
    if request.method == "OPTIONS":
        return None
    try:
        verify_jwt_in_request()
    except Exception:
        return _err("Unauthorized", 401)
    if not _current_admin():
        return _err("Inactive account", 403)
    if request.endpoint in EMPLOYEE_ENDPOINTS and has_feature("dashboard_my_assets"):
        return None
    if _staff_access(protected=request.method != "GET" or request.endpoint == "daily_checkout.download_document"):
        return None
    return _err("Loan management access required", 403)


def _handle(fn):
    try:
        return fn()
    except DailyCheckoutError as exc:
        from .. import db
        db.session.rollback()
        return _err(exc.message, exc.code)


@daily_checkout_bp.route("/meta", methods=["GET"])
@jwt_required()
def meta():
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    sig = svc.current_signature(admin.id)
    expected = svc.default_expected_return_utc()
    return _ok(
        {
            "hw_types": svc.hardware_types() or list(DEFAULT_HW_TYPES),
            "needs_signature": sig is None,
            "signature": serialize_signature(sig),
            "default_expected_return_at": isoformat_api(expected),
            "open_request": None,
        }
    )


@daily_checkout_bp.route("/me", methods=["GET"])
@jwt_required()
def me():
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    sig = svc.current_signature(admin.id)
    from .cases import policy
    rules = policy()
    rows = svc.list_requests_for_employee(admin.id)
    open_rows = [r for r in rows if r.status in OPEN_STATUSES]
    open_row = open_rows[0] if open_rows else None
    return _ok(
        {
            "needs_signature": sig is None,
            "signature": serialize_signature(sig),
            "open_request": serialize_request(open_row) if open_row else None,
            "policy": rules,
            "open_requests": [serialize_request(r) for r in open_rows],
            "requests": [serialize_request(r) for r in rows],
            "hw_types": svc.hardware_types() or list(DEFAULT_HW_TYPES),
            "default_expected_return_at": isoformat_api(svc.default_expected_return_utc()),
        }
    )


@daily_checkout_bp.route("/signature", methods=["POST"])
@jwt_required()
def upload_signature():
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)

    def _run():
        row = svc.upload_signature(admin, request.files.get("signature") or request.files.get("file"))
        return _ok({"signature": serialize_signature(row)}, "Signature saved", 201)

    return _handle(_run)


@daily_checkout_bp.route("/requests", methods=["POST"])
@jwt_required()
def create_request_view():
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    data = request.get_json(silent=True) or {}

    def _run():
        row = svc.create_request(
            admin,
            hw_type=data.get("hw_type") or data.get("requested_hw_type"),
            notes=data.get("notes") or data.get("requested_notes"),
            items=data.get("items"),
            expected_return_at=data.get("expected_return_at") or data.get("return_by"),
        )
        return _ok({"request": serialize_request(row, include_events=True)}, "Request created", 201)

    return _handle(_run)


@daily_checkout_bp.route("/requests", methods=["GET"])
@jwt_required()
def list_mine():
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    claims = get_jwt() or {}
    if can_access_it_panel(claims):
        rows = svc.list_inbox(request.args.get("status"))
        return _ok({"requests": [serialize_request(r) for r in rows]})
    rows = svc.list_requests_for_employee(admin.id)
    return _ok({"requests": [serialize_request(r) for r in rows]})


@daily_checkout_bp.route("/inbox", methods=["GET"])
@jwt_required()
def inbox():
    from .. import db
    from ..query_utils import ListParams, pagination_for

    status = request.args.get("status")
    if "page" not in request.args and "request_id" not in request.args:
        return _ok({"requests": [serialize_request(r) for r in svc.list_inbox(status)]})
    params = ListParams(page=max(1, request.args.get("page", 1, type=int)), per_page=10,
                        search="", sort="", summary=False)
    from sqlalchemy.orm import selectinload
    query = it_query(DailyCheckoutRequest).options(
        selectinload(DailyCheckoutRequest.cases), selectinload(DailyCheckoutRequest.assignment), selectinload(DailyCheckoutRequest.return_row),
        selectinload(DailyCheckoutRequest.documents))
    if "request_id" in request.args:
        request_id = request.args.get("request_id", type=int)
        if not request_id or request_id < 1:
            return _err("Invalid request ID", 400)
        query = query.filter(DailyCheckoutRequest.id == request_id)
    if status in ("extensions", "incidents"):
        from ..models.loan_case import LoanCase
        from .cases import OPEN
        kind = LoanCase.kind == "extension" if status == "extensions" else LoanCase.kind != "extension"
        query = query.filter(DailyCheckoutRequest.cases.any(db.and_(kind, LoanCase.status.in_(OPEN))))
    elif status:
        query = query.filter(db.func.lower(DailyCheckoutRequest.status) == status.strip().lower())
    page = params.page or 1
    total = query.count()
    rows = query.order_by(DailyCheckoutRequest.id.desc()).offset((page - 1) * 10).limit(10).all()
    return _ok({
        "requests": [serialize_request(r) for r in rows],
        "pagination": pagination_for(params, total) if params.page else None,
    })


@daily_checkout_bp.route("/requests/<int:request_id>", methods=["GET"])
@jwt_required()
def get_request(request_id):
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    row = it_get(DailyCheckoutRequest, request_id)
    if not row:
        return _err("Request not found", 404)
    claims = get_jwt() or {}
    if int(row.requester_admin_id) != int(admin.id) and not _staff_access(protected=False):
        return _err("Access denied", 403)
    return _ok({"request": serialize_request(row, include_events=True)})


@daily_checkout_bp.route("/requests/<int:request_id>/cancel", methods=["POST"])
@jwt_required()
def cancel_view(request_id):
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    data = request.get_json(silent=True) or {}

    def _run():
        row = svc.cancel_request(admin, request_id, data.get("reason"))
        return _ok({"request": serialize_request(row)}, "Request cancelled")

    return _handle(_run)


@daily_checkout_bp.route("/requests/<int:request_id>/approve", methods=["POST"])
@jwt_required()
def approve_view(request_id):
    actor = _current_admin()

    def _run():
        row = svc.approve_request(actor, request_id)
        return _ok({"request": serialize_request(row)}, "Request approved")

    return _handle(_run)


@daily_checkout_bp.route("/requests/<int:request_id>/reject", methods=["POST"])
@jwt_required()
def reject_view(request_id):
    actor = _current_admin()
    data = request.get_json(silent=True) or {}

    def _run():
        row = svc.reject_request(actor, request_id, data.get("reason"))
        return _ok({"request": serialize_request(row)}, "Request rejected")

    return _handle(_run)


@daily_checkout_bp.route("/available-units", methods=["GET"])
@jwt_required()
def available_units():
    from ..it import _serialize_asset_unit, units_for_listing
    from ..query_utils import list_params

    # Search keeps using q / search as before; list_params only adds paging and fields.
    from ..query_utils import ListParams

    params = list_params(search_arg=None)
    if "page" in request.args and not params.page and request.args.get("loan_picker") == "1":
        params = ListParams(page=max(1, request.args.get("page", 1, type=int)), per_page=10, summary=True)
    q = svc.available_daily_units_query(
        request.args.get("hw_type"),
        search=request.args.get("q") or request.args.get("search"),
    )
    rows, pagination = units_for_listing(q, svc.DAILY_UNIT_ORDER, params)
    body = {"units": [_serialize_asset_unit(u, params.summary) for u in rows]}
    if pagination is not None:
        body["pagination"] = pagination
    return _ok(body)


@daily_checkout_bp.route("/requests/<int:request_id>/assign", methods=["POST"])
@jwt_required()
def assign_view(request_id):
    actor = _current_admin()
    data = request.get_json(silent=True) or {}
    devices = data.get("devices")
    unit_id = data.get("asset_unit_id") or data.get("unit_id")
    if not devices and not unit_id:
        return _err("Select at least one inventory unit to assign")

    def _run():
        row = svc.assign_unit(
            actor,
            request_id,
            unit_id,
            data.get("condition_out"),
            accessory_comments=data.get("accessory_comments") or data.get("accessories"),
            remarks=data.get("remarks") or data.get("device_remarks"),
            devices=devices,
        )
        return _ok({"request": serialize_request(row, include_events=True)}, "Asset assigned")

    return _handle(_run)


@daily_checkout_bp.route("/requests/<int:request_id>/return", methods=["POST"])
@jwt_required()
def return_view(request_id):
    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)

    def _run():
        row = svc.request_return(admin, request_id)
        return _ok({"request": serialize_request(row)}, "Return requested")

    return _handle(_run)


@daily_checkout_bp.route("/requests/<int:request_id>/complete-return", methods=["POST"])
@jwt_required()
def complete_return_view(request_id):
    actor = _current_admin()
    data = request.get_json(silent=True) or {}


    def _run():
        row = svc.complete_return(
            actor,
            request_id,
            inspections=data.get("inspections"),
            remarks=data.get("remarks"),
            accessories_received=data.get("accessories_received"),
        )
        result = serialize_request(row, include_events=True)
        message = "Partial return saved. Outstanding devices remain on loan."
        if row.status == "returned":
            message = "Return completed" if result["documents"]["return_ack"] else "Return saved. Receipt pending."
        return _ok({"request": result}, message)

    return _handle(_run)


@daily_checkout_bp.route("/units/<int:unit_id>/daily-pool", methods=["PATCH"])
@jwt_required()
def daily_pool(unit_id):
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return _err("Choose whether to allow loans.")
    enabled = data.get("is_daily_pool")
    if enabled is None:
        enabled = data.get("enabled")
    if not isinstance(enabled, bool):
        return _err("Choose whether to allow loans.")

    def _run():
        unit = svc.set_daily_pool(unit_id, enabled)
        return _ok({"unit": unit}, "Loan assets pool updated")

    return _handle(_run)


@daily_checkout_bp.route("/pool", methods=["GET", "PATCH"])
@jwt_required()
def manage_pool():
    if request.method == "GET":
        return _ok({"units": svc.pool_members()})

    def _run():
        svc.update_pool(request.get_json(silent=True), _current_admin().id)
        return _ok(message="Loan pool saved")

    return _handle(_run)


@daily_checkout_bp.route("/pool-units", methods=["GET"])
@jwt_required()
def pool_units():
    from .. import db
    from ..models.daily_checkout import DailyUnitHold
    q = it_query(ITAssetUnit).filter(
        ~ITAssetUnit.id.in_(db.select(DailyUnitHold.asset_unit_id)),
        ITAssetUnit.assigned_to_admin_id.is_(None),
        db.func.lower(db.func.coalesce(ITAssetUnit.category, "Hardware")).in_(("", "hardware")),
        db.func.lower(db.func.coalesce(ITAssetUnit.status, "")) == "available",
    )
    term = (request.args.get("q") or "").strip()
    candidates = request.args.get("candidates") == "1"
    if candidates:
        if len(term) < 2:
            return _ok({"units": [], "has_more": False})
        q = q.filter(ITAssetUnit.is_daily_pool.isnot(True))
        term = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    if term:
        q = q.filter(db.or_(*(column.ilike(f"%{term}%", escape="!" if candidates else None) for column in
                    (ITAssetUnit.asset_name, ITAssetUnit.unit_code, ITAssetUnit.serial_number,
                     ITAssetUnit.hw_type, ITAssetUnit.brand, ITAssetUnit.project_code, ITAssetUnit.imei1))))
    page = max(1, request.args.get("page", 1, type=int))
    # Sorting full rows with photo JSON can exhaust MySQL's sort buffer (1038).
    rows = q.with_entities(
        ITAssetUnit.id, ITAssetUnit.asset_name, ITAssetUnit.hw_type,
        ITAssetUnit.unit_code, ITAssetUnit.serial_number, ITAssetUnit.is_daily_pool,
        ITAssetUnit.brand, ITAssetUnit.project_code, ITAssetUnit.imei1,
    ).order_by(ITAssetUnit.asset_name, ITAssetUnit.id).offset((page - 1) * 20).limit(21).all()
    return _ok({"units": [svc.pool_summary(u) for u in rows[:20]], "has_more": len(rows) > 20})


@daily_checkout_bp.route("/requests/<int:request_id>/acknowledge", methods=["POST"])
@jwt_required()
def acknowledge_view(request_id):
    actor = _current_admin()
    if not actor:
        return _err("Unauthorized", 401)
    claims = get_jwt() or {}
    row = it_get(DailyCheckoutRequest, request_id)
    if not row:
        return _err("Request not found", 404)
    if int(row.requester_admin_id) != int(actor.id):
        return _err("Access denied", 403)

    def _run():
        updated, created = svc.acknowledge_acceptance(actor, request_id)
        msg = "Acceptance PDF generated" if created else "Acceptance PDF ready"
        return _ok({"request": serialize_request(updated, include_events=True), "created": created}, msg)

    return _handle(_run)


@daily_checkout_bp.route("/requests/<int:request_id>/documents/<string:doc_type>", methods=["GET"])
@jwt_required()
def download_document(request_id, doc_type):
    import os
    from ..module_access import operation_allowed

    admin = _current_admin()
    if not admin:
        return _err("Unauthorized", 401)
    row = it_get(DailyCheckoutRequest, request_id)
    if not row:
        return _err("Request not found", 404)
    claims = get_jwt() or {}
    if int(row.requester_admin_id) != int(admin.id) and not (
        _staff_access()
    ):
        return _err("Access denied", 403)
    if doc_type not in ("acceptance", "accept", "return", "return_ack"):
        return _err("Unknown document type", 404)
    key = "acceptance" if doc_type in ("acceptance", "accept") else "return_ack"
    doc = DailyCheckoutDocument.query.filter_by(request_id=row.id, doc_type=key).first()
    if not doc:
        return _err("Document not found", 404)
    from .pdf_service import _abs, document_download_name

    path = _abs(doc.file_path)
    if not os.path.isfile(path):
        return _err("File missing", 404)
    return send_file(
        path,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=document_download_name(row, key),
    )


@daily_checkout_bp.route("/requests/<int:request_id>/cases", methods=["POST"])
@daily_checkout_bp.route("/cases/<int:case_id>", methods=["POST"])
@daily_checkout_bp.route("/cases/<int:case_id>/<string:attachment>", methods=["GET"])
@jwt_required()
def loan_cases(request_id=None, case_id=None, attachment=None):
    from .cases import handle
    return handle(request_id, case_id, staff=_staff_access(), attachment=attachment)
