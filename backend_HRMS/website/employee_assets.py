"""Read-only Employee 360 asset ledger. All callers supply a tenant-checked employee."""
from io import BytesIO

from flask import jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity
from sqlalchemy import case, func, literal, or_, select, union_all
from sqlalchemy.orm import joinedload, selectinload

from . import db
from .datetime_utils import isoformat_api as iso, utc_now
from .models.daily_checkout import DailyCheckoutAssignment as Issue, DailyCheckoutRequest as Loan, DailyUnitHold
from .models.emp_detail_models import Asset
from .models.it_models import (
    ITAssetReturnRequest as Return, ITAssetUnit as Unit, ITInventoryItem as Item,
    ITInventoryQuantityAssignment as Stock, ITSoftwareLicense as License,
)
from .models.loan_case import LoanCase
from .tenant_context import tenant_column_clause


def _assignment_index(uid):
    # Page across sources before retrieving photos, notes or other details.
    def part(kind, model, name, issued, done, *criteria, tag=None, serial=None):
        return select(
            literal(kind).label("kind"), model.id.label("id"), name.label("name"),
            func.date(issued).label("issued"), done.label("done"),
            (tag if tag is not None else literal(None)).label("tag"),
            (serial if serial is not None else literal(None)).label("serial"),
        ).where(*criteria)

    return union_all(
        part("hr", Asset, Asset.name, Asset.issue_date, Asset.return_date.isnot(None), Asset.admin_id == uid),
        part("unit", Unit, Unit.asset_name, Unit.assigned_at, literal(False),
             Unit.assigned_to_admin_id == uid, tenant_column_clause(Unit.tenant_id),
             ~select(DailyUnitHold.asset_unit_id).where(DailyUnitHold.asset_unit_id == Unit.id).exists(),
             tag=func.coalesce(Unit.asset_tag, Unit.unit_code), serial=Unit.serial_number),
        part("license", License, License.name, License.assigned_at, literal(False),
             License.assigned_to_admin_id == uid, tenant_column_clause(License.tenant_id)),
        part("stock", Stock, Item.name, Stock.updated_at, literal(False),
             Stock.assigned_to_admin_id == uid, Stock.quantity > 0, Item.id == Stock.inventory_item_id,
             tenant_column_clause(Item.tenant_id)),
        part("return", Return, func.coalesce(Return.asset_name, Return.original_label),
             Return.receipt_confirmed_at, literal(True), Return.requester_admin_id == uid,
             tenant_column_clause(Return.tenant_id), Return.status == "completed"),
    ).subquery()


def _return_key(row):
    if row.asset_unit_id:
        return "unit", row.asset_unit_id
    if row.software_license_id:
        return "license", row.software_license_id
    return "stock", row.inventory_item_id


