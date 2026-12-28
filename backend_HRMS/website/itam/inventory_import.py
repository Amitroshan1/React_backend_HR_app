"""Validate and atomically receive inventory from the Add New Assets CSV templates."""

import csv
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date

from flask import current_app, jsonify, request
from flask_jwt_extended import jwt_required
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy.exc import IntegrityError, OperationalError

from .. import db
from ..it import (
    _current_admin, _ensure_it_write_schema, _err, _it_integrity_err, _it_operational_err,
    _is_mobile_tablet_hw, _new_asset_unit_code, _next_code, _ok, _remember_device_type,
    it_bp,
)
from ..models.it_models import ITAssetTransition, ITAssetUnit, ITInventoryItem
from ..models.tenant import Tenant
from ..module_access import module_denied, operation_allowed
from ..plan_features import can_access_inventory_panel
from ..tenant_context import get_current_tenant_id
from .tenancy import it_query
from .transition_service import TransitionValidationError, record_transition

MAX_BYTES = 1024 * 1024
SIZE_ERROR = "The CSV file must be 1 MB or smaller."
MAX_ROWS = 200
MAX_QUANTITY = 100_000
REVIEW_SECONDS = 3600

# Ordered template fields and required values. Types come from the selected form, outside the CSV.
FORMATS = {
    "hardware": ("brand make project_code asset_code serial_number device_type remarks",
                 "brand make asset_code serial_number"),
    "laptop": ("brand make asset_code serial_number device_type remarks",
               "brand make asset_code serial_number"),
    "mobile": ("brand project_name project_code serial_number imei1 imei2 device_type device_location remarks",
               "brand project_name serial_number"),
    "quantity": ("name quantity remarks", "name quantity"),
    "stock": ("name vendor quantity purchase_date location remarks", "name vendor quantity purchase_date"),
    "vehicle": ("fleet make model project_code registration vendor purchase_date location",
                "fleet make model registration purchase_date"),
    "equipment": ("name location asset_tag make model project_code vendor purchase_date",
                  "name location asset_tag purchase_date"),
}
SELECTIONS = {
    ("IT Assets", "Hardware"): "hardware",
    ("IT Assets", "Accessories"): "quantity",
    ("IT Assets", "Consumables"): "quantity",
    ("Fixed Assets", "Stock"): "stock",
    ("Infrastructure Assets", "Stock"): "stock",
    ("Infrastructure Assets", "Equipment"): "equipment",
    ("Transport Assets", "Vehicle"): "vehicle",
}
LENGTHS = {
    "brand": 100, "make": 100, "model": 100, "asset_code": 60, "serial_number": 120,
    "imei1": ITAssetUnit.imei1.type.length, "imei2": ITAssetUnit.imei2.type.length,
    "device_type": 40, "project_name": 120, "project_code": 120, "device_location": 200,
    "name": 150, "vendor": 150, "location": 120, "remarks": 500, "fleet": 100,
    "registration": 60, "asset_tag": 60, "quantity": 6, "purchase_date": 10,
}


def _selection(data):
    inventory = data.get("inventory_category", "").strip()
    category = data.get("category", "").strip()
    asset_type = data.get("hw_type", "").strip()
    kind = SELECTIONS.get((inventory, category))
    if (not kind or (kind == "stock") != (not asset_type) or len(asset_type) > 40
            or (asset_type and (asset_type.startswith("__") or not asset_type.isprintable()))):
        raise ValueError("Select a valid inventory category and asset type.")
    if kind == "hardware" and _is_mobile_tablet_hw(asset_type):
        kind = "mobile"
    elif kind == "hardware" and str(asset_type or "").strip().lower() == "laptop":
        kind = "laptop"
    return inventory, category, asset_type, kind


def _read_rows(content, columns, legacy_columns=()):
    try:
        reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        header = [value.strip().lower() for value in next(reader, [])]
        if legacy_columns and len(header) == len(legacy_columns) and set(header) == set(legacy_columns):
            columns = legacy_columns
        if len(header) != len(columns) or set(header) != set(columns):
            raise ValueError("The CSV headers do not match the template for this selection.")
        rows, errors = [], defaultdict(list)
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not any(value.strip() for value in values):
                continue
            if len(rows) + len(errors) >= MAX_ROWS:
                raise ValueError(f"Upload at most {MAX_ROWS} data rows per file.")
            if len(values) != len(header):
                errors[line].append(f"Expected {len(header)} columns.")
                continue
            rows.append((line, {key: value.strip() for key, value in zip(header, values)}))
        if not rows and not errors:
            raise ValueError("Add at least one data row to the CSV.")
        return rows, errors
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Upload a UTF-8 CSV file with valid quoting.") from exc


