"""Exercise linked asset details and photos through the inventory and parcel APIs."""
import base64
import struct
import zlib
from datetime import date

import pytest

PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

from it_perf_support import OTHER_TENANT_ADMIN_ID, it_headers, make_app, seed
from website import db
from website.models.it_models import (
    ITAssetTransition,
    ITAssetUnit,
    ITInventoryItem,
    ITParcelExport,
    ITParcelExportItem,
)


def test_export_list_fills_asset_details_from_linked_unit():
    app = make_app()
    with app.app_context():
        db.create_all()
        seed(n=1)
        db.session.add(
            ITInventoryItem(
                id=40,
                tenant_id=1,
                inventory_code="INV-40",
                name="Dell Latitude",
                category="Hardware",
                inventory_category="IT Assets",
                hw_type="Laptop",
                purchase_date=date(2025, 3, 12),
            )
        )
        db.session.flush()
        db.session.add(
            ITAssetUnit(
                id=500,
                inventory_item_id=40,
                unit_code="LAP-500",
                asset_name="Dell Latitude",
                category="Hardware",
                hw_type="Laptop",
                brand="Dell",
                make="Latitude",
                model="LAT-500",
                serial_number="SN-VIEW-500",
                status="exported",
            )
        )
        db.session.flush()
        export = ITParcelExport(
            tenant_id=1,
            export_code="EXP-VIEW-1",
            destination="Pune Branch",
            exported_by_name="Ravi",
            inventory_category="IT Assets",
        )
        db.session.add(export)
        db.session.flush()
        db.session.add(
            ITParcelExportItem(
                parcel_export_id=export.id,
                asset_unit_id=500,
                asset_name="Dell Latitude",
                serial_number=None,
                brand=None,
                make=None,
                model=None,
            )
        )
        db.session.commit()

    client = app.test_client()
    res = client.get("/api/it/parcels/exports?page=1&per_page=50", headers=it_headers(app))
    body = res.get_json() or {}
    assert res.status_code == 200, body
    row = next((e for e in body.get("exports") or [] if e.get("exportCode") == "EXP-VIEW-1"), None)
    assert row, body
    assert row["to"] == "Pune Branch"
    assert row["exportedBy"] == "Ravi"
    assets = row.get("assets") or []
    assert len(assets) == 1
    asset = assets[0]
    assert asset["assetName"] == "Dell Latitude"
    assert asset["serialNo"] == "SN-VIEW-500"
    assert asset["brand"] == "Dell"
    assert asset["make"] == "Latitude"
    assert asset["model"] == "LAT-500"
    assert asset["hwType"] == "Laptop"
    assert asset["laptopCode"] == "LAT-500"
    assert asset["unitCode"] == "LAP-500"
    assert asset["purchaseDate"] == "2025-03-12"
    for key in ("assetName", "serialNo", "brand", "make", "model", "hwType"):
        assert str(asset.get(key) or "").strip(), f"blank {key}: {asset}"


