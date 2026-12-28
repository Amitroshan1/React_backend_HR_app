import csv
import io

import pytest
from flask_jwt_extended import create_access_token

from test_shared_db_multitenancy_it_module import _it, app  # noqa: F401
from website import db
from website.models.Admin_models import Admin
from website.models.company_setting import EmployeeModuleAccess
from website.models.it_models import ITAssetTransition, ITAssetUnit, ITInventoryItem

URL = "/api/it/inventory/items/bulk-import"


@pytest.fixture
def inventory_headers(app):
    headers = {}
    for tenant_id, admin_id in ((1, 5), (2, 6)):
        db.session.add(Admin(id=admin_id, tenant_id=tenant_id, email="inventory@example.test",
                             emp_id="INV-01", first_name="Inventory", emp_type="Inventory", is_active=True))
        token = create_access_token(identity=str(admin_id), additional_claims={
            "tenant_id": tenant_id, "emp_type": "Inventory",
        })
        headers[tenant_id] = {"Authorization": f"Bearer {token}"}
    db.session.commit()
    return headers


def selection(inventory, category, asset_type=""):
    return {"inventory_category": inventory, "category": category, "hw_type": asset_type}


def template(client, headers, selected):
    response = client.get(URL, headers=headers, query_string=selected)
    assert response.status_code == 200, response.json
    assert response.json["max_bytes"] == 1024 * 1024
    return response.json["columns"]


def csv_bytes(columns, *rows):
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, columns)
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue().encode("utf-8-sig")


def upload(client, headers, selected, contents, token=None):
    data = {**selected, "file": (io.BytesIO(contents), "assets.csv")}
    if token is not None:
        data["review_token"] = token
    return client.post(URL, headers=headers, data=data)


