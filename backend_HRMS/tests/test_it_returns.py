"""Return, exchange, custody and notification integration tests using an isolated tenant."""
from datetime import timedelta

import pytest
from flask_jwt_extended import create_access_token
from sqlalchemy import create_engine, text

from test_shared_db_multitenancy_it_module import app, _it, _seed_stock
from website import db
from website.datetime_utils import utc_now
from website.itam import return_mail
from website.models.daily_checkout import DailyUnitHold
from website.models.it_models import (
    ITAssetAssignment, ITAssetReturnRequest, ITAssetTransition, ITAssetUnit,
    ITInventoryItem, ITReturnMail, ITSoftwareLicense, ITAssetCustody,
)
from website.models.tenant import Tenant
from website.tenant_migrations import ensure_return_workflow

PATH = "/api/it/return-requests"
HANDOVER = dict(return_destination="repair", condition_grade="C", replacement_unit_id=21,
                receipt_confirmed=True, handover_confirmed=True)


@pytest.fixture()
def flow(app, monkeypatch):
    app.config.update(itam_transitions_v1=True, itam_lifecycle_v1=True, BASE_URL="https://example.test")
    with app.app_context():
        company = db.session.get(Tenant, 1)
        company.mailbox_it, company.mailbox_hr = "it@x.com", "hr@x.com"
        db.session.get(Tenant, 2).mailbox_hr = "foreign@x.com"
        old = db.session.get(ITAssetUnit, 20)
        old.assigned_to_admin_id, old.status = 2, "assigned"
        old.is_daily_pool = False
        db.session.add(ITInventoryItem(id=21, tenant_id=1, category="Hardware", name="Dell", inventory_code="INV-NEW"))
        db.session.flush()
        for uid, kind, status in [(21, "Laptop", "available"), (22, "Mobile", "available"), (23, "Laptop", "repair")]:
            db.session.add(ITAssetUnit(id=uid, inventory_item_id=21, hw_type=kind, unit_code=f"UNIT-{uid}",
                                       asset_name="Dell", model="Latitude", status=status))
        db.session.commit()
        token = create_access_token(identity="2", additional_claims={
            "email": "dup@x.com", "emp_type": "Engineering", "tenant_id": 1})
    monkeypatch.setattr(return_mail, "get_manager_emails", lambda *a, **kw: ["boss@x.com", "HR@x.com"])
    return app.test_client(), {"Authorization": f"Bearer {token}"}, _it(app, 1)


def submit(flow, kind="replacement", **fields):
    client, employee, _ = flow
    payload = {"request_type": kind, "asset_unit_id": 20, "reason": "<flicker>", **fields}
    response = client.post(PATH, json=payload, headers=employee)
    assert response.status_code == 201, response.json
    return PATH + "/" + str(response.json["request"]["id"])