def test_export_list_shows_legacy_inline_unit_photo(tmp_path):
    app = make_app()
    app.static_folder = str(tmp_path / "static")
    (tmp_path / "static").mkdir()
    with app.app_context():
        db.create_all()
        seed(n=1)
        db.session.add(
            ITInventoryItem(
                id=41,
                tenant_id=1,
                inventory_code="INV-41",
                name="Handset",
                category="Hardware",
                inventory_category="IT Assets",
                hw_type="Mobile",
                photos_json=[PNG],
            )
        )
        db.session.flush()
        db.session.add(
            ITAssetUnit(
                id=501,
                inventory_item_id=41,
                unit_code="MOBILE-f85f4711868b",
                asset_name="ewreew",
                category="Hardware",
                hw_type="Mobile",
                brand="ewreew",
                model="eewereeew",
                serial_number="wrererwerwe",
                imei1="231312312323123",
                project_code="1122334",
                status="exported",
                photos_json=[PNG],
            )
        )
        db.session.flush()
        export = ITParcelExport(
            tenant_id=1,
            export_code="EXP-0006",
            destination="wefwe",
            id_no="2432",
            exported_by_name="sfsf",
            inventory_category="IT Assets",
            parcel_photos_json=[PNG],
        )
        db.session.add(export)
        db.session.flush()
        db.session.add(
            ITParcelExportItem(
                parcel_export_id=export.id,
                asset_unit_id=501,
                asset_name="ewreew",
                serial_number="wrererwerwe",
                individual_photo_json=None,
            )
        )
        db.session.commit()

    client = app.test_client()
    res = client.get("/api/it/parcels/exports?page=1&per_page=50", headers=it_headers(app))
    body = res.get_json() or {}
    assert res.status_code == 200, body
    row = next((e for e in body.get("exports") or [] if e.get("exportCode") == "EXP-0006"), None)
    assert row, body
    assert row["photos"] and row["photos"][0].startswith("/api/files/signed/")
    assert "data:" not in row["photos"][0]
    asset = (row.get("assets") or [None])[0]
    assert asset["individualPhoto"]
    assert asset["assetPhoto"] == PNG
    assert asset["individualPhoto"] == PNG

    again = client.get("/api/it/parcels/exports?page=1&per_page=50", headers=it_headers(app))
    assert again.status_code == 200, again.get_json()


def test_qty_export_detail_uses_stock_photo_from_export_log(tmp_path):
    """Keyboard-style qty exports have no unit. The photo lives on the inventory item."""
    app = make_app()
    app.static_folder = str(tmp_path / "static")
    (tmp_path / "static").mkdir()
    with app.app_context():
        db.create_all()
        seed(n=1)
        db.session.add(
            ITInventoryItem(
                id=42,
                tenant_id=1,
                inventory_code="INV-42",
                name="zebronics key board",
                category="Stock",
                inventory_category="IT Assets",
                photos_json=[PNG],
            )
        )
        db.session.flush()
        export = ITParcelExport(
            tenant_id=1,
            export_code="EXP-0004",
            destination="wqdwqw",
            exported_by_name="qdsawdqsdws",
            inventory_category="IT Assets",
        )
        db.session.add(export)
        db.session.flush()
        for _ in range(2):
            db.session.add(
                ITParcelExportItem(
                    parcel_export_id=export.id,
                    asset_unit_id=None,
                    inventory_item_id=None,
                    asset_name="zebronics key board",
                    serial_number=None,
                    individual_photo_json=None,
                )
            )
        db.session.add(
            ITAssetTransition(
                tenant_id=1,
                transition_code="TR-EXP-0004",
                action_code="EXPORT",
                inventory_item_id=42,
                remark="Parcel export EXP-0004 to wqdwqw — shipment recorded for parcel log",
                related_json={
                    "kind": "parcel_export",
                    "parcel_export_id": export.id,
                    "asset_name": "zebronics key board",
                },
            )
        )
        db.session.commit()

    client = app.test_client()
    res = client.get("/api/it/parcels/exports?page=1&per_page=50", headers=it_headers(app))
    body = res.get_json() or {}
    assert res.status_code == 200, body
    row = next((e for e in body.get("exports") or [] if e.get("exportCode") == "EXP-0004"), None)
    assert row, body
    assets = row.get("assets") or []
    assert len(assets) == 2
    for asset in assets:
        assert asset["assetName"] == "zebronics key board"
        assert asset["inventoryItemId"] == 42
        assert asset["assetPhoto"] == PNG
        assert asset["shipmentPhoto"] is None


