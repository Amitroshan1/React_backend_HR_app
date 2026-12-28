"""Tenant-scoped eligibility and locking shared by selection and handover."""
from flask import current_app
from sqlalchemy import and_, func, or_

from .. import db
from ..models.daily_checkout import DailyUnitHold
from ..models.it_models import ITAssetReturnRequest, ITAssetUnit, ITInventoryItem
from .tenancy import it_get, it_query, it_tenant_clause

OPEN_RETURN_STATUSES = ("pending", "approved", "awaiting_stock")

_TYPE_ALIASES = {
    name: group
    for group in (("laptop", "laptops"), ("mobile", "mobiles"), ("tablet", "tablets"), ("desktop", "desktops"))
    for name in group
}

# Only the small identity columns, so sorting never drags photo JSON along.
CANDIDATE_COLUMNS = (
    ITAssetUnit.id, ITAssetUnit.asset_name, ITAssetUnit.unit_code, ITAssetUnit.hw_type,
    ITAssetUnit.brand, ITAssetUnit.make, ITAssetUnit.model, ITAssetUnit.serial_number,
    ITAssetUnit.imei1, ITAssetUnit.imei2, ITAssetUnit.project_code, ITAssetUnit.project_ref_code,
    ITAssetUnit.asset_tag, ITAssetUnit.device_type, ITAssetUnit.device_location,
    ITInventoryItem.hw_type.label("item_hw_type"), ITInventoryItem.location.label("item_location"),
)


def replacement_enabled():
    return current_app.config.get("IT_REPLACEMENTS_ENABLED", True)


def unit_label(unit):
    return " · ".join(dict.fromkeys(str(part) for part in (
        unit.asset_name, unit.model, unit.unit_code, unit.serial_number,
    ) if part))[:600]


def is_hardware(unit):
    """Older units may have a blank category; inventory treats those as hardware."""
    return (unit.category or "").strip().lower() in ("", "hardware")


def _norm(column):
    return func.lower(func.trim(func.coalesce(column, "")))


def eligible_units(original):
    """Prefer explicit unit type, inherit the catalog type for older imports."""
    unit, item = ITAssetUnit, ITInventoryItem
    query = it_query(unit).join(item, unit.inventory_item_id == item.id).filter(
        item.archived_at.is_(None), unit.id != original.id,
        _norm(unit.category).in_(("", "hardware")),
        func.lower(unit.status) == "available", unit.assigned_to_admin_id.is_(None),
        or_(unit.is_daily_pool.is_(None), unit.is_daily_pool.is_(False)),
        ~db.session.query(DailyUnitHold.asset_unit_id).filter(DailyUnitHold.asset_unit_id == unit.id).exists(),
    )
    kind = (original.hw_type or "").strip()
    if not kind:
        kind = (db.session.query(item.hw_type).filter(item.id == original.inventory_item_id).scalar() or "").strip()
    if not kind:
        return query.filter(unit.inventory_item_id == original.inventory_item_id)
    kind = kind.lower()
    types = _TYPE_ALIASES.get(kind, (kind,))
    unit_type = _norm(unit.hw_type)
    return query.filter(or_(
        unit_type.in_(types),
        and_(unit_type == "", _norm(item.hw_type).in_(types)),
    ))


def eligible_count(query):
    return int(query.with_entities(func.count(ITAssetUnit.id)).order_by(None).scalar() or 0)


def candidate_details(row):
    return {
        "id": row.id,
        "label": unit_label(row),
        "assetName": row.asset_name,
        "unitCode": row.unit_code,
        "hwType": (row.hw_type or "").strip() or (row.item_hw_type or "").strip(),
        "brand": row.brand,
        "make": row.make,
        "model": row.model,
        "serialNumber": row.serial_number,
        "imei1": row.imei1,
        "imei2": row.imei2,
        "projectCode": row.project_code,
        "projectRefCode": row.project_ref_code,
        "assetTag": row.asset_tag,
        "deviceType": row.device_type,
        "location": (row.device_location or "").strip() or (row.item_location or "").strip() or None,
    }


def open_return_request(**ref):
    """Open request on an asset, read without locking so it cannot deadlock with handover."""
    model = ITAssetReturnRequest
    return (db.session.query(model.request_code, model.quantity)
            .filter_by(**ref)
            .filter(it_tenant_clause(model), model.status.in_(OPEN_RETURN_STATUSES))
            .first())


def lock_handover_units(original_id, replacement_id):
    ids = sorted({original_id, replacement_id} - {None})
    parents = dict(it_query(ITAssetUnit).filter(ITAssetUnit.id.in_(ids)).with_entities(
        ITAssetUnit.id, ITAssetUnit.inventory_item_id).all())
    if len(parents) != len(ids):
        return None, None
    for item_id in sorted(set(parents.values())):
        if not it_get(ITInventoryItem, item_id, for_update=True):
            return None, None
    units = {}
    for unit_id in ids:
        unit = it_get(ITAssetUnit, unit_id, for_update=True)
        if not unit or unit.inventory_item_id != parents[unit_id]:
            return None, None
        units[unit_id] = unit
    return units[original_id], units.get(replacement_id)
