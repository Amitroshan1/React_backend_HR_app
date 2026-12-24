"""Day-use Assets business logic. Does not call long-term assignment APIs."""

from __future__ import annotations

import hashlib
import os
import uuid
from datetime import datetime, time, timedelta, timezone

from flask import current_app
from sqlalchemy.exc import IntegrityError

from .. import db
from ..datetime_utils import IST, isoformat_api, utc_now
from ..manager_utils import get_manager_emails, resolve_manager_contact_for_employee
from ..models.Admin_models import Admin
from ..models.daily_checkout import (
    DailyCheckoutAssignment,
    DailyCheckoutDocument,
    DailyCheckoutEvent,
    DailyCheckoutOutbox,
    DailyCheckoutRequest,
    DailyCheckoutReturn,
    DailyEmployeeOpenHold,
    DailyUnitHold,
    EmployeeSignature,
)
from ..models.it_models import ITAssetUnit
from ..notification_service import record_notification, resolve_reminders
from ..itam.tenancy import it_get, it_query, it_tenant_clause
from ..plan_features import is_inventory_department, is_it_department
from ..tenant_context import tenant_admin_query, tenant_id_for_admin
from .state import (
    DEFAULT_HW_TYPES,
    IT_COMPLETE_RETURN_FROM,
    OPEN_STATUSES,
    can_employee_cancel,
    can_employee_request_return,
    can_transition,
)

STATUS_DAILY_OUT = "daily_out"
DOC_ACCEPTANCE = "acceptance"
DOC_RETURN = "return_ack"


class DailyCheckoutError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.message = message
        self.code = code


def _uploads_root():
    root = (current_app.config.get("UPLOADS_ROOT") or "").strip()
    if root:
        return root
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "uploads")


def default_expected_return_utc(now_utc=None):
    """Same IST calendar day; default hour from config; if already past, 23:59 IST."""
    raw = now_utc or utc_now()
    if raw.tzinfo is None:
        aware = raw.replace(tzinfo=timezone.utc)
    else:
        aware = raw.astimezone(timezone.utc)
    ist = aware.astimezone(IST)
    try:
        hour = int(current_app.config.get("DAILY_CHECKOUT_RETURN_HOUR") or 18)
    except (TypeError, ValueError):
        hour = 18
    try:
        minute = int(current_app.config.get("DAILY_CHECKOUT_RETURN_MINUTE") or 0)
    except (TypeError, ValueError):
        minute = 0
    hour = min(23, max(0, hour))
    minute = min(59, max(0, minute))
    local_end = datetime.combine(ist.date(), time(hour, minute), tzinfo=IST)
    if ist >= local_end:
        local_end = datetime.combine(ist.date(), time(23, 59), tzinfo=IST)
    return local_end.astimezone(timezone.utc).replace(tzinfo=None)


