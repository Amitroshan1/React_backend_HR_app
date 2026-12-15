"""Tenant-scoped eligibility and locking shared by selection and handover."""
from flask import current_app
from sqlalchemy import func

from .. import db
from ..models.daily_checkout import DailyUnitHold
from ..models.it_models import ITAssetUnit, ITInventoryItem
from .tenancy import it_get, it_query


def replacement_enabled():
    return current_app.config.get("IT_REPLACEMENTS_ENABLED", True)


def unit_label(unit):
    return " · ".join(dict.fromkeys(str(part) for part in (
        unit.asset_name, unit.model, unit.unit_code, unit.serial_number,
    ) if part))[:600]


def eligible_units(original):
    """Prefer explicit unit type, inherit the catalog type for older imports."""
    unit, item = ITAssetUnit, ITInventoryItem
    query = it_query(unit).join(item, unit.inventory_item_id == item.id).filter(
        item.archived_at.is_(None), unit.id != original.id,
        func.lower(unit.category) == "hardware",
        func.lower(unit.status) == "available", unit.assigned_to_admin_id.is_(None),
        ~db.session.query(DailyUnitHold.asset_unit_id).filter(DailyUnitHold.asset_unit_id == unit.id).exists(),
    )
    kind = (original.hw_type or "").strip() or (original.inventory_item.hw_type or "").strip()
    if not kind:
        return query.filter(unit.inventory_item_id == original.inventory_item_id)
    types = ("laptop", "laptops") if kind.lower() in ("laptop", "laptops") else (kind.lower(),)
    effective = func.coalesce(func.nullif(func.trim(unit.hw_type), ""), func.trim(item.hw_type))
    return query.filter(func.lower(effective).in_(types))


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