def _row_errors(row, required):
    errors = []
    for field, value in row.items():
        if not value and field in required:
            errors.append(f"{field} is required.")
        elif value and (len(value) > LENGTHS[field] or "\x00" in value
                        or (field != "remarks" and not value.isprintable())):
            errors.append(f"{field} must contain valid text of at most {LENGTHS[field]} characters.")
    if row.get("quantity") and (
        not re.fullmatch(r"[0-9]{1,6}", row["quantity"]) or not 1 <= int(row["quantity"]) <= MAX_QUANTITY
    ):
        errors.append(f"quantity must be a whole number between 1 and {MAX_QUANTITY}.")
    if row.get("purchase_date"):
        try:
            if date.fromisoformat(row["purchase_date"]).isoformat() != row["purchase_date"]:
                raise ValueError
        except ValueError:
            errors.append("purchase_date must be a valid date in YYYY-MM-DD format.")
    if row.get("registration") and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{3,59}", row["registration"]):
        errors.append("registration must contain 4–60 letters, numbers, spaces, or hyphens.")
    return errors


def _identity_values(kind, row):
    if kind in ("hardware", "laptop"):
        return [("code", row["asset_code"]), ("serial", row["serial_number"])]
    if kind == "mobile":
        # IMEI fields may contain shared placeholders such as N/A.
        return [("serial", row["serial_number"])]
    if kind == "vehicle":
        return [("registration", re.sub(r"[ -]", "", row["registration"]))]
    if kind == "equipment":
        return [("code", row["asset_tag"]), ("tag", row["asset_tag"])]
    return []


def _check_identifiers(rows, kind, errors, *, locked):
    identities = defaultdict(set)
    seen = {}
    for line, row in rows:
        for label, value in _identity_values(kind, row):
            if not value:
                continue
            key = (label, value.lower())
            if key in seen:
                errors[line].append(f"Duplicate {label} also used on row {seen[key]}.")
            else:
                seen[key] = line
            identities[label].add(key[1])

    columns = {
        "code": (ITAssetUnit.unit_code,), "serial": (ITAssetUnit.serial_number,),
        "tag": (ITAssetUnit.asset_tag, ITAssetUnit.serial_number),
        "registration": (ITAssetUnit.unit_code, ITAssetUnit.serial_number),
    }
    for label, values in identities.items():
        for column in columns[label]:
            normalized = db.func.lower(db.func.trim(column))
            if label == "registration":
                normalized = db.func.replace(db.func.replace(normalized, " ", ""), "-", "")
            query = it_query(ITAssetUnit).with_entities(normalized).filter(normalized.in_(values))
            if locked:
                query = query.with_for_update()
            for (value,) in query.all():
                message = f"{label} already exists in this inventory."
                # Some database collations also equate accented and unaccented text.
                line = seen.get((label, value))
                if line is None:
                    line = min(seen[label, requested] for requested in values)
                if message not in errors[line]:
                    errors[line].append(message)


def _receive_rows(rows, selection, actor, batch_id):
    inventory, category, asset_type, kind = selection
    quantity_managed = kind in ("quantity", "stock")
    catalog_groups = {}
    for index, (_, row) in enumerate(rows):
        name = row.get("brand") or row.get("fleet") or row.get("name")
        # Hardware is grouped by brand, like the manual form. Keep stock lots,
        # vehicle purchases and installed equipment with their own purchase details.
        group = name.casefold() if kind in ("hardware", "laptop", "mobile") else index
        item = catalog_groups.get(group)
        notes = row.get("remarks") or None
        if item is None:
            quantity = int(row["quantity"]) if quantity_managed else 0
            item = ITInventoryItem(
                tenant_id=get_current_tenant_id(), created_by_admin_id=actor.id,
                inventory_code=_next_code("INV", ITInventoryItem, "inventory_code"),
                name=name, category=category, inventory_category=inventory, hw_type=asset_type or None,
                vendor=row.get("vendor") or None, location=row.get("location") or None, notes=notes,
                purchase_date=date.fromisoformat(row["purchase_date"]) if row.get("purchase_date") else None,
                total_quantity=quantity, available_quantity=quantity,
            )
            db.session.add(item)
            db.session.flush()
            catalog_groups[group] = item
        elif notes and not item.notes:
            item.notes = notes

        unit = None
        if not quantity_managed:
            code = row.get("asset_code") or row.get("registration") or row.get("asset_tag")
            # Mobile stores Project name in place of Model; laptop stores Model in make and the asset code in model.
            project_name = row.get("project_name") if kind == "mobile" else row.get("project_code")
            model = (
                project_name if kind == "mobile"
                else row.get("asset_code") if kind == "laptop"
                else row.get("asset_code") or row.get("model") or row.get("make")
            ) or "—"
            unit = ITAssetUnit(
                tenant_id=item.tenant_id, inventory_item_id=item.id, asset_name=item.name,
                category=category, hw_type=asset_type, unit_code=code or _new_asset_unit_code(asset_type),
                brand=row.get("brand") or row.get("fleet") or row.get("make") or name,
                make=row.get("make") or None, model=model,
                serial_number=row.get("serial_number") or row.get("registration") or row.get("asset_tag"),
                asset_tag=row.get("asset_tag"), device_type=row.get("device_type") or None,
                imei1=row.get("imei1") or None, imei2=row.get("imei2") or None,
                project_code=project_name or None,
                project_ref_code=(row.get("project_code") or None) if kind == "mobile" else None,
                device_location=row.get("device_location") or None,
                status="available",
            )
            if unit.device_type:
                _remember_device_type(unit.device_type)
            db.session.add(unit)
            item.total_quantity += 1
            item.available_quantity += 1
            db.session.flush()
        related = {"kind": "catalog_create" if quantity_managed else "bulk_import"}
        if index == 0:
            related["inventory_import_batch"] = batch_id
        record_transition(
            action_code="RECEIVE", remark=notes or f"Received {name} via inventory CSV",
            actor_admin_id=actor.id, inventory_item_id=item.id, asset_unit_id=unit.id if unit else None,
            to_status="available", related=related, config=current_app.config,
        )