def test_exchange_with_delay_and_mail(flow, app, monkeypatch):
    client, employee, it = flow
    url = submit(flow, return_destination="removed_from_it")
    assert client.patch(url + "/approve", headers=employee).status_code == 403
    assert client.patch(url + "/approve", headers=_it(app, 2)).status_code == 404
    assert client.patch(url + "/approve", headers=it).status_code == 200
    assert client.patch(url + "/approve", headers=it).status_code != 200
    assert client.patch(url + "/awaiting-stock", headers=it).status_code == 200
    assert client.post(PATH, headers=employee, json={"asset_unit_id": 20, "reason": "Return"}).status_code == 409
    assert client.get(url + "/candidates", headers=employee).status_code == 403
    choices = client.get(url + "/candidates?q=Latitude", headers=it).json["units"]
    assert [u["id"] for u in choices] == [21]
    with app.app_context():
        assert db.session.get(ITAssetUnit, 20).assigned_to_admin_id == 2
    result = client.patch(url + "/complete", headers=it, json=HANDOVER)
    assert result.status_code == 200, result.json
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    assets = client.get("/api/it/employees/E1/assets", headers=employee)
    assert [u["assetId"] for u in assets.json["employee"]["assignedAssets"]] == ["UNIT-21"]
    history = client.get("/api/it/employees/E1/return-requests", headers=employee).json["requests"]
    assert history[0]["status"] == "completed" and "UNIT-21" in history[0]["replacementLabel"]
    with app.app_context():
        assert db.session.get(ITAssetUnit, 20).status == "repair"
        assert db.session.get(ITInventoryItem, 20).repair_quantity == 1
        assert db.session.get(ITInventoryItem, 21).assigned_quantity == 1
        assert ITAssetAssignment.query.count() == 2
        assert ITAssetCustody.query.filter_by(asset_unit_id=21, holder_admin_id=2).count() == 1
        for event in ("pending", "approved", "awaiting_stock", "completed"):
            mails = ITReturnMail.query.filter_by(event=event).all()
            assert len(mails) == 4
            assert {m.recipient for m in mails} == {"it@x.com", "hr@x.com", "boss@x.com", "dup@x.com"}
            assert all("LAP-1" in m.body and "<flicker>" not in m.body for m in mails)
            if event == "completed":
                assert all("UNIT-21" in m.body for m in mails)
        assert "&lt;flicker&gt;" in ITReturnMail.query.filter_by(event="pending", recipient="it@x.com").one().body
        sent = []
        monkeypatch.setattr(return_mail.email, "send_email_via_zeptomail",
                            lambda **kw: (sent.append(kw) is None and len(sent) > 1, "mock"))
        return_mail.deliver_due()
        return_mail.deliver_due()
        assert len(sent) == 16
        failed = ITReturnMail.query.filter_by(sent_at=None).one()
        failed.next_attempt = utc_now() - timedelta(minutes=1)
        db.session.commit()
        return_mail.deliver_due()
        assert len(sent) == 17 and ITReturnMail.query.filter_by(sent_at=None).count() == 0


@pytest.mark.parametrize("dest", ["available", "repair", "not-working", "removed_from_it"])
def test_return_destinations(flow, app, dest):
    client, _, it = flow
    url = submit(flow, "return")
    assert client.patch(url + "/approve", headers=it).status_code == 200
    assert client.patch(url + "/complete", headers=it, json={}).status_code == 400
    response = client.patch(url + "/complete", headers=it, json={
        "return_destination": dest, "receipt_confirmed": True, "condition_grade": "B"})
    assert response.status_code == 200, response.json
    with app.app_context():
        unit = db.session.get(ITAssetUnit, 20)
        assert unit.assigned_to_admin_id is None
        assert unit.status == ("not-working" if dest == "removed_from_it" else dest)
        assert ITAssetAssignment.query.count() == 1
        assert ITReturnMail.query.filter_by(event="completed").count() == 4


def test_invalid_requests_and_rejection(flow, app):
    client, employee, it = flow
    for invalid in ({"reason": " "}, {"asset_unit_id": 40}, {"quantity": 2}, {"software_license_id": 4},
                    {"request_type": "unknown"}, {"asset_unit_id": 21}):
        assert client.post(PATH, headers=employee, json={"asset_unit_id": 20, "reason": "x", **invalid}).status_code >= 400
    url = submit(flow, reason="X")
    assert client.patch(url + "/reject", headers=it, json={}).status_code == 400
    assert client.patch(url + "/reject", headers=it, json={"rejection_reason": "Repair first"}).status_code == 200
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    with app.app_context():
        assert ITReturnMail.query.filter_by(event="rejected").count() == 4
    submit(flow, "return")


def test_exchange_failure_is_atomic(flow, app, monkeypatch):
    from website import it as routes
    client, _, it = flow
    url = submit(flow)
    assert client.patch(url + "/approve", headers=it).status_code == 200
    for invalid in ({"replacement_unit_id": n} for n in (20, 22, 23, 40, 0, None)):
        assert client.patch(url + "/complete", headers=it, json={**HANDOVER, **invalid}).status_code in (400, 409)
    monkeypatch.setattr(routes, "_assign_locked_unit", lambda *a, **kw: (None, routes._err("Conflict", 409)))
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    with app.app_context():
        assert db.session.get(ITAssetUnit, 20).assigned_to_admin_id == 2
        assert db.session.get(ITAssetUnit, 21).status == "available"
        assert ITAssetAssignment.query.count() == ITAssetTransition.query.filter_by(action_code="CHECKIN").count() == 0
        assert ITAssetReturnRequest.query.one().status == "approved"
        assert ITReturnMail.query.filter_by(event="completed").count() == 0