def parse_expected_return_at(raw, *, now_utc=None, extension=False):
    """
    Parse employee-chosen return datetime.
    Accepts ISO strings; naive values are treated as IST wall-clock.
    New requests are capped at 30 days. Extensions use the existing deadline and company policy.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, datetime):
        dt = raw
    else:
        text = str(raw).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError as exc:
            raise DailyCheckoutError("Invalid expected return date/time") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)

    now = now_utc or utc_now()
    if now.tzinfo is None:
        now_aware = now.replace(tzinfo=timezone.utc)
    else:
        now_aware = now.astimezone(timezone.utc)
    now_ist = now_aware.astimezone(IST)

    if dt <= now_ist:
        raise DailyCheckoutError("Expected return must be in the future")
    max_dt = now_ist + timedelta(days=30)
    if not extension and dt > max_dt:
        raise DailyCheckoutError("Expected return cannot be more than 30 days from now")
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def current_signature(admin_id):
    return (
        EmployeeSignature.query.filter_by(admin_id=admin_id, is_current=True)
        .order_by(EmployeeSignature.version.desc())
        .first()
    )


def _add_event(request_id, event_code, *, actor=None, role=None, from_status=None, to_status=None, payload=None):
    db.session.add(
        DailyCheckoutEvent(
            request_id=request_id,
            event_code=event_code,
            actor_admin_id=actor.id if actor else None,
            actor_role=role,
            from_status=from_status,
            to_status=to_status,
            payload_json=payload,
            occurred_at=utc_now(),
        )
    )


def _enqueue_email(request_row, event_code, payload):
    dedupe = f"{request_row.id}:{event_code}:email"
    existing = DailyCheckoutOutbox.query.filter_by(dedupe_key=dedupe).first()
    if existing:
        return
    db.session.add(
        DailyCheckoutOutbox(
            request_id=request_row.id,
            event_code=event_code,
            channel="email",
            dedupe_key=dedupe,
            status="pending",
            payload_json=payload,
        )
    )
    _add_event(
        request_row.id,
        "EMAIL_ENQUEUED",
        role="system",
        payload={"event_code": event_code, "dedupe_key": dedupe},
    )


def _it_staff_admins(tenant_id=None):
    rows = tenant_admin_query(tenant_id).filter(
        db.or_(Admin.is_exited == False, Admin.is_exited.is_(None))  # noqa: E712
    ).all()
    out = []
    for a in rows:
        et = (a.emp_type or "").strip()
        if is_it_department(et) or is_inventory_department(et):
            out.append(a)
    return out


def _request_tenant_id(request_id):
    row = db.session.get(DailyCheckoutRequest, int(request_id)) if request_id else None
    requester = db.session.get(Admin, row.requester_admin_id) if row else None
    return tenant_id_for_admin(requester) if requester else None


def notify_it_staff(title, body, entity_id, *, event):
    """``entity_id`` is the Day-use request id; only IT staff in its company are notified."""
    for admin in _it_staff_admins(_request_tenant_id(entity_id)):
        record_notification(admin.id, "daily_checkout", title, body, entity_id, event=event, reminder=event if event in ("requested","overdue","return_requested","exit_return") else None)


def _resolve_loan_reminders(request_id, *events):
    titles = {
        "exit_return": ("Exit clearance requires loan return",),
        "requested": ("Loan assets request", "Day-use request"),
        "overdue": ("Loan assets overdue", "Day-use overdue"),
        "return_requested": ("Loan assets return", "Day-use return"),
    }
    resolve_reminders("daily_checkout", request_id, events, legacy_titles=[title for event in events for title in titles[event]])


def snapshot_managers(admin):
    contact = resolve_manager_contact_for_employee(admin)
    emails = get_manager_emails(contact, exclude_email=admin.email) if contact else []
    ids = []
    if contact:
        for attr in ("l1_admin_id", "l2_admin_id", "l3_admin_id"):
            val = getattr(contact, attr, None)
            if val:
                ids.append(int(val))
    return ids, emails


def _next_request_code():
    day = datetime.now(IST).strftime("%Y%m%d")
    prefix = f"DC-{day}-"
    last = (
        DailyCheckoutRequest.query.filter(DailyCheckoutRequest.request_code.like(f"{prefix}%"))
        .order_by(DailyCheckoutRequest.id.desc())
        .first()
    )
    n = 1
    if last and last.request_code:
        try:
            n = int(last.request_code.rsplit("-", 1)[-1]) + 1
        except ValueError:
            n = 1
    return f"{prefix}{n:04d}"


def serialize_signature(sig):
    if not sig:
        return None
    return {
        "id": sig.id,
        "version": sig.version,
        "file_path": sig.file_path,
        "uploaded_at": isoformat_api(sig.uploaded_at),
        "is_current": bool(sig.is_current),
    }


def serialize_request(row, *, include_events=False):
    from .cases import serialize
    assignment = row.assignment
    ret = row.return_row
    docs = {d.doc_type: d for d in (row.documents or [])}
    items = _normalize_items(getattr(row, "items_json", None), fallback_hw=row.requested_hw_type)
    payload = {
        "id": row.id,
        "request_code": row.request_code,
        "status": row.status,
        "cases": [serialize(case) for case in row.cases],
        "requested_category": row.requested_category,
        "requested_hw_type": row.requested_hw_type,
        "requested_notes": row.requested_notes,
        "items": items,
        "items_summary": _items_summary(items),
        "expected_return_at": isoformat_api(row.expected_return_at),
        "rejection_reason": row.rejection_reason,
        "cancelled_reason": row.cancelled_reason,
        "requester_admin_id": row.requester_admin_id,
        "requester_emp_id": row.requester_emp_id_snapshot,
        "requester_name": row.requester_name_snapshot,
        "requester_email": row.requester_email_snapshot,
        "requester_dept": row.requester_dept_snapshot,
        "requester_circle": row.requester_circle_snapshot,
        "manager_emails": row.manager_emails_snapshot or [],
        "created_at": isoformat_api(row.created_at),
        "updated_at": isoformat_api(row.updated_at),
        "overdue_notified_at": isoformat_api(row.overdue_notified_at),
        "assignment": None,
        "return": None,
        "documents": {
            "acceptance": bool(docs.get(DOC_ACCEPTANCE)),
            "return_ack": bool(docs.get(DOC_RETURN)),
        },
    }
    if assignment:
        fulfillment = getattr(assignment, "fulfillment_json", None) or {}
        payload["assignment"] = {
            "asset_unit_id": assignment.asset_unit_id,
            "unit_code": assignment.unit_code_snapshot,
            "serial": assignment.serial_snapshot,
            "brand": assignment.brand_snapshot,
            "model": assignment.model_snapshot,
            "asset_name": assignment.asset_name_snapshot,
            "assigned_by_admin_id": assignment.assigned_by_admin_id,
            "assigned_at": isoformat_api(assignment.assigned_at),
            "expected_return_at": isoformat_api(assignment.expected_return_at),
            "fulfillment": fulfillment,
            "accessory_comments": fulfillment.get("accessories") if isinstance(fulfillment, dict) else [],
            "devices": fulfillment.get("devices") if isinstance(fulfillment, dict) else [],
            "device_remarks": fulfillment.get("device_remarks") if isinstance(fulfillment, dict) else None,
        }
    if ret:
        payload["return"] = {
            "initiated_at": isoformat_api(ret.initiated_at),
            "received_at": isoformat_api(ret.received_at),
            "condition_in": ret.condition_in,
            "remarks": ret.remarks,
            "walk_up": bool(ret.walk_up),
            "completed_at": isoformat_api(ret.completed_at),
        }
    if include_events:
        payload["events"] = [
            {
                "id": e.id,
                "event_code": e.event_code,
                "actor_admin_id": e.actor_admin_id,
                "actor_role": e.actor_role,
                "from_status": e.from_status,
                "to_status": e.to_status,
                "payload": e.payload_json,
                "occurred_at": isoformat_api(e.occurred_at),
            }
            for e in (row.events or [])
        ]
    return payload


def _parse_quantity(raw, *, default=1, max_qty=50):
    try:
        qty = int(raw)
    except (TypeError, ValueError):
        qty = default
    return max(1, min(max_qty, qty))


def _normalize_items(raw_items, *, fallback_hw=None):
    """Return a clean list of device/accessory line items."""
    items = []
    if isinstance(raw_items, list):
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            line_type = (raw.get("line_type") or raw.get("type") or "device").strip().lower()
            qty = _parse_quantity(raw.get("quantity") or raw.get("qty") or 1)
            if line_type == "accessory":
                desc = (raw.get("description") or raw.get("label") or raw.get("name") or "").strip()
                if not desc:
                    continue
                items.append({
                    "line_type": "accessory",
                    "description": desc[:200],
                    "quantity": qty,
                })
            else:
                hw = (raw.get("hw_type") or raw.get("requested_hw_type") or "").strip()
                if not hw:
                    continue
                items.append({
                    "line_type": "device",
                    "hw_type": hw[:40],
                    "quantity": qty,
                })
    if not items and fallback_hw:
        items.append({"line_type": "device", "hw_type": str(fallback_hw).strip()[:40], "quantity": 1})
    return items


def _items_summary(items):
    parts = []
    for it in items or []:
        if it.get("line_type") == "accessory":
            parts.append(f"{it.get('description') or 'Accessory'} ×{it.get('quantity') or 1}")
        else:
            parts.append(f"{it.get('hw_type') or 'Device'} ×{it.get('quantity') or 1}")
    return ", ".join(parts) if parts else ""


def _primary_hw_type(items):
    for it in items or []:
        if it.get("line_type") == "device" and it.get("hw_type"):
            return it["hw_type"]
    return "Hardware"


def upload_signature(admin, file_storage):
    if not file_storage or not file_storage.filename:
        raise DailyCheckoutError("Signature file is required")
    filename = (file_storage.filename or "").lower()
    if not filename.endswith((".png", ".jpg", ".jpeg")):
        raise DailyCheckoutError("Signature must be a PNG or JPG image")
    data = file_storage.read()
    if not data:
        raise DailyCheckoutError("Signature file is empty")
    if len(data) > 2 * 1024 * 1024:
        raise DailyCheckoutError("Signature must be 2 MB or smaller")
    from io import BytesIO
    from PIL import Image
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in ("PNG", "JPEG") or image.width * image.height > 12000000:
                raise ValueError
            image.verify()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise DailyCheckoutError("Choose a valid PNG or JPEG signature.") from exc
    content_type = "image/png" if filename.endswith(".png") else "image/jpeg"
    last = (
        EmployeeSignature.query.filter_by(admin_id=admin.id)
        .order_by(EmployeeSignature.version.desc())
        .first()
    )
    version = (last.version + 1) if last else 1
    EmployeeSignature.query.filter_by(admin_id=admin.id, is_current=True).update(
        {"is_current": False}, synchronize_session=False
    )
    from ..tenant_context import tenant_id_for_admin
    from ..upload_tenancy import tenant_upload_path

    ext = "png" if content_type == "image/png" else "jpg"
    abs_path, rel = tenant_upload_path(
        _uploads_root(), f"signatures/{admin.id}/v{version}.{ext}", tenant_id_for_admin(admin)
    )
    with open(abs_path, "wb") as fh:
        fh.write(data)
    row = EmployeeSignature(
        admin_id=admin.id,
        version=version,
        file_path=rel,
        content_type=content_type,
        sha256=hashlib.sha256(data).hexdigest(),
        is_current=True,
        uploaded_by_admin_id=admin.id,
    )
    db.session.add(row)
    db.session.commit()
    return row


def create_request(admin, *, hw_type=None, notes=None, items=None, expected_return_at=None):
    sig = current_signature(admin.id)
    if not sig:
        raise DailyCheckoutError("Upload your signature before creating a request", 403)

    # Prefer multi-item payload; fall back to legacy single hw_type.
    raw_items = items
    if raw_items is None and hw_type:
        raw_items = [{"line_type": "device", "hw_type": hw_type, "quantity": 1}]
    normalized = _normalize_items(raw_items, fallback_hw=hw_type)
    if not normalized:
        raise DailyCheckoutError("Add at least one device or accessory line")
    has_device = any(it.get("line_type") == "device" for it in normalized)
    if not has_device:
        raise DailyCheckoutError("Add at least one device (Laptop, Mobile, Desktop, or Tablet)")
    allowed = {t.lower() for t in (hardware_types() or list(DEFAULT_HW_TYPES))}
    for it in normalized:
        if it.get("line_type") != "device":
            continue
        hw = (it.get("hw_type") or "").strip()
        if hw.lower() not in allowed:
            raise DailyCheckoutError(f"Unsupported device type: {hw}")

    notes = (notes or "").strip() or None
    if notes and len(notes) > 500:
        notes = notes[:500]

    primary_hw = _primary_hw_type(normalized)
    summary = _items_summary(normalized)

    expected = parse_expected_return_at(expected_return_at) if expected_return_at else None
    if expected is None:
        expected = default_expected_return_utc()

    from .cases import check_new
    check_new(admin, expected, notes)
    mgr_ids, mgr_emails = [], []
    row = DailyCheckoutRequest(
        request_code=_next_request_code(),
        requester_admin_id=admin.id,
        requester_emp_id_snapshot=(admin.emp_id or "")[:20] or None,
        requester_name_snapshot=admin.first_name or admin.user_name,
        requester_email_snapshot=admin.email,
        requester_dept_snapshot=admin.emp_type,
        requester_circle_snapshot=admin.circle,
        manager_admin_ids_json=mgr_ids,
        manager_emails_snapshot=mgr_emails,
        requested_category="Hardware",
        requested_hw_type=primary_hw,
        requested_notes=notes,
        items_json=normalized,
        expected_return_at=expected,
        status="requested",
    )
    db.session.add(row)
    db.session.flush()

    # Parallel open requests are allowed — do not create DailyEmployeeOpenHold.

    _add_event(
        row.id,
        "REQUEST_CREATED",
        actor=admin,
        role="employee",
        to_status="requested",
        payload={"items": normalized, "items_summary": summary},
    )
    _enqueue_email(
        row,
        "REQUEST_CREATED",
        {"hw_type": primary_hw, "items_summary": summary, "request_code": row.request_code},
    )
    notify_it_staff(
        "Loan assets request",
        f"{row.requester_name_snapshot or 'Employee'} requested {summary or primary_hw} ({row.request_code})",
        row.id, event="requested",
    )
    db.session.commit()
    flush_outbox(request_id=row.id)
    return row


def _release_employee_hold(request_row):
    DailyEmployeeOpenHold.query.filter_by(request_id=request_row.id).delete(synchronize_session=False)


def _receive_devices(row, actor, inspections, remarks, accessories_received):
    from ..it import _recalc_inventory_counts

    if not row.assignment or not isinstance(remarks, str) or not remarks.strip() or len(remarks) > 500:
        raise DailyCheckoutError("Record the return inspection in up to 500 characters.")
    sig = _officer_signature(actor)
    details = dict(row.assignment.fulfillment_json or {})
    previous = details.get("inspections", {})
    issued = {dev["asset_unit_id"] for dev in details.get("devices", [])} or {row.assignment.asset_unit_id}
    holds = DailyUnitHold.query.filter_by(request_id=row.id).order_by(DailyUnitHold.asset_unit_id).with_for_update().all()
    outstanding = {h.asset_unit_id for h in holds}
    if not outstanding or outstanding != issued - {int(key) for key in previous}:
        raise DailyCheckoutError("Reconcile the outstanding devices before receiving this loan.", 409)
    states = {"ok": "available", "damaged": "repair", "not_working": "not-working"}
    if not isinstance(inspections, dict) or not inspections or any(
            key not in {str(uid) for uid in outstanding} or not isinstance(value, str) or value not in states
            for key, value in inspections.items()):
        raise DailyCheckoutError("Choose a condition for each device received.")
    final = len(inspections) == len(outstanding)
    if final and details.get("accessories") and accessories_received is not True:
        raise DailyCheckoutError("Confirm all accessories before closing the loan.")
    results = dict(previous)
    touched = set()
    for hold in holds:
        key = str(hold.asset_unit_id)
        if key not in inspections:
            continue
        unit = it_get(ITAssetUnit, hold.asset_unit_id, for_update=True)
        if not unit or (unit.status or "").lower() != STATUS_DAILY_OUT:
            raise DailyCheckoutError("Check inventory status before receiving this device.", 409)
        from ..itam.lifecycle_service import apply_unit_lifecycle
        unit.status = states[inspections[key]]
        lifecycle = {"available": "InStock", "repair": "InRepair", "not-working": "Quarantine"}
        apply_unit_lifecycle(unit, lifecycle_status=lifecycle[unit.status], custody_type="NONE",
                             actor_admin_id=actor.id, dual_write_legacy=False)
        if unit.status == "repair":
            unit.repair_date = utc_now()
        if unit.inventory_item_id:
            touched.add(unit.inventory_item_id)
        results[key] = dict(condition=inspections[key], received_by=actor.id, received_at=isoformat_api(utc_now()),
                            signature_id=sig.id, remarks=remarks.strip())
        db.session.delete(hold)
    for item in touched:
        _recalc_inventory_counts(item)
    details["inspections"] = results
    if final:
        details["receiver_signature_id"] = sig.id
        details["accessories_received"] = bool(details.get("accessories"))
    row.assignment.fulfillment_json = details
    return final


def cancel_request(admin, request_id, reason=None):
    row = it_get(DailyCheckoutRequest, request_id, for_update=True)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    if int(row.requester_admin_id) != int(admin.id):
        raise DailyCheckoutError("You can only cancel your own request", 403)
    if not can_employee_cancel(row.status):
        raise DailyCheckoutError(
            "Once a device is assigned, this request cannot be cancelled. Please request a return instead."
        )
    prev = row.status
    if not can_transition(prev, "cancelled"):
        raise DailyCheckoutError("Invalid status transition")
    row.status = "cancelled"
    row.cancelled_reason = (reason or "").strip() or None
    _release_employee_hold(row)
    _add_event(row.id, "CANCELLED", actor=admin, role="employee", from_status=prev, to_status="cancelled")
    _resolve_loan_reminders(row.id, "requested")
    db.session.commit()
    return row


def _check_officer(actor, row, *, check_due=False):
    if not actor or row.requester_admin_id == actor.id:
        raise DailyCheckoutError("Another officer must handle your loan.", 403)
    if check_due:
        from .cases import eligible
        eligible(row.requester_admin_id, row.expected_return_at, issuing=True)
    if check_due and row.expected_return_at <= utc_now():
        raise DailyCheckoutError("The return time has passed. Cancel or reject and submit a new request.", 409)


def _officer_signature(actor):
    sig = current_signature(actor.id)
    if not sig:
        raise DailyCheckoutError("Upload your officer signature in Loan assets first.", 409)
    return sig


def _lock_for_issue(request_id):
    # Match separation and case decisions: borrower first, then loan.
    from .cases import lock_employee
    row = it_get(DailyCheckoutRequest, request_id)
    if row:
        lock_employee(row.requester_admin_id)
        db.session.refresh(row, with_for_update=True)
    return row


def approve_request(actor, request_id):
    row = _lock_for_issue(request_id)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    _check_officer(actor, row, check_due=True)
    if not can_transition(row.status, "approved"):
        raise DailyCheckoutError("Request cannot be approved in its current status")
    prev = row.status
    row.status = "approved"
    _add_event(row.id, "APPROVED", actor=actor, role="inventory" if is_inventory_department(actor.emp_type) else "it", from_status=prev, to_status="approved")
    _resolve_loan_reminders(row.id, "requested")
    db.session.commit()
    return row


def reject_request(actor, request_id, reason):
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise DailyCheckoutError("Rejection reason is required")
    row = it_get(DailyCheckoutRequest, request_id, for_update=True)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    _check_officer(actor, row, check_due=False)
    if not can_transition(row.status, "rejected"):
        raise DailyCheckoutError("Request cannot be rejected in its current status")
    prev = row.status
    row.status = "rejected"
    row.rejection_reason = reason
    _release_employee_hold(row)
    _add_event(
        row.id,
        "REJECTED",
        actor=actor,
        role="inventory" if is_inventory_department(actor.emp_type) else "it",
        from_status=prev,
        to_status="rejected",
        payload={"reason": reason},
    )
    _enqueue_email(row, "REJECTED", {"reason": reason, "request_code": row.request_code})
    _resolve_loan_reminders(row.id, "requested")
    db.session.commit()
    flush_outbox(request_id=row.id)
    return row


DAILY_UNIT_ORDER = (ITAssetUnit.hw_type.asc(), ITAssetUnit.asset_name.asc(), ITAssetUnit.id.asc())


def list_available_daily_units(hw_type=None, search=None):
    """Available hardware units from inventory management (same stock as IT inventory)."""
    from ..it import load_units_for_listing

    return load_units_for_listing(available_daily_units_query(hw_type, search), DAILY_UNIT_ORDER)


def available_daily_units_query(hw_type=None, search=None):
    from ..query_utils import ci_equals

    q = it_query(ITAssetUnit).filter(ci_equals(ITAssetUnit.status, "available"))
    q = q.filter(ITAssetUnit.is_daily_pool.is_(True), ITAssetUnit.assigned_to_admin_id.is_(None))
    q = q.filter(
        db.or_(
            ITAssetUnit.category.is_(None),
            ITAssetUnit.category == "",
            db.func.lower(ITAssetUnit.category) == "hardware",
        )
    )
    if hw_type:
        q = q.filter(ci_equals(ITAssetUnit.hw_type, hw_type.strip()))
    term = (search or "").strip()
    if term:
        like = f"%{term}%"
        q = q.filter(
            db.or_(
                ITAssetUnit.asset_name.ilike(like),
                ITAssetUnit.unit_code.ilike(like),
                ITAssetUnit.serial_number.ilike(like),
                ITAssetUnit.brand.ilike(like),
                ITAssetUnit.make.ilike(like),
                ITAssetUnit.model.ilike(like),
                ITAssetUnit.hw_type.ilike(like),
                ITAssetUnit.project_code.ilike(like),
                ITAssetUnit.imei1.ilike(like),
                ITAssetUnit.imei2.ilike(like),
                ITAssetUnit.asset_tag.ilike(like),
                ITAssetUnit.device_location.ilike(like),
            )
        )
    return q.filter(~ITAssetUnit.id.in_(db.select(DailyUnitHold.asset_unit_id)))


def _normalize_accessory_comments(raw_comments, request_items):
    items = [it for it in (request_items or []) if isinstance(it, dict)]
    accessories = [
        (idx, it)
        for idx, it in enumerate(items)
        if (it.get("line_type") or "").lower() == "accessory"
    ]
    by_index = {}
    by_desc = {}
    if isinstance(raw_comments, list):
        for raw in raw_comments:
            if not isinstance(raw, dict):
                continue
            comment = (raw.get("comment") or raw.get("notes") or "").strip()
            if not comment:
                continue
            comment = comment[:500]
            desc = (raw.get("description") or "").strip()
            entry = {"description": desc or None, "comment": comment, "quantity": raw.get("quantity")}
            idx = raw.get("line_index")
            if idx is not None:
                try:
                    by_index[int(idx)] = entry
                except (TypeError, ValueError):
                    pass
            if desc:
                by_desc[desc.lower()] = entry

    result = []
    for idx, acc in accessories:
        desc = (acc.get("description") or "").strip()
        matched = by_index.get(idx) or by_desc.get(desc.lower())
        result.append({
            "line_index": idx,
            "description": desc,
            "quantity": acc.get("quantity") or 1,
            "comment": (matched or {}).get("comment") or "",
        })
    return result


def _device_slots(request_items):
    """Expand device lines into assignable slots (one per quantity)."""
    slots = []
    for idx, it in enumerate(request_items or []):
        if not isinstance(it, dict):
            continue
        if (it.get("line_type") or "device").strip().lower() == "accessory":
            continue
        hw = (it.get("hw_type") or "").strip()
        if not hw:
            continue
        try:
            qty = int(it.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1
        qty = max(1, min(50, qty))
        for slot in range(qty):
            slots.append({
                "line_index": idx,
                "slot": slot,
                "hw_type": hw,
                "key": f"{idx}:{slot}",
            })
    return slots


def _unit_snapshot(unit, *, line_index=None, slot=None, hw_type=None, remarks=None):
    return {
        "line_index": line_index,
        "slot": slot,
        "hw_type": hw_type or unit.hw_type,
        "asset_unit_id": unit.id,
        "unit_code": unit.unit_code,
        "asset_name": unit.asset_name,
        "serial": unit.serial_number,
        "brand": unit.brand,
        "make": unit.make,
        "model": unit.model,
        "project_code": unit.project_code,
        "imei1": unit.imei1,
        "imei2": unit.imei2,
        "remarks": (remarks or "").strip()[:500] or None,
    }


def assign_unit(
    actor,
    request_id,
    asset_unit_id=None,
    condition_out=None,
    accessory_comments=None,
    remarks=None,
    devices=None,
):
    row = _lock_for_issue(request_id)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    _check_officer(actor, row, check_due=True)
    if not can_transition(row.status, "assigned"):
        raise DailyCheckoutError("Approve the request before assigning a unit")

    items = _normalize_items(getattr(row, "items_json", None), fallback_hw=row.requested_hw_type)
    slots = _device_slots(items)
    if not slots:
        raise DailyCheckoutError("Request has no device lines to assign")

    # Normalize device assignments: prefer multi `devices`, else legacy single unit.
    raw_devices = devices if isinstance(devices, list) else None
    if not raw_devices and asset_unit_id:
        first = slots[0]
        raw_devices = [{
            "line_index": first["line_index"],
            "slot": first["slot"],
            "hw_type": first["hw_type"],
            "asset_unit_id": asset_unit_id,
            "remarks": remarks,
        }]
    if not raw_devices:
        raise DailyCheckoutError("Select a unit for each requested device")

    by_key = {}
    for raw in raw_devices:
        if not isinstance(raw, dict):
            continue
        try:
            line_index = int(raw.get("line_index"))
            slot = int(raw.get("slot") if raw.get("slot") is not None else 0)
            unit_id = int(raw.get("asset_unit_id") or raw.get("unit_id"))
        except (TypeError, ValueError):
            continue
        key = f"{line_index}:{slot}"
        by_key[key] = {
            "line_index": line_index,
            "slot": slot,
            "asset_unit_id": unit_id,
            "hw_type": (raw.get("hw_type") or "").strip() or None,
            "remarks": (raw.get("remarks") or raw.get("device_remarks") or "").strip() or None,
        }

    if len(slots) > 1 and len(by_key) < len(slots):
        missing = [s["hw_type"] for s in slots if s["key"] not in by_key]
        raise DailyCheckoutError(
            "Select a unit for each device: " + ", ".join(missing[:8])
        )
    if len(slots) == 1 and not by_key:
        raise DailyCheckoutError("Select an inventory unit to assign")

    # For single-slot legacy payloads that omit line_index, accept any single mapping.
    if len(slots) == 1 and len(by_key) == 1:
        only = next(iter(by_key.values()))
        by_key = {slots[0]["key"]: {**only, "line_index": slots[0]["line_index"], "slot": slots[0]["slot"]}}

    normalized_accessories = _normalize_accessory_comments(accessory_comments, items)
    for acc in normalized_accessories:
        if not (acc.get("comment") or "").strip():
            raise DailyCheckoutError(
                f"Add an IT comment for accessory: {acc.get('description') or 'Accessory'}"
            )

    shared_remarks = (remarks or condition_out or "").strip() or None
    if shared_remarks and len(shared_remarks) > 500:
        shared_remarks = shared_remarks[:500]

    unit_ids = []
    planned = []
    for slot in slots:
        entry = by_key.get(slot["key"])
        if not entry:
            raise DailyCheckoutError(f"Select a unit for {slot['hw_type']}")
        unit_ids.append(entry["asset_unit_id"])
        planned.append((slot, entry))

    if len(set(unit_ids)) != len(unit_ids):
        raise DailyCheckoutError("Each device slot must use a different inventory unit")

    issuer_signature = _officer_signature(actor)
    locked_units = []
    for slot, entry in sorted(planned, key=lambda pair: pair[1]["asset_unit_id"]):
        unit = it_get(ITAssetUnit, entry["asset_unit_id"], for_update=True)
        if not unit:
            raise DailyCheckoutError(f"Asset unit not found for {slot['hw_type']}", 404)
        if unit.assigned_to_admin_id or not unit.is_daily_pool or (unit.category or "hardware").strip().lower() != "hardware":
            raise DailyCheckoutError("Select an eligible device from the loan pool.", 409)
        if (unit.status or "").lower() != "available":
            raise DailyCheckoutError(f"Unit for {slot['hw_type']} is not available")
        if (unit.category or "").strip().lower() == "software":
            raise DailyCheckoutError("Cannot assign software seats via Loan assets")
        if DailyUnitHold.query.get(unit.id):
            raise DailyCheckoutError(f"Unit for {slot['hw_type']} is already on loan checkout", 409)
        want = (slot["hw_type"] or "").strip().lower()
        got = (unit.hw_type or "").strip().lower()
        if want and want != got:
            raise DailyCheckoutError(
                f"Selected unit type ({unit.hw_type}) does not match requested {slot['hw_type']}"
            )
        locked_units.append((slot, entry, unit))

    prev = row.status
    locked_units.sort(key=lambda pair: (pair[0]["line_index"], pair[0]["slot"]))
    device_rows = []
    from ..it import _recalc_inventory_counts

    touched_inventory = set()
    try:
        for slot, entry, unit in locked_units:
            db.session.add(DailyUnitHold(asset_unit_id=unit.id, request_id=row.id, held_at=utc_now()))
            db.session.flush()
            rem = entry.get("remarks") or (shared_remarks if len(locked_units) == 1 else None)
            device_rows.append(
                _unit_snapshot(
                    unit,
                    line_index=slot["line_index"],
                    slot=slot["slot"],
                    hw_type=slot["hw_type"],
                    remarks=rem,
                )
            )
            from ..itam.lifecycle_service import apply_unit_lifecycle
            unit.status = STATUS_DAILY_OUT
            apply_unit_lifecycle(unit, lifecycle_status="CheckedOut", custody_type="EMPLOYEE",
                                 custody={"admin_id": row.requester_admin_id, "loan_request_id": row.id},
                                 actor_admin_id=actor.id, dual_write_legacy=False)
            if unit.inventory_item_id:
                touched_inventory.add(unit.inventory_item_id)
    except IntegrityError:
        db.session.rollback()
        raise DailyCheckoutError("One or more units are already on loan checkout", 409)

    for inv_id in touched_inventory:
        _recalc_inventory_counts(inv_id)

    primary = locked_units[0][2]
    fulfillment = {
        "issuer_signature_id": issuer_signature.id,
        "devices": device_rows,
        "accessories": normalized_accessories,
        "device_remarks": shared_remarks if len(device_rows) == 1 else None,
    }

    assignment = DailyCheckoutAssignment(
        request_id=row.id,
        asset_unit_id=primary.id,
        unit_code_snapshot=primary.unit_code,
        serial_snapshot=primary.serial_number,
        brand_snapshot=primary.brand,
        model_snapshot=primary.model,
        asset_name_snapshot=primary.asset_name,
        assigned_by_admin_id=actor.id if actor else None,
        assigned_at=utc_now(),
        expected_return_at=row.expected_return_at,
        condition_out=(condition_out or "").strip()[:20] or None,
        fulfillment_json=fulfillment,
    )
    db.session.add(assignment)
    row.status = "assigned"
    _add_event(
        row.id,
        "ASSIGNED",
        actor=actor,
        role="inventory" if is_inventory_department(actor.emp_type) else "it",
        from_status=prev,
        to_status="assigned",
        payload={
            "asset_unit_ids": [u.id for _, _, u in locked_units],
            "devices": device_rows,
            "accessories": normalized_accessories,
        },
    )
    names = ", ".join(
        filter(None, [(u.asset_name or u.hw_type or "unit") for _, _, u in locked_units])
    ) or primary.asset_name
    _enqueue_email(row, "ASSIGNED", {"request_code": row.request_code, "asset_name": names})
    db.session.commit()
    # Acceptance PDF is generated when employee/IT clicks Acknowledge — not auto on assign.
    flush_outbox(request_id=row.id)
    return DailyCheckoutRequest.query.get(row.id)


def acknowledge_acceptance(actor, request_id):
    from .pdf_service import generate_document

    row = it_get(DailyCheckoutRequest, request_id, for_update=True)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    if any(c.kind=="dispute" and c.status in ("pending","investigating","finance") for c in row.cases):
        raise DailyCheckoutError("Resolve the handover dispute before accepting receipt.",409)
    if not actor or row.requester_admin_id != actor.id:
        raise DailyCheckoutError("Only the borrower may acknowledge receipt.", 403)
    if DailyCheckoutDocument.query.filter_by(request_id=row.id, doc_type=DOC_ACCEPTANCE).first():
        return row, False
    if row.status not in ("assigned", "overdue") or not row.assignment:
        raise DailyCheckoutError("Only an outstanding handover can be acknowledged.")
    details = dict(row.assignment.fulfillment_json or {})
    if details.get("inspections"):
        raise DailyCheckoutError("Devices have already been received back.")
    employee = current_signature(actor.id)
    if not employee:
        raise DailyCheckoutError("Upload your signature first.")
    if not details.get("issuer_signature_id"):
        issuer = db.session.get(Admin, row.assignment.assigned_by_admin_id)
        if not issuer or issuer.id == actor.id:
            raise DailyCheckoutError("Ask another officer to verify this handover.")
        details["issuer_signature_id"] = _officer_signature(issuer).id
    details.update(accepted_at=isoformat_api(utc_now()), borrower_signature_id=employee.id)
    row.assignment.fulfillment_json = details
    _add_event(row.id, "ACCEPTANCE_ACKNOWLEDGED", actor=actor, role="employee",
               payload={"signature_id": employee.id})
    try:
        generate_document(row.id, DOC_ACCEPTANCE, actor=actor)
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception("Loan acknowledgement failed")
        raise DailyCheckoutError("Unable to generate acceptance. Check signatures and try again.", 409) from exc
    return row, True


def request_return(admin, request_id):
    row = it_get(DailyCheckoutRequest, request_id, for_update=True)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    if int(row.requester_admin_id) != int(admin.id):
        raise DailyCheckoutError("You can only return your own loan asset", 403)
    if not can_employee_request_return(row.status):
        raise DailyCheckoutError("No assigned loan asset to return")
    if not any(d.doc_type == DOC_ACCEPTANCE for d in row.documents):
        raise DailyCheckoutError("Confirm receipt first, or hand the device back directly to an officer.")
    prev = row.status
    if not can_transition(prev, "return_requested"):
        raise DailyCheckoutError("Invalid status transition")
    from .cases import cancel_extensions
    cancel_extensions(row,"Return requested")
    row.status = "return_requested"
    ret = row.return_row
    if not ret:
        ret = DailyCheckoutReturn(request_id=row.id)
        db.session.add(ret)
    ret.initiated_by_admin_id = admin.id
    ret.initiated_at = utc_now()
    ret.walk_up = False
    _add_event(
        row.id,
        "RETURN_REQUESTED",
        actor=admin,
        role="employee",
        from_status=prev,
        to_status="return_requested",
    )
    _enqueue_email(row, "RETURN_REQUESTED", {"request_code": row.request_code})
    notify_it_staff(
        "Loan assets return",
        f"{row.requester_name_snapshot or 'Employee'} requested return of {row.request_code}",
        row.id, event="return_requested",
    )
    db.session.commit()
    flush_outbox(request_id=row.id)
    return row


def complete_return(actor, request_id, *, inspections=None, remarks=None, accessories_received=False):
    row = it_get(DailyCheckoutRequest, request_id, for_update=True)
    if not row:
        raise DailyCheckoutError("Request not found", 404)
    if row.status not in IT_COMPLETE_RETURN_FROM:
        raise DailyCheckoutError("This request is not awaiting return")
    prev = row.status
    if not can_transition(prev, "returned"):
        raise DailyCheckoutError("Invalid status transition")
    _check_officer(actor, row)
    from .cases import cancel_extensions
    cancel_extensions(row,"Physical return started")
    walk_up = prev != "return_requested"
    for case in row.cases:
        if case.status=="finance" and isinstance(inspections, dict) and str(case.unit_id) in inspections:
            from .cases import change
            change(case, "investigating", actor, "Recovered before the Finance decision")
    if not _receive_devices(row, actor, inspections, remarks, accessories_received):
        _add_event(row.id, "PARTIAL_RETURN", actor=actor, role="staff", from_status=prev,
                   to_status=prev, payload={"inspections": inspections, "remarks": remarks})
        db.session.commit()
        return row
    row.status = "returned"
    ret = row.return_row
    if not ret:
        ret = DailyCheckoutReturn(request_id=row.id)
        db.session.add(ret)
    if walk_up:
        ret.walk_up = True
        if not ret.initiated_at:
            ret.initiated_at = utc_now()
            ret.initiated_by_admin_id = actor.id if actor else None
    ret.received_by_admin_id = actor.id if actor else None
    ret.received_at = utc_now()
    ret.completed_at = utc_now()
    conditions = {x["condition"] for x in row.assignment.fulfillment_json["inspections"].values()}
    ret.condition_in = conditions.pop() if len(conditions) == 1 else "mixed"
    ret.remarks = (remarks or "").strip() or None
    _release_employee_hold(row)
    _add_event(
        row.id,
        "RETURN_COMPLETED",
        actor=actor,
        role="inventory" if is_inventory_department(actor.emp_type) else "it",
        from_status=prev,
        to_status="returned",
        payload={"walk_up": bool(walk_up), "condition_in": ret.condition_in},
    )
    _enqueue_email(row, "RETURNED", {"request_code": row.request_code, "walk_up": bool(walk_up)})
    _resolve_loan_reminders(row.id, "requested", "overdue", "return_requested", "exit_return")
    db.session.commit()

    from .pdf_service import generate_document

    try:
        generate_document(row.id, DOC_RETURN, actor=actor)
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning("Day-use return PDF failed request_id=%s: %s", row.id, exc)

    flush_outbox(request_id=row.id)
    return DailyCheckoutRequest.query.get(row.id)


def pool_summary(unit):
    # Keep the pool list and the toggle response independent of inventory media.
    return {
        "id": unit.id,
        "assetName": unit.asset_name,
        "hwType": unit.hw_type,
        "unitCode": unit.unit_code,
        "serialNumber": unit.serial_number,
        "isDailyPool": bool(unit.is_daily_pool),
        "brand": unit.brand,
        "projectCode": unit.project_code,
        "imei1": unit.imei1,
    }


def pool_members():
    rows = it_query(ITAssetUnit).outerjoin(
        DailyUnitHold, DailyUnitHold.asset_unit_id == ITAssetUnit.id
    ).filter(ITAssetUnit.is_daily_pool.is_(True)).with_entities(
        ITAssetUnit.id, ITAssetUnit.asset_name, ITAssetUnit.hw_type, ITAssetUnit.unit_code,
        ITAssetUnit.serial_number, ITAssetUnit.is_daily_pool, ITAssetUnit.status,
        ITAssetUnit.assigned_to_admin_id, ITAssetUnit.category, ITAssetUnit.brand,
        ITAssetUnit.project_code, ITAssetUnit.imei1, DailyUnitHold.request_id,
    ).order_by(ITAssetUnit.asset_name, ITAssetUnit.id)
    return [dict(pool_summary(row), state=(
        "On loan" if row.request_id else "Available" if _pool_available(row) else "Unavailable"
    )) for row in rows]


def _pool_available(unit):
    return ((unit.category or "Hardware").strip().lower() == "hardware"
            and (unit.status or "").lower() == "available"
            and unit.assigned_to_admin_id is None)


def update_pool(data, actor_id):
    from sqlalchemy.orm import defer
    from ..itam.transition_service import record_transition

    if not isinstance(data, dict):
        raise DailyCheckoutError("Invalid pool changes")
    add, remove = data.get("add", []), data.get("remove", [])
    if not isinstance(add, list) or not isinstance(remove, list):
        raise DailyCheckoutError("Expected lists of device IDs")
    ids = add + remove
    if (not ids or any(type(uid) is not int or not 0 < uid <= 2147483647 for uid in ids)
            or len(set(ids)) != len(ids)):
        raise DailyCheckoutError("Choose distinct devices")
    units = it_query(ITAssetUnit).options(
        defer(ITAssetUnit.photos_json), defer(ITAssetUnit.assignment_photos_json), defer(ITAssetUnit.custody_json)
    ).filter(ITAssetUnit.id.in_(ids)).order_by(ITAssetUnit.id).with_for_update().all()
    if len(units) != len(ids):
        raise DailyCheckoutError("Device not found. Refresh the pool.", 404)
    held = {row.asset_unit_id for row in DailyUnitHold.query.filter(
        DailyUnitHold.asset_unit_id.in_(ids)).with_for_update()}
    additions = set(add)
    for unit in units:
        if (unit.id in held or not _pool_available(unit)
                or bool(unit.is_daily_pool) == (unit.id in additions)):
            raise DailyCheckoutError(f"Device {unit.unit_code or unit.id} changed. Refresh the pool.", 409)
    for unit in units:
        unit.is_daily_pool = unit.id in additions
        record_transition(action_code="LOAN_POOL", actor_admin_id=actor_id, asset_unit_id=unit.id,
                          remark="Added to loan pool" if unit.is_daily_pool else "Removed from loan pool")
    db.session.commit()


def set_daily_pool(unit_id, enabled):
    from sqlalchemy.orm import load_only

    unit = it_get(ITAssetUnit, unit_id, for_update=True, options=(load_only(
        ITAssetUnit.id, ITAssetUnit.category, ITAssetUnit.status, ITAssetUnit.assigned_to_admin_id,
        ITAssetUnit.is_daily_pool, ITAssetUnit.unit_code, ITAssetUnit.asset_name,
        ITAssetUnit.hw_type, ITAssetUnit.serial_number, ITAssetUnit.brand,
        ITAssetUnit.project_code, ITAssetUnit.imei1,
    ),))
    if not unit:
        raise DailyCheckoutError("Unit not found", 404)
    if (unit.category or "Hardware").strip().lower() != "hardware":
        raise DailyCheckoutError("Loan assets pool is hardware-only")
    if (unit.status or "").lower() != "available" or unit.assigned_to_admin_id is not None or DailyUnitHold.query.get(unit.id):
        raise DailyCheckoutError("This device is no longer available. Refresh the pool.", 409)
    unit.is_daily_pool = bool(enabled)
    summary = pool_summary(unit)
    db.session.commit()
    return summary


def _notify_upcoming_returns(now):
    from .cases import notify_owner
    # A changed deadline can receive its own reminder, including on legacy inboxes.
    rows = DailyCheckoutRequest.query.filter(
        DailyCheckoutRequest.status == "assigned",
        DailyCheckoutRequest.expected_return_at > now,
        DailyCheckoutRequest.expected_return_at <= now + timedelta(hours=24),
    ).order_by(DailyCheckoutRequest.id).with_for_update().all()
    if not rows:
        return
    existing = {(rid, code) for rid, code in db.session.query(
        DailyCheckoutEvent.request_id, DailyCheckoutEvent.event_code
    ).filter(
        DailyCheckoutEvent.request_id.in_([row.id for row in rows]),
        DailyCheckoutEvent.event_code.startswith("RETURN_DUE_"),
    )}
    for row in rows:
        event = "RETURN_DUE_" + row.expected_return_at.strftime("%Y%m%d%H%M%S%f")
        if (row.id, event) in existing:
            continue
        _add_event(row.id, event, role="system")
        notify_owner(row, "Loan due within 24 hours", event)
    db.session.commit()


def mark_overdue_and_notify():
    now = utc_now()
    _notify_upcoming_returns(now)
    rows = DailyCheckoutRequest.query.filter(
        DailyCheckoutRequest.status.in_(("assigned", "return_requested")),
        DailyCheckoutRequest.overdue_notified_at.is_(None),
        DailyCheckoutRequest.expected_return_at <= now,
    ).order_by(DailyCheckoutRequest.id).with_for_update().all()
    n = 0
    for row in rows:
        previous = row.status
        if previous == "assigned":
            row.status = "overdue"
        row.overdue_notified_at = now
        _add_event(row.id, "OVERDUE", role="system", from_status=previous, to_status=row.status)
        _enqueue_email(row, "OVERDUE", {"request_code": row.request_code})
        notify_it_staff(
            "Loan assets overdue",
            f"{row.request_code} is overdue for return",
            row.id, event="overdue",
        )
        n += 1
    if n:
        db.session.commit()
        flush_outbox()
    return n


def retry_pending_pdfs():
    from .pdf_service import generate_document

    from sqlalchemy.orm import selectinload
    # Missing PDFs must be backed by a confirmed handover or completed inspection.
    assigned = DailyCheckoutRequest.query.options(
        selectinload(DailyCheckoutRequest.assignment), selectinload(DailyCheckoutRequest.documents)
    ).filter(
        db.or_(
            db.and_(DailyCheckoutRequest.status == "returned",
                    ~DailyCheckoutRequest.documents.any(DailyCheckoutDocument.doc_type == DOC_RETURN)),
            db.and_(DailyCheckoutRequest.events.any(DailyCheckoutEvent.event_code == "ACCEPTANCE_ACKNOWLEDGED"),
                    ~DailyCheckoutRequest.documents.any(DailyCheckoutDocument.doc_type == DOC_ACCEPTANCE)),
        )
    ).all()
    for row in assigned:
        details = (row.assignment.fulfillment_json or {}) if row.assignment else {}
        types_needed = [DOC_ACCEPTANCE] if details.get("accepted_at") else []
        if row.status == "returned":
            types_needed.append(DOC_RETURN)
        have = {d.doc_type for d in row.documents}
        for doc_type in types_needed:
            if doc_type in have or (doc_type == DOC_RETURN and not details.get("receiver_signature_id")):
                continue
            if doc_type == DOC_RETURN and row.status != "returned":
                continue
            try:
                generate_document(row.id, doc_type, actor=None)
            except Exception as exc:
                db.session.rollback()
                current_app.logger.warning("Day-use PDF retry failed %s %s: %s", row.id, doc_type, exc)


def flush_outbox(request_id=None):
    from .email_service import send_outbox_row

    q = DailyCheckoutOutbox.query.filter_by(status="pending")
    if request_id:
        q = q.filter_by(request_id=request_id)
    rows = q.order_by(DailyCheckoutOutbox.id.asc()).limit(50).all()
    for item in rows:
        send_outbox_row(item)
    db.session.commit()


def list_requests_for_employee(admin_id):
    from sqlalchemy.orm import selectinload
    return (
        DailyCheckoutRequest.query.filter_by(requester_admin_id=admin_id).options(
            selectinload(DailyCheckoutRequest.cases),
            selectinload(DailyCheckoutRequest.assignment), selectinload(DailyCheckoutRequest.return_row),
            selectinload(DailyCheckoutRequest.documents))
        .order_by(DailyCheckoutRequest.status.in_(tuple(OPEN_STATUSES)).desc(), DailyCheckoutRequest.id.desc())
        .limit(50)
        .all()
    )


def list_inbox(status=None):
    q = it_query(DailyCheckoutRequest)
    if status:
        q = q.filter(db.func.lower(DailyCheckoutRequest.status) == status.strip().lower())
    return q.order_by(DailyCheckoutRequest.created_at.desc(), DailyCheckoutRequest.id.desc()).limit(200).all()


def hardware_types():
    extra = (
        db.session.query(ITAssetUnit.hw_type)
        .filter(
            ITAssetUnit.is_daily_pool.is_(True),
            ITAssetUnit.hw_type.isnot(None),
            it_tenant_clause(ITAssetUnit),
        )
        .distinct()
        .all()
    )
    found = list(DEFAULT_HW_TYPES)
    for (hw,) in extra:
        name = (hw or "").strip()
        if name and name not in found:
            found.append(name)
    return found