@it_bp.route("/inventory/items/bulk-import", methods=["GET", "POST"])
@jwt_required()
def inventory_bulk_import():
    if not can_access_inventory_panel() or not operation_allowed("inventory"):
        return module_denied("inventory")
    if request.content_length is not None and request.content_length > MAX_BYTES + 16 * 1024:
        return _err(SIZE_ERROR, 413)
    try:
        selection = _selection(request.args if request.method == "GET" else request.form)
    except ValueError as exc:
        return _err(str(exc), 400)
    kind = selection[-1]
    columns, required = (value.split() for value in FORMATS[kind])
    if request.method == "GET":
        return _ok({"columns": columns, "required": required, "max_rows": MAX_ROWS, "max_bytes": MAX_BYTES})

    upload = request.files.get("file")
    if upload is None or not (upload.filename or "").lower().endswith(".csv"):
        return _err("Choose a .csv file.", 400)
    content = upload.stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        return _err(SIZE_ERROR, 413)
    try:
        # Older Mobile/Tablet templates used project_code for Project name.
        legacy = [c for c in columns if c != "project_name"] if kind == "mobile" else ()
        rows, errors = _read_rows(content, columns, legacy)
    except ValueError as exc:
        return _err(str(exc), 400)
    if kind == "mobile":
        for _, row in rows:
            if "project_name" not in row:
                row["project_name"] = row["project_code"]
                row["project_code"] = ""

    actor = _current_admin()
    if not actor:
        return _err("Unauthorized", 401)
    tenant_id = get_current_tenant_id()
    review = [tenant_id, actor.id, *selection, hashlib.sha256(content).hexdigest()]
    serializer = URLSafeTimedSerializer(current_app.secret_key or current_app.config["JWT_SECRET_KEY"],
                                        salt="it-inventory-csv-review")
    token = request.form.get("review_token")
    batch_id = None
    if token is not None:
        try:
            approved_review, batch_id = serializer.loads(token, max_age=REVIEW_SECONDS)
        except (BadData, ValueError):
            return _err("Review the CSV again before importing.", 400)
        if approved_review != review:
            return _err("The file or inventory selection changed. Review the CSV again.", 400)

    if batch_id:
        _ensure_it_write_schema()
    try:
        if batch_id:
            Tenant.query.filter_by(id=tenant_id).with_for_update().first()
            receipt = it_query(ITAssetTransition).filter(
                ITAssetTransition.action_code == "RECEIVE",
                ITAssetTransition.related_json["inventory_import_batch"].as_string() == batch_id,
            ).with_for_update().first()
            if receipt:
                return _ok({"imported_rows": len(rows), "already_imported": True}, "Inventory already imported")

        for line, row in rows:
            problems = _row_errors(row, required)
            if problems:
                errors[line].extend(problems)
        if not errors:
            _check_identifiers(rows, kind, errors, locked=bool(batch_id))
        if errors:
            details = [{"row": line, "messages": messages} for line, messages in sorted(errors.items())]
            return jsonify(success=False, errors=details, message="Fix the CSV and review it again."), 422
        if not batch_id:
            # Ignore CSV row and header order for replay detection. Bind the
            # confirmation separately to the exact uploaded bytes.
            canonical_rows = sorted(json.dumps(row, sort_keys=True) for _, row in rows)
            batch_id = hashlib.sha256(json.dumps([selection, canonical_rows]).encode()).hexdigest()
            return _ok({
                "rows": [{"row": line, "values": row} for line, row in rows], "errors": [],
                "review_token": serializer.dumps([review, batch_id]),
            })
        _receive_rows(rows, selection, actor, batch_id)
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        return _it_integrity_err(exc)
    except OperationalError as exc:
        db.session.rollback()
        return _it_operational_err(exc)
    except TransitionValidationError as exc:
        db.session.rollback()
        return _err(str(exc), 400)
    except Exception:
        db.session.rollback()
        raise
    return _ok({"imported_rows": len(rows)}, "Inventory imported", 201)
