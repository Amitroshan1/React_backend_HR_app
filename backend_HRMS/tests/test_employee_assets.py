from io import BytesIO
from datetime import timedelta

import pytest
from flask_jwt_extended import create_access_token
from openpyxl import load_workbook

from test_shared_db_multitenancy_hr_module import app, employee360, BASE, _hr
from website import db
from website.datetime_utils import utc_now
from website.models.daily_checkout import (DailyCheckoutRequest, DailyCheckoutAssignment,
    DailyCheckoutEvent, DailyCheckoutDocument, DailyCheckoutReturn)
from website.models.emp_detail_models import Asset
from website.models.it_models import (ITAssetUnit, ITSoftwareLicense, ITInventoryItem,
    ITInventoryQuantityAssignment, ITAssetReturnRequest)
from website.models.loan_case import LoanCase

URL = BASE + "/employee/2/assets/"


@pytest.fixture
def ledger(employee360):
    now = utc_now()
    db.session.add(ITInventoryItem(id=1, tenant_id=1, inventory_code="I1", name="Cable", category="Accessories"))
    db.session.add(ITAssetUnit(id=1, tenant_id=1, unit_code="L1", asset_tag="TAG1", serial_number="xyz",
                              inventory_item_id=1, assigned_to_admin_id=2, asset_name="Laptop", assigned_at=now))
    db.session.add(ITSoftwareLicense(id=1, tenant_id=1, inventory_item_id=1, license_code="secret",
                                    assigned_to_admin_id=2, name="Office", assigned_at=now))
    db.session.add(ITInventoryQuantityAssignment(inventory_item_id=1, assigned_to_admin_id=2, quantity=3))
    for n, status in enumerate(("approved", "completed")):
        db.session.add(ITAssetReturnRequest(tenant_id=1, requester_admin_id=2, asset_unit_id=1,
            request_code=f"R{n}", asset_name="Laptop", reason="Return", status=status,
            receipt_confirmed_at=now if n else None))
    for i in range(9):
        db.session.add(Asset(admin_id=2, name=f"=device{i}", return_date=now.date() if i == 0 else None))
    db.session.add(Asset(admin_id=1, name="Private"))
    for i in range(9):
        status = "return_requested" if i == 1 else "assigned" if i == 6 else "returned"
        r = DailyCheckoutRequest(id=i+1, requester_admin_id=2 if i < 7 else 4, request_code=f"L{i}",
            requested_hw_type="Laptop", expected_return_at=now + timedelta(days=1 if i == 6 else -1),
            status=status)
        r.assignment = DailyCheckoutAssignment(asset_unit_id=1, asset_name_snapshot=f"Device {i}",
            assigned_at=now-timedelta(days=8-i), fulfillment_json={"devices":[{"asset_name":"Device","serial":"123"},
            {"asset_name":"Tablet"}]})
        if status == "returned":
            r.return_row = DailyCheckoutReturn(received_at=now, condition_in="Good")
        db.session.add(r)
    db.session.add(DailyCheckoutRequest(requester_admin_id=2, request_code="No issue", status="approved",
        requested_hw_type="Camera", expected_return_at=now))
    db.session.add(DailyCheckoutEvent(request_id=7, event_code="ASSIGNED"))
    db.session.add(LoanCase(tenant_id=1, request_id=6, kind="damage", status="investigating", opened_by=1, reason="Test"))
    db.session.add(DailyCheckoutDocument(request_id=7, doc_type="acceptance", file_path="hidden", sha256="abc"))
    db.session.commit()
    return employee360


def test_asset_assignments(ledger):
    data = ledger.get(URL+"assignments").json
    assert data["counts"] == {"total":13, "active":11, "returned":2}
    assert len(data["items"]) == 10
    rows = data["items"] + ledger.get(URL+"assignments?page=2").json["items"]
    assert len({r["id"] for r in rows}) == 13
    assert next(r for r in rows if r["name"] == "Cable")["quantity"] == 3
    assert ledger.get(URL+"assignments?status=returned").json["total"] == 2
    assert ledger.get(URL+"assignments?search=XYZ").json["items"][0]["status"] == "Awaiting verification"
    assert ledger.get(URL+"assignments?search=tag1").json["total"] == 1


def test_loan_pages(ledger):
    data = ledger.get(URL+"loans?per_page=999").json
    assert data["counts"] == dict(total=7, active=2, overdue=1, returned=5, clearance=3)
    assert [r["id"] for r in data["items"]] == [7,6,5,4,3]
    first, second = data["items"][:2]
    assert first["documents"] == ["acceptance"] and not first["can_download"]
    assert len(first["devices"]) == 2 and first["events"][0]["label"] == "ASSIGNED"
    assert second["cases"][0]["kind"] == "damage" and second["condition"] == "Good"
    assert [r["id"] for r in ledger.get(URL+"loans?page=2").json["items"]] == [2,1]
    assert ledger.get(URL+"loans?status=overdue").json["items"][0]["status"] == "Return requested"
    for status in ("active","returned","clearance"):
        assert ledger.get(URL+"loans?status="+status).json["total"] == data["counts"][status]
    for params in ("page=0", "page=invalid", "status=bad"):
        assert ledger.get(URL+"loans?"+params).status_code == 400


def test_asset_export(ledger):
    response = ledger.get(URL+"export")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.data))
    assert book["Assignments"].max_row == 14
    assert book["Loans"].max_row == 8
    assert book["Loans"]["B8"].value == "L0"
    assert all(row[1].data_type != "f" for row in book["Assignments"].rows)


@pytest.mark.parametrize("path", ["assignments","loans","export"])
def test_asset_access(app, path):
    client = app.test_client()
    assert client.get(URL+path).status_code == 401
    assert client.get(URL+path, headers=_hr(app, 2)).status_code == 404
    token = create_access_token(identity="2", additional_claims={"tenant_id":1,"emp_type":"Engineering"})
    assert client.get(URL+path, headers={"Authorization":"Bearer "+token}).status_code == 403
    if path != "export":
        assert client.get(URL+path, headers=_hr(app, 1)).json["items"] == []


def test_employee_loan_documents(app, ledger, tmp_path, monkeypatch):
    from website.daily_checkout.views import daily_checkout_bp
    from website.daily_checkout import pdf_service

    app.register_blueprint(daily_checkout_bp, url_prefix="/api/it/daily-checkout")
    monkeypatch.setattr(pdf_service, "_uploads_root", lambda: str(tmp_path))
    (tmp_path / "hidden").write_bytes(b"test acknowledgement")
    db.session.add(DailyCheckoutDocument(request_id=7, doc_type="return_ack", file_path="hidden", sha256="abc"))
    db.session.commit()
    token = create_access_token(identity="2", additional_claims={"tenant_id":1,"emp_type":"Engineering"})
    for kind in ("acceptance","return_ack"):
        path = "/api/it/daily-checkout/requests/7/documents/" + kind
        assert ledger.get(path).status_code == 403
        assert ledger.get(path, headers=_hr(app, 2)).status_code == 404
        response = ledger.get(path, headers={"Authorization":"Bearer "+token})
        assert response.status_code == 200 and response.data == b"test acknowledgement"
        response.close()