@pytest.mark.parametrize(("selected", "row", "quantity", "unit_code"), [
    (selection("IT Assets", "Hardware", "Laptop"),
     dict(brand="Lenovo", make="ThinkPad", asset_code="LAP-NEW", serial_number="000009",
          device_type="Custom test type", remarks="Purchased, new in box"), 1, "LAP-NEW"),
    (selection("IT Assets", "Hardware", "Desktop"),
     dict(brand="Dell", make="OptiPlex", asset_code="DESK-NEW", serial_number="D001"), 1, "DESK-NEW"),
    (selection("IT Assets", "Hardware", "Mobile"),
     dict(brand="Samsung", project_name="ALPHA", serial_number="000010", imei1="012345678901234",
          imei2="123456789012345", device_location="Room 5"), 1, None),
    (selection("IT Assets", "Hardware", "Tablet"),
     dict(brand="Apple", project_name="BETA", serial_number="000011", imei1="012345678901234"), 1, None),
    (selection("IT Assets", "Hardware", "Custom hardware"),
     dict(brand="Example", make="Router", asset_code="NET-NEW", serial_number="N001"), 1, "NET-NEW"),
    (selection("IT Assets", "Accessories", "Mouse"), dict(name="Mouse stock", quantity="12"), 12, None),
    (selection("IT Assets", "Consumables", "Toner"), dict(name="Black toner", quantity="9"), 9, None),
    (selection("Fixed Assets", "Stock"),
     dict(name="Office chairs", quantity="10", vendor="Supplier", purchase_date="2026-11-30"), 10, None),
    (selection("Infrastructure Assets", "Stock"),
     dict(name="Network cable", quantity="5", vendor="Supplier", purchase_date="2026-11-30"), 5, None),
    (selection("Infrastructure Assets", "Equipment", "Networking"),
     dict(name="Core switch", location="Room A", asset_tag="INF-001", purchase_date="2026-11-30"), 1, "INF-001"),
    (selection("Transport Assets", "Vehicle", "Car"),
     dict(fleet="Fleet A", make="Tata", model="Nexon", registration="MH12A1234",
          purchase_date="2026-11-30"), 1, "MH12A1234"),
])
def test_import_formats_preview_and_commit(app, inventory_headers, selected, row, quantity, unit_code):
    client, headers = app.test_client(), inventory_headers[1]
    app.config["ITAM_TRANSITIONS_V1"] = True
    contents = csv_bytes(template(client, headers, selected), row)
    preview = upload(client, headers, selected, contents)
    assert preview.status_code == 200, preview.json
    assert preview.json["rows"][0]["row"] == 2
    assert preview.json["rows"][0]["values"] == {**dict.fromkeys(template(client, headers, selected), ""), **row}
    assert ITInventoryItem.query.count() == 2
    token = preview.json["review_token"]
    committed = upload(client, {**headers, "X-IT-Laptops": "1"}, selected, contents, token)
    assert committed.status_code == 201, committed.json
    item = ITInventoryItem.query.filter(ITInventoryItem.id > 40).one()
    assert (item.tenant_id, item.category, item.inventory_category) == (
        1, selected["category"], selected["inventory_category"],
    )
    assert (item.total_quantity, item.available_quantity, item.created_by_admin_id) == (quantity, quantity, 5)
    if selected["category"] in ("Hardware", "Equipment", "Vehicle"):
        unit = ITAssetUnit.query.filter_by(inventory_item_id=item.id).one()
        assert unit.status == "available"
        if unit_code:
            assert unit.unit_code == unit_code
        if selected["hw_type"] == "Laptop":
            assert (unit.make, unit.model, unit.project_code) == ("ThinkPad", "LAP-NEW", None)
        if "imei1" in row:
            assert unit.imei1 == row["imei1"]
        if "serial_number" in row:
            assert unit.serial_number == row["serial_number"]
        if "asset_tag" in row:
            assert unit.asset_tag == row["asset_tag"]
    transition = ITAssetTransition.query.filter_by(inventory_item_id=item.id, action_code="RECEIVE").one()
    assert transition.actor_admin_id == 5
    assert transition.tenant_id == 1
    repeated = upload(client, headers, selected, contents, token)
    assert repeated.status_code == 200, repeated.json
    assert repeated.json["already_imported"] is True
    if selected["category"] in ("Stock", "Accessories", "Consumables"):
        restarted = upload(client, headers, selected, contents).json["review_token"]
        assert upload(client, headers, selected, contents, restarted).json["already_imported"] is True
    assert ITInventoryItem.query.count() == 3


def test_import_reports_rows_and_rechecks_identifiers_on_commit(app, inventory_headers):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Hardware", "Laptop")
    columns = template(client, headers, selected)
    first = dict(brand="Example", make="Laptop", asset_code="LAP-NEW1", serial_number="S1")
    second = dict(brand="Example", make="Laptop", asset_code="LAP-NEW2", serial_number="S2")
    bad = upload(client, headers, selected, csv_bytes(columns, first, {**second, "make": ""}))
    assert bad.status_code == 422
    assert bad.json["errors"] == [{"row": 3, "messages": ["make is required."]}]
    dup = upload(client, headers, selected, csv_bytes(columns, first, {**second, "asset_code": "lap-new1"}))
    assert dup.status_code == 422
    assert dup.json["errors"][0]["row"] == 3
    contents = csv_bytes(columns, first, second)
    review = upload(client, headers, selected, contents).json["review_token"]
    db.session.add(ITAssetUnit(tenant_id=1, inventory_item_id=20, unit_code="LAP-NEW2", asset_name="Existing"))
    db.session.commit()
    conflict = upload(client, headers, selected, contents, review)
    assert conflict.status_code == 422
    assert conflict.json["errors"][0]["row"] == 3
    assert ITInventoryItem.query.count() == 2
    assert ITAssetUnit.query.filter_by(unit_code="LAP-NEW1").first() is None