def _assignments(uid, keys):
    from .it import _emp_unit_asset, _emp_quantity_asset, _emp_license_asset

    rows = {}
    for kind, model in (("unit", Unit), ("license", License), ("stock", Stock), ("hr", Asset), ("return", Return)):
        ids = [key.id for key in keys if key.kind == kind]
        if not ids:
            continue
        owner = {Asset: Asset.admin_id, Return: Return.requester_admin_id}.get(model)
        if owner is None:
            owner = model.assigned_to_admin_id
        q = model.query.filter(model.id.in_(ids), owner == uid)
        if kind == "stock":
            q = q.filter(Stock.inventory_item.has(tenant_column_clause(Item.tenant_id))).options(joinedload(Stock.inventory_item))
        elif kind != "hr":
            q = q.filter(tenant_column_clause(model.tenant_id))
        for row in q:
            rows[kind, row.id] = row

    replies = Return.query.filter(Return.requester_admin_id == uid, tenant_column_clause(Return.tenant_id),
                                  Return.status.in_(("pending", "approved", "awaiting_stock"))).order_by(Return.id).all()
    pending = {_return_key(r): r for r in replies}
    result = []
    for key in keys:
        kind = key.kind
        row = rows.get((kind, key.id))
        if not row:
            continue
        data = dict(id=f"{kind}-{row.id}", name=key.name or "Asset", quantity=1,
                    source="HR" if kind == "hr" else "IT", status="Returned" if key.done else "Assigned")
        if kind == "hr":
            data.update(row.to_dict(), category="HR asset")
            data["id"] = f"hr-{row.id}"
        elif kind == "return":
            data.update(category=row.category, quantity=row.quantity, return_date=iso(row.receipt_confirmed_at),
                        condition=row.condition_grade, remark=row.reason, reference=row.request_code,
                        requested=iso(row.created_at), approved=iso(row.approved_at), replacement=row.replacement_label)
        else:
            item = {"unit": _emp_unit_asset, "stock": _emp_quantity_asset, "license": _emp_license_asset}[kind](row)
            data.update(category=item["category"], quantity=item.get("quantity", 1),
                        asset_tag=item.get("assetTag") or item.get("assetId"), images=item["photos"],
                        serial_number=item.get("serialNumber"), issue_date=item["assignedDate"],
                        description=" · ".join(filter(None, (item.get(k) for k in ("hwType", "brand", "make", "model")))))
            ticket = pending.get((kind, row.inventory_item_id if kind == "stock" else row.id))
            if ticket:
                data.update(status={"pending": "Return requested", "awaiting_stock": "Awaiting stock"}
                            .get(ticket.status, "Awaiting verification"),
                            reference=ticket.request_code, requested=iso(ticket.created_at), approved=iso(ticket.approved_at),
                            remark=ticket.reason, return_quantity=ticket.quantity, request_type=ticket.request_type)
        result.append(data)
    return result


def _loans(uid):
    from .daily_checkout.cases import OPEN

    active = Loan.status.in_(("assigned", "overdue", "return_requested"))
    overdue = active & or_(Loan.status == "overdue", Loan.expected_return_at <= utc_now())
    blocked = or_(active, select(DailyUnitHold.request_id).where(DailyUnitHold.request_id == Loan.id).exists(),
                  Loan.cases.any(tenant_column_clause(LoanCase.tenant_id) &
                                 (LoanCase.kind != "extension") & LoanCase.status.in_(OPEN)))
    q = db.session.query(Loan, overdue.label("late"), blocked.label("blocked")).join(Loan.assignment).filter(
        Loan.requester_admin_id == uid)
    return q, dict(active=active, overdue=overdue, returned=Loan.status == "returned", clearance=blocked)


def _loan_rows(query, *, export=False):
    from .daily_checkout.views import _staff_access
    from .plan_features import has_feature

    options = [joinedload(Loan.assignment), joinedload(Loan.return_row)]
    if not export:
        options.extend([selectinload(Loan.cases.and_(tenant_column_clause(LoanCase.tenant_id))),
                        selectinload(Loan.documents), selectinload(Loan.events)])
    can_download = None
    for row, late, blocked in query.options(*options):
        a, ret = row.assignment, row.return_row
        fulfillment = a.fulfillment_json or {}
        devices = fulfillment.get("devices") or [dict(asset_name=a.asset_name_snapshot, unit_code=a.unit_code_snapshot,
                                                     serial=a.serial_snapshot, brand=a.brand_snapshot, model=a.model_snapshot)]
        devices = [{k: device.get(k) for k in ("asset_name", "unit_code", "serial", "brand", "model", "remarks")}
                   for device in devices]
        data = dict(id=row.id, reference=row.request_code, name=devices[0]["asset_name"] or row.requested_hw_type,
                    devices=devices, accessories=fulfillment.get("accessories") or [],
                    issue_date=iso(a.assigned_at), due=iso(row.expected_return_at), overdue=bool(late),
                    clearance=bool(blocked), condition_out=a.condition_out, condition=ret.condition_in if ret else None,
                    return_date=iso(ret.received_at or ret.completed_at) if ret else None,
                    remark=ret.remarks if ret else None,
                    status={"assigned": "On loan", "return_requested": "Return requested",
                            "closed_loss": "Closed loss"}.get(row.status, row.status.replace("_", " ").capitalize()))
        if not export:
            docs = [d.doc_type for d in row.documents if d.doc_type in ("acceptance", "return_ack")]
            if docs and can_download is None:
                can_download = (str(row.requester_admin_id) == str(get_jwt_identity())
                                and has_feature("dashboard_my_assets")) or _staff_access()
            data.update(documents=docs, can_download=bool(can_download),
                        cases=[dict(kind=c.kind, status=c.status, reason=c.reason, due=iso(c.requested_due))
                               for c in row.cases],
                        events=[dict(label=e.event_code, at=iso(e.occurred_at)) for e in row.events])
        yield data


