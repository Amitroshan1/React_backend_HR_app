"""Export View Details must include stored unit identity, not blank brand/serial."""
from datetime import date

PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

from it_perf_support import it_headers, make_app, seed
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


def test_export_list_shows_unit_photo_as_file_url(tmp_path):
    """A unit photo stored inline must sync as a file URL, not fail the export list."""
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
    assert asset["individualPhoto"].startswith("/api/files/signed/")
    assert "data:" not in asset["individualPhoto"]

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
        assert asset["individualPhoto"]
        assert asset["individualPhoto"].startswith("/api/files/signed/")
        assert "data:" not in asset["individualPhoto"]