@pytest.mark.parametrize("inventory_category, category, serialized", [
    ("IT Assets", "Hardware", True),
    ("Fixed Assets", "Stock", False),
    ("Transport Assets", "Vehicle", True),
    ("Infrastructure Assets", "Equipment", True),
])
def test_inventory_and_parcel_show_saved_photo_and_preserve_shipment_evidence(
    tmp_path, inventory_category, category, serialized,
):
    from website.files import files_bp
    from website.itam.media import persist_itam_media
    from website.models.Admin_models import Admin
    from website.secure_file_service import build_signed_file_url
    from flask_jwt_extended import create_access_token

    app = make_app()
    app.static_folder = str(tmp_path / "static")
    app.register_blueprint(files_bp, url_prefix="/api/files")
    stock_id, unit_id, sibling_id = 420, 520, 521
    with app.app_context():
        db.create_all()
        seed(n=1)
        shipment_key = persist_itam_media(PNG, "parcels", tenant_id=1)
        db.session.add(ITInventoryItem(
            id=stock_id, tenant_id=1, inventory_code="INV-photo", name="Shared asset name",
            category=category, inventory_category=inventory_category,
        ))
        db.session.flush()
        if serialized:
            for asset_id, status in ((unit_id, "exported"), (sibling_id, "available")):
                db.session.add(ITAssetUnit(
                    id=asset_id, inventory_item_id=stock_id, unit_code=f"PHOTO-{asset_id}",
                    category=category, asset_name="Shared asset name", status=status,
                ))
        shipment = ITParcelExport(tenant_id=1, export_code="EXP-photos", destination="Test office")
        db.session.add(shipment)
        db.session.flush()
        db.session.add_all([
            ITParcelExportItem(
                parcel_export_id=shipment.id, asset_unit_id=unit_id if serialized else None,
                inventory_item_id=stock_id, asset_name="Shared asset name", individual_photo_json=shipment_key,
            ),
            ITParcelExportItem(parcel_export_id=shipment.id, asset_name="Shared asset name"),
        ])
        db.session.commit()

    client, headers = app.test_client(), it_headers(app)
    path = f"/api/it/inventory/items/{stock_id}"

    def gallery():
        body = client.get(path, headers=headers).get_json()
        units = {unit["id"]: unit for unit in body["units"]}
        owner = units[unit_id] if serialized else body["item"]
        if serialized:
            assert not units[sibling_id].get("displayPhotos")
            assert not body["item"]["photos"]
        return owner

    def parcel_line():
        body = client.get("/api/it/parcels/exports", headers=headers).get_json()
        shipment = next(row for row in body["exports"] if row["exportCode"] == "EXP-photos")
        assert shipment["assets"][1]["individualPhoto"] is None
        return shipment["assets"][0]

    assert not gallery()["photos"]
    assert client.get(gallery()["displayPhotos"][0]).data == base64.b64decode(PNG.split(",")[1])
    assert parcel_line()["assetPhoto"] is None
    def chunk(kind, content):
        return struct.pack(">I", len(content)) + kind + content + struct.pack(">I", zlib.crc32(kind + content))

    image = (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\0\0\xff\0")) + chunk(b"IEND", b"")
    )
    new_image = "data:image/png;base64," + base64.b64encode(image).decode()
    owner_url = f"/api/it/units/{unit_id}" if serialized else path
    result = client.patch(owner_url, headers=headers, json={"photos": [new_image]})
    assert result.status_code == 200, result.get_json()

    photo_url = gallery()["photos"][0]
    assert client.get(photo_url).data == image
    parcel = parcel_line()
    assert parcel["individualPhoto"].split("?")[0] == photo_url.split("?")[0]
    assert parcel["shipmentPhoto"].split("?")[0].endswith(shipment_key)
    assert client.get(parcel["shipmentPhoto"]).status_code == 200
    assert parcel["assetPhoto"].split("?")[0] != parcel["shipmentPhoto"].split("?")[0]

    with app.app_context():
        expired = build_signed_file_url(shipment_key, ttl=-1)
        db.session.get(Admin, 1).emp_type = "Inventory"
        db.session.commit()
        inventory_token = create_access_token(
            identity="1", additional_claims={"emp_type": "Inventory", "tenant_id": 1},
        )
    assert client.get(expired).status_code == 401
    renewed = client.get("/api/files/resolve", query_string={"path": shipment_key}, headers={
        "Authorization": f"Bearer {inventory_token}",
    })
    assert renewed.status_code == 200
    assert client.get(renewed.get_json()["url"]).status_code == 200
    other_company = it_headers(app, admin_id=OTHER_TENANT_ADMIN_ID, tenant_id=2)
    assert client.get(path, headers=other_company).status_code == 404
    assert client.get("/api/files/resolve", query_string={"path": shipment_key}, headers=other_company).status_code == 403