def _counts(q, filters):
    columns = [func.count(case((expr, 1))).label(key) for key, expr in filters.items()]
    return dict(q.with_entities(func.count().label("total"), *columns).one()._mapping)


def asset_page(employee, section):
    uid = employee.id
    page = request.args.get("page", type=int) if "page" in request.args else 1
    status = request.args.get("status", "all")
    if not page or not 1 <= page <= 1000000:
        return jsonify(success=False, message="Invalid page"), 400
    if section == "loans":
        size = 5
        q, filters = _loans(uid)
        order = (Issue.assigned_at.desc(), Loan.id.desc())
    else:
        size = 10
        index = _assignment_index(uid)
        cols = index.c
        q = db.session.query(index)
        filters = dict(active=cols.done.is_(False), returned=cols.done.is_(True))
        order = (cols.done, cols.issued.desc(), cols.kind, cols.id.desc())
    if status != "all" and status not in filters:
        return jsonify(success=False, message="Invalid status"), 400
    counts = _counts(q, filters)
    if status != "all":
        q = q.filter(filters[status])
    term = request.args.get("search", "").strip()[:120]
    if section == "assignments" and term:
        q = q.filter(or_(*(func.lower(field).contains(term.lower(), autoescape=True)
                           for field in (cols.name, cols.tag, cols.serial))))
        total = q.count()
    else:
        total = counts["total" if status == "all" else status]
    q = q.order_by(*order).offset((page - 1) * size).limit(size)
    rows = list(_loan_rows(q)) if section == "loans" else _assignments(uid, q.all())
    return jsonify(success=True, items=rows, counts=counts, total=total, page=page, per_page=size)


def export_assets(employee):
    import xlsxwriter

    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}) as book:
        heading = book.add_format({"bg_color": "#007661", "font_color": "white", "bold": True})
        def sheet(name, titles):
            tab = book.add_worksheet(name)
            tab.write_row(0, 0, titles, heading)
            tab.set_column(0, len(titles)-1, 23)
            tab.freeze_panes(1, 0)
            return tab

        tab = sheet("Assignments", ["Employee ID", "Asset", "Source", "Tag", "Serial", "Qty", "Issued / updated",
                                    "Returned", "Status", "Replacement"])
        index = _assignment_index(employee.id)
        keys = db.session.query(index).order_by(index.c.issued.desc(), index.c.kind, index.c.id.desc()).all()
        for i, r in enumerate(_assignments(employee.id, keys), 1):
            tab.write_row(i, 0, [employee.emp_id, r["name"], r["source"], r.get("asset_tag"), r.get("serial_number"),
                                 r["quantity"], r.get("issue_date"), r.get("return_date"), r["status"], r.get("replacement")])
        tab = sheet("Loans", ["Employee ID", "Loan ID", "Devices", "Accessories", "Issued", "Due", "Returned",
                              "Status", "Overdue", "Exit clearance outstanding"])
        q, _ = _loans(employee.id)
        for i, r in enumerate(_loan_rows(q.order_by(Issue.assigned_at.desc(), Loan.id.desc()).yield_per(100), export=True), 1):
            devices = ", ".join(" ".join(filter(None, (d["asset_name"], d["unit_code"], d["serial"]))) for d in r["devices"])
            extras = ", ".join(f"{a.get('description')} x {a.get('quantity', 1)}" for a in r["accessories"])
            tab.write_row(i, 0, [employee.emp_id, r["reference"], devices, extras, r["issue_date"], r["due"],
                                 r["return_date"], r["status"], r["overdue"], r["clearance"]])
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f"assets-{employee.id}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