def test_import_accepts_short_remarks(app, inventory_headers):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Hardware", "Mobile")
    columns = template(client, headers, selected)
    contents = csv_bytes(columns, dict(
        brand="Oppo", project_name="OPPO Series", serial_number="SN-SHORT-REMARK",
        remarks="Mars",
    ))
    preview = upload(client, headers, selected, contents)
    assert preview.status_code == 200, preview.json
    assert preview.json["rows"][0]["values"]["remarks"] == "Mars"
    too_long = upload(client, headers, selected, csv_bytes(columns, dict(
        brand="Oppo", project_name="OPPO Series", serial_number="SN-LONG-REMARK",
        remarks="x" * 501,
    )))
    assert too_long.status_code == 422
    assert too_long.json["errors"][0]["messages"] == [
        "remarks must contain valid text of at most 500 characters.",
    ]


def test_import_review_binds_file_selection_and_tenant(app, inventory_headers):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Accessories", "Mouse")
    contents = csv_bytes(template(client, headers, selected), dict(name="Mice", quantity="8"))
    review = upload(client, headers, selected, contents).json["review_token"]
    assert upload(client, headers, selected, contents + b"\n", review).status_code == 400
    assert upload(client, headers, {**selected, "hw_type": "Keyboard"}, contents, review).status_code == 400
    assert upload(client, inventory_headers[2], selected, contents, review).status_code == 400
    assert upload(client, headers, selected, contents, "invalid").status_code == 400
    assert ITInventoryItem.query.count() == 2


@pytest.mark.parametrize("device", ["Mobile", "Tablet"])
def test_free_text_imei_import(app, inventory_headers, device):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Hardware", device)
    metadata = client.get(URL, headers=headers, query_string=selected).json
    assert not {"imei1", "imei2"}.intersection(metadata["required"])
    rows = [
        dict(brand="Test", project_name="A", serial_number="SN-A", imei1="00-A/1", imei2="1234567890123456789012345"),
        dict(brand="Test", project_name="B", serial_number="SN-B", imei1="N/A", imei2="N/A"),
        dict(brand="Test", project_name="C", serial_number="SN-C", imei2="N/A"),
        dict(brand="Test", project_name="D", serial_number="SN-D"),
    ]
    contents = csv_bytes(metadata["columns"], *rows)
    preview = upload(client, headers, selected, contents)
    assert preview.status_code == 200, preview.json
    result = upload(client, headers, selected, contents, preview.json["review_token"])
    assert result.status_code == 201, result.json
    db.session.expire_all()
    for row in rows:
        unit = ITAssetUnit.query.filter_by(serial_number=row["serial_number"]).one()
        assert (unit.imei1, unit.imei2) == (row.get("imei1"), row.get("imei2"))


@pytest.mark.parametrize("device", ["Mobile", "Tablet"])
def test_mobile_import_project_name_and_code(app, inventory_headers, device):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Hardware", device)
    metadata = client.get(URL, headers=headers, query_string=selected).json
    columns = metadata["columns"]
    assert "project_name" in metadata["required"] and "project_code" not in metadata["required"]

    def commit(contents):
        preview = upload(client, headers, selected, contents)
        assert preview.status_code == 200, preview.json
        result = upload(client, headers, selected, contents, preview.json["review_token"])
        assert result.status_code == 201, result.json
        db.session.expire_all()
        return preview.json["rows"][0]["values"]

    commit(csv_bytes(columns, dict(brand="Test", project_name="Launch", project_code="LN-01", serial_number="SN-NEW")))
    unit = ITAssetUnit.query.filter_by(serial_number="SN-NEW").one()
    assert (unit.project_code, unit.project_ref_code, unit.model) == ("Launch", "LN-01", "Launch")

    legacy = [c for c in columns if c != "project_name"]
    values = commit(csv_bytes(legacy, dict(brand="Test", project_code="Old launch", serial_number="SN-OLD")))
    assert (values["project_name"], values["project_code"]) == ("Old launch", "")
    unit = ITAssetUnit.query.filter_by(serial_number="SN-OLD").one()
    assert (unit.project_code, unit.project_ref_code) == ("Old launch", None)

    missing = upload(client, headers, selected, csv_bytes(legacy, dict(brand="Test", serial_number="SN-X")))
    assert missing.status_code == 422
    assert missing.json["errors"][0]["messages"] == ["project_name is required."]