def test_upgrade_existing_return_twice():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE it_asset_return_requests (id INTEGER PRIMARY KEY, status VARCHAR(20))"))
        conn.execute(text("INSERT INTO it_asset_return_requests VALUES (1, 'approved')"))
    for _ in range(2):
        ensure_return_workflow(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT request_type, status FROM it_asset_return_requests")).one() == (None, "approved")


def test_held_and_changed_assignments_cannot_be_exchanged(flow, app):
    client, _, it = flow
    url = submit(flow)
    assert client.patch(url + "/approve", headers=it).status_code == 200
    with app.app_context():
        db.session.add(DailyUnitHold(asset_unit_id=21, request_id=20))
        db.session.commit()
    assert client.get(url + "/candidates", headers=it).json["units"] == []
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    with app.app_context():
        db.session.delete(db.session.get(DailyUnitHold, 21))
        db.session.get(ITAssetUnit, 21).assigned_to_admin_id = 1
        db.session.commit()
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    with app.app_context():
        db.session.get(ITAssetUnit, 21).assigned_to_admin_id = None
        db.session.get(ITAssetUnit, 20).assigned_to_admin_id = 1
        db.session.commit()
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 409
    with app.app_context():
        assert ITAssetReturnRequest.query.one().status == "approved"
        assert ITAssetAssignment.query.count() == 0


def test_same_item_and_existing_exchange_after_feature_disabled(flow, app):
    client, employee, it = flow
    with app.app_context():
        db.session.get(ITAssetUnit, 21).inventory_item_id = 20
        db.session.commit()
    url = submit(flow)
    app.config["IT_REPLACEMENTS_ENABLED"] = False
    assert client.patch(url + "/approve", headers=it).status_code == 200
    assert client.patch(url + "/complete", headers=it, json={**HANDOVER, "handover_confirmed": False}).status_code == 400
    assert client.patch(url + "/complete", headers=it, json={**HANDOVER, "return_destination": "available"}).status_code == 200
    with app.app_context():
        item = db.session.get(ITInventoryItem, 20)
        assert (item.available_quantity, item.assigned_quantity, item.total_quantity) == (1, 1, 2)
    assert client.post(PATH, headers=employee, json={
        "request_type": "replacement", "asset_unit_id": 21, "reason": "Broken"}).status_code == 409


def test_partial_stock_and_software_return_only(flow, app):
    client, employee, it = flow
    _seed_stock(app, available=0, assigned=3, employee_quantity=3)
    with app.app_context():
        db.session.add(ITInventoryItem(id=51, tenant_id=1, category="Software", name="CAD", inventory_code="CAD"))
        db.session.flush()
        db.session.add(ITSoftwareLicense(id=50, inventory_item_id=51, license_code="CAD-01",
                                         name="CAD", assigned_to_admin_id=2, status="assigned"))
        db.session.commit()
    for fields in ({"inventory_item_id": 50, "quantity": 2}, {"software_license_id": 50}):
        assert client.post(PATH, headers=employee, json={
            "request_type": "replacement", "reason": "Broken", **fields}).status_code == 400
        url = submit(flow, "return", asset_unit_id=None, **fields)
        assert client.patch(url + "/approve", headers=it).status_code == 200
        assert client.patch(url + "/complete", headers=it, json={
            "receipt_confirmed": True, "condition_grade": "A", "return_destination": "available"}).status_code == 200
    with app.app_context():
        item = db.session.get(ITInventoryItem, 50)
        assert (item.available_quantity, item.assigned_quantity) == (2, 1)
        assert db.session.get(ITSoftwareLicense, 50).assigned_to_admin_id is None


def test_missing_manager_retry_exhaustion_and_files(flow, app, monkeypatch, tmp_path):
    client, employee, it = flow
    app.static_folder = str(tmp_path / "static")
    monkeypatch.setattr(return_mail, "get_manager_emails", lambda *a, **kw: [])
    assert client.post(PATH, headers=employee, json={
        "asset_unit_id": 20, "reason": "x", "photos": ["data:text/plain;base64,bm8="]}).status_code == 400
    submit(flow, photos=["data:application/pdf;base64,JVBERi0xLjQK"])
    row = client.get(PATH, headers=it).json["requests"][0]
    assert "manager" in row["mailWarning"] and len(row["photos"]) == 1
    assert "mailWarning" not in client.get("/api/it/employees/E1/return-requests", headers=employee).json["requests"][0]
    with app.app_context():
        monkeypatch.setattr(return_mail, "MAX_ATTEMPTS", 1)
        monkeypatch.setattr(return_mail.email, "send_email_via_zeptomail", lambda **kw: (False, "offline"))
        return_mail.deliver_due()
        assert ITReturnMail.query.filter_by(next_attempt=None).count() == 3
        assert "failed" in ITAssetReturnRequest.query.one().mail_warning


def test_queue_failure_rolls_back_handover(flow, app, monkeypatch):
    from website import it as routes
    client, _, it = flow
    url = submit(flow)
    assert client.patch(url + "/approve", headers=it).status_code == 200

    def fail_enqueue(*args):
        db.session.flush()
        raise RuntimeError("Queue unavailable")

    monkeypatch.setattr(routes, "queue_return_mail", fail_enqueue)
    assert client.patch(url + "/complete", headers=it, json=HANDOVER).status_code == 503
    with app.app_context():
        assert db.session.get(ITAssetUnit, 20).assigned_to_admin_id == 2
        assert db.session.get(ITAssetUnit, 21).assigned_to_admin_id is None
        assert ITAssetAssignment.query.count() == 0


def test_concurrent_requests_and_competing_exchanges(flow, app, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import sqlite3
    from it_perf_support import make_app

    # Separate connections are required to exercise the actual database lock.
    path = tmp_path / "returns.db"
    _, employee, it = flow
    with app.app_context():
        db.session.add(ITAssetUnit(id=24, inventory_item_id=20, unit_code="OLD-2", asset_name="Laptop",
                                   hw_type="Laptop", status="assigned", assigned_to_admin_id=2))
        db.session.commit()
        with sqlite3.connect(path) as target:
            db.session.connection().connection.driver_connection.backup(target)
        target.close()
    test_app = make_app(extra_config={
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + path.as_posix(),
        "JWT_SECRET_KEY": app.config["JWT_SECRET_KEY"],
    })

    def race(method, paths, headers, data):
        start = Barrier(2)

        def run(url):
            client = test_app.test_client()
            start.wait(timeout=10)
            return client.open(url, method=method, headers=headers, json=data).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            return sorted(pool.map(run, paths))

    request = dict(asset_unit_id=20, request_type="replacement", reason="Screen")
    assert race("POST", [PATH, PATH], employee, request) == [201, 409]
    client = test_app.test_client()
    assert client.post(PATH, headers=employee, json={**request, "asset_unit_id": 24}).status_code == 201
    requests = client.get(PATH, headers=it).json["requests"]
    urls = [PATH + "/" + str(row["id"]) for row in requests]
    for url in urls:
        assert client.patch(url + "/approve", headers=it).status_code == 200
    assert race("PATCH", [url + "/complete" for url in urls], it, HANDOVER) == [200, 409]
    with test_app.app_context():
        assert ITAssetAssignment.query.filter_by(asset_unit_id=21).count() == 1
        assert ITAssetReturnRequest.query.filter_by(status="approved").count() == 1
        assert ITReturnMail.query.filter_by(event="completed").count() == 4
        db.session.remove()
        db.engine.dispose()


def test_candidate_search_uses_inventory_fields_without_photos(flow, app):
    from sqlalchemy import event
    client, _, it = flow
    with app.app_context():
        unit = db.session.get(ITAssetUnit, 21)
        unit.brand, unit.project_code, unit.project_ref_code = "Acme", "Falcon", "PRJ-77"
        unit.imei1, unit.imei2, unit.device_location = "356789012345678", "990011223344", "Pune"
        unit.photos_json = ["photo"]
        db.session.get(ITInventoryItem, 21).vendor = "Northwind"
        db.session.commit()
        engine = db.engine
    url = submit(flow)
    assert client.get(url + "/candidates", headers=it).json["pagination"]["total"] == 1
    assert client.patch(url + "/approve", headers=it).status_code == 200
    statements = []
    record = lambda conn, cur, stmt, *a: statements.append(stmt)
    event.listen(engine, "before_cursor_execute", record)
    try:
        for needle in ("acme", "falc", "prj-77", "5678", "3344", "pune", "northw"):
            units = client.get(url + "/candidates?q=" + needle, headers=it).json["units"]
            assert [u["id"] for u in units] == [21], needle
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert units[0]["projectCode"] == "Falcon" and units[0]["imei2"] == "990011223344"
    assert units[0]["location"] == "Pune" and units[0]["hwType"] == "Laptop"
    assert not any("photos_json" in stmt for stmt in statements)


def test_candidate_paging_pool_and_legacy_units(flow, app):
    client, _, it = flow
    with app.app_context():
        db.session.get(ITInventoryItem, 21).hw_type = "Laptops"
        for uid in range(30, 35):
            db.session.add(ITAssetUnit(id=uid, inventory_item_id=21, unit_code=f"ZZ-{uid}",
                                       asset_name="Dell", category="", status="available"))
        db.session.add(ITAssetUnit(id=35, inventory_item_id=21, unit_code="POOL-1", asset_name="Dell",
                                   hw_type="Laptop", status="available", is_daily_pool=True))
        db.session.commit()
    url = submit(flow)
    assert client.patch(url + "/approve", headers=it).status_code == 200
    first = client.get(url + "/candidates?per_page=4", headers=it).json
    second = client.get(url + "/candidates?per_page=4&page=2", headers=it).json
    assert first["pagination"]["total"] == 6 and first["more"] and not second["more"]
    assert [u["id"] for u in first["units"] + second["units"]] == [21, 30, 31, 32, 33, 34]
    assert client.patch(url + "/complete", headers=it, json={**HANDOVER, "replacement_unit_id": 35}).status_code == 409
    assert client.patch(url + "/complete", headers=it, json={**HANDOVER, "replacement_unit_id": 30}).status_code == 200


def test_open_request_blocks_direct_changes_and_reports_stale(flow, app):
    client, _, it = flow
    url = submit(flow)
    for method, path, body in (
        ("POST", "/api/it/assignments/units/20/return", {"remark": "Returned at desk"}),
        ("PATCH", "/api/it/units/20/status", {"status": "repair", "remark": "Repair"}),
        ("POST", "/api/it/units/20/transitions", {"action_code": "SEND_REPAIR", "remark": "Repair"}),
    ):
        response = client.open(path, method=method, headers=it, json=body)
        assert response.status_code == 409 and "open return request" in response.json["message"], response.json
    assert client.patch(url + "/approve", headers=it).status_code == 200
    assert client.get("/api/it/summary", headers=it).json["summary"]["pending_returns"] == 1
    with app.app_context():
        unit = db.session.get(ITAssetUnit, 20)
        unit.assigned_to_admin_id, unit.status = None, "available"
        db.session.commit()
    for response in (client.get(url + "/candidates", headers=it),
                     client.patch(url + "/awaiting-stock", headers=it),
                     client.patch(url + "/complete", headers=it, json=HANDOVER)):
        assert response.status_code == 409 and response.json["code"] == "stale_assignment"
    assert client.delete("/api/it/units/20", headers=it, json={"remark": "Scrap"}).status_code == 409
    assert client.patch(url + "/reject", headers=it, json={"rejection_reason": "Closed"}).status_code == 200


def test_return_list_search_matches_employee(flow, app):
    client, _, it = flow
    app.config["API_PAGINATION_V1"] = True
    submit(flow, "return")
    for needle, expected in (("alpha", 1), ("dup@x", 1), ("flicker", 1), ("nobody", 0)):
        rows = client.get(f"{PATH}?page=1&q={needle}", headers=it).json["requests"]
        assert len(rows) == expected, needle
