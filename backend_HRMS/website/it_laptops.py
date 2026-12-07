"""Laptop identity for the IT workspace, shared by its searches and asset actions."""

from flask import has_request_context, request

from . import db
from .itam.tenancy import it_tenant_clause
from .models.it_models import ITAssetUnit, ITInventoryItem


def _type(column):
    return db.func.lower(db.func.trim(db.func.coalesce(column, "")))


def catalog_laptop():
    item = ITInventoryItem
    return db.and_(
        _type(item.hw_type).in_(("laptop", "laptops")),
        _type(item.category) == "hardware",
        _type(item.inventory_category).in_(("", "it assets")),
    )


def unit_laptop():
    # Explicit unit types win; older untyped units inherit their catalog type.
    unit_type = _type(ITAssetUnit.hw_type)
    return db.and_(
        _type(ITAssetUnit.category).in_(("", "hardware")),
        db.or_(
            unit_type.in_(("laptop", "laptops")),
            db.and_(unit_type == "", ITAssetUnit.inventory_item_id.in_(
                db.select(ITInventoryItem.id).where(it_tenant_clause(ITInventoryItem), catalog_laptop()).correlate(None)
            )),
        ),
    )

def laptop_workspace():
    return has_request_context() and (
        request.headers.get("X-IT-Laptops") == "1" or request.args.get("laptops") == "1"
    )


def laptop_unit_ids():
    return db.select(ITAssetUnit.id).where(it_tenant_clause(ITAssetUnit), unit_laptop()).correlate(None)


def laptop_scope(model):
    from .models.daily_checkout import DailyCheckoutRequest
    from .models.it_models import (
        ITAssetAssignment, ITAssetReturnRequest, ITAssetTransition, ITDeletedAssetLog,
        ITInventoryQuantityAssignment, ITRemovedAsset, ITSoftwareLicense,
    )

    if model is ITInventoryItem:
        return catalog_laptop()
    if model is ITAssetUnit:
        return unit_laptop()
    if model in (ITInventoryQuantityAssignment, ITSoftwareLicense):
        return db.false()
    if model in (ITAssetReturnRequest, ITAssetAssignment, ITAssetTransition, ITDeletedAssetLog, ITRemovedAsset):
        return model.asset_unit_id.in_(laptop_unit_ids())
    if model is DailyCheckoutRequest:
        return _type(model.requested_hw_type).in_(("laptop", "laptops"))
    return None

def laptop_list_params(params):
    """Use database pagination for the IT workspace even when legacy pagination is off."""
    from .query_utils import ListParams

    if not laptop_workspace() or "page" not in request.args:
        return params
    return ListParams(
        page=max(1, min(request.args.get("page", 1, type=int), 1000000)),
        per_page=10,
        search=(request.args.get("q") or "").strip(),
        sort=(request.args.get("sort") or "").strip(),
        summary=(request.args.get("fields") or "").lower() == "summary",
    )