def test_mobile_import_accepts_one_mb_and_rejects_larger_files(app, inventory_headers):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Hardware", "Mobile")
    contents = csv_bytes(template(client, headers, selected), dict(
        brand="Samsung", project_name="ALPHA", serial_number="000010", imei1="012345678901234",
    ))
    # Pad with whitespace-only rows without exceeding CSV field or row limits.
    limit = 1024 * 1024
    contents += (b" " * 8191 + b"\n") * ((limit - len(contents)) // 8192)
    contents = contents.ljust(limit)
    preview = upload(client, headers, selected, contents)
    assert preview.status_code == 200, preview.json
    token = preview.json["review_token"]
    for extra in (1, 32 * 1024):
        response = upload(client, headers, selected, contents + b" " * extra)
        assert response.status_code == 413
        assert "1 MB" in response.get_data(as_text=True)
    assert upload(client, headers, selected, contents, token).status_code == 201


def test_import_rejects_oversize_files_malformed_csv_and_unauthorized_writes(app, inventory_headers):
    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("IT Assets", "Accessories", "Mouse")
    columns = template(client, headers, selected)
    contents = csv_bytes(columns, dict(name="Mice", quantity="8"))
    assert upload(client, headers, selected, b"x" * (1024 * 1024 + 1)).status_code == 413
    assert upload(client, headers, selected, contents + b'"unterminated', None).status_code == 400
    assert upload(client, headers, selected, b"name,quantity\r\nMouse,8", None).status_code == 400
    assert upload(client, headers, selected, csv_bytes(columns, *[dict(name="Mouse", quantity="1")] * 201)).status_code == 400
    employee_token = create_access_token(identity="2", additional_claims={"tenant_id": 1, "emp_type": "Engineering"})
    assert upload(client, {"Authorization": f"Bearer {employee_token}"}, selected, contents).status_code == 403
    assert upload(client, _it(app, 2), selected, contents).status_code == 403
    db.session.add(EmployeeModuleAccess(tenant_id=2, admin_id=6, overrides={
        "it": {"mode": "manage", "expires_on": None}, "inventory": {"mode": "view", "expires_on": None},
    }))
    db.session.commit()
    assert upload(client, inventory_headers[2], selected, contents).status_code == 403
    assert ITInventoryItem.query.count() == 2


def test_import_rolls_back_an_existing_staged_row_on_write_failure(app, inventory_headers, monkeypatch):
    from website.itam import inventory_import
    from website.itam.transition_service import TransitionValidationError

    client, headers = app.test_client(), inventory_headers[1]
    selected = selection("Fixed Assets", "Stock")
    row = dict(name="Chairs", quantity="4", vendor="Supplier", purchase_date="2026-11-30")
    contents = csv_bytes(template(client, headers, selected), row, {**row, "name": "Desks"})
    review = upload(client, headers, selected, contents).json["review_token"]
    record = inventory_import.record_transition

    def fail_second(**kwargs):
        if kwargs["related"].get("inventory_import_batch"):
            return record(**kwargs)
        raise TransitionValidationError("Simulated stock-in failure")

    monkeypatch.setattr(inventory_import, "record_transition", fail_second)
    response = upload(client, headers, selected, contents, review)
    assert response.status_code == 400
    assert ITInventoryItem.query.count() == 2
    assert ITAssetTransition.query.filter_by(action_code="RECEIVE").count() == 0
    monkeypatch.setattr(inventory_import, "record_transition", record)
    assert upload(client, headers, selected, contents, review).status_code == 201
    assert ITInventoryItem.query.count() == 4
