"""Loan request through both officer workspaces, with real signatures and PDF files."""
from io import BytesIO
from datetime import timedelta

import pytest
from PIL import Image
from flask_jwt_extended import create_access_token

from it_perf_support import make_app, seed, it_headers
from website import db
from website.datetime_utils import utc_now
from website.daily_checkout import service
from website.models.Admin_models import Admin
from website.models.daily_checkout import DailyCheckoutRequest, DailyUnitHold
from website.models.it_models import ITAssetUnit

BASE = "/api/it/daily-checkout/"


@pytest.fixture(params=[False, True], ids=["legacy", "itam"])
def loans(tmp_path, monkeypatch, request):
    app = make_app(itam_flags_on=request.param, extra_config={"UPLOADS_ROOT": str(tmp_path)})
    monkeypatch.setattr(service, "flush_outbox", lambda **kwargs: None)
    with app.app_context():
        db.create_all()
        seed()
        db.session.get(Admin, 3).emp_type = "Inventory"
        db.session.get(ITAssetUnit, 105).is_daily_pool = False
        db.session.commit()
        def headers(i):
            a = db.session.get(Admin, i)
            token = create_access_token(identity=str(i), additional_claims={
                "email": a.email, "emp_type": a.emp_type, "tenant_id": 1})
            return {"Authorization": "Bearer " + token}
        roles = dict(it=dict(it_headers(app), **{"X-IT-Laptops": "1"}), employee=headers(2),
                     inventory=headers(3), other=headers(4), foreign=it_headers(app, 900, 2))
    client = app.test_client()

    def api(role, path, data=None, status=200, method=None):
        res = client.open(BASE + path, headers=roles[role], json=data,
                          method=method or ("POST" if data is not None else "GET"))
        assert res.status_code == status, (path, res.get_json(silent=True))
        return res.get_json() if res.is_json else res.data

    def sign(role):
        buf = BytesIO()
        Image.new("RGB", (60, 25), {"it":"blue","employee":"green","inventory":"purple"}[role]).save(buf, "PNG")
        buf.seek(0)
        res = client.post(BASE+"signature", headers=roles[role], data={"signature": (buf, "sig.png")})
        assert res.status_code == 201, res.get_json()

    sign("employee")
    yield app, api, sign
    with app.app_context():
        db.drop_all()


def request_devices(api, *types, role="employee"):
    data = dict(items=[dict(line_type="device", hw_type=name, quantity=1) for name in types],
                expected_return_at=(utc_now()+timedelta(days=1)).isoformat()+"Z")
    return api(role, "requests", data, 201)["request"]["id"]


def test_all_device_types_and_cross_panel_handover(loans):
    app, api, sign = loans
    ids = [request_devices(api, *types) for types in [
        ["Mobile"], ["Desktop"], ["Tablet"], ["Mobile","Laptop"], ["Laptop","Mobile"], ["Laptop"]]]
    for role in ("it","inventory"):
        inbox = api(role,"inbox?laptops=1&page=1&status=requested")
        assert {r["id"] for r in inbox["requests"]} >= set(ids)
        assert api(role,"inbox?page=1&request_id="+str(ids[0]))["requests"][0]["id"] == ids[0]
    api("employee","inbox",status=403)
    rid = ids[3]
    path = f"requests/{rid}/"
    api("foreign",path+"approve",{},404)
    api("it",path+"approve",{})
    api("inventory",path+"approve",{},400)
    assert 104 in {x["id"] for x in api("it","available-units?hw_type=Mobile")["units"]}
    assert 105 not in {x["id"] for x in api("it","available-units?hw_type=Laptop")["units"]}
    devices = dict(devices=[dict(line_index=0, slot=0, asset_unit_id=104),
                            dict(line_index=1, slot=0, asset_unit_id=105)])
    api("it",path+"assign",devices,409)
    sign("it")
    api("it",path+"assign",devices,409)
    api("inventory","units/105/daily-pool",dict(enabled=True),method="PATCH")
    api("it",path+"assign",devices)
    api("it",path+"assign",devices,400)
    client = app.test_client()
    for suffix, method, data in [("/status","PATCH",{"status":"available"}), ("","PATCH",{"brand":"Other"}),
                                  ("","DELETE",{})]:
        check = client.open("/api/it/units/105"+suffix, headers=it_headers(app), method=method, json=data)
        assert check.status_code == 409, check.get_json()
    counts = client.get("/api/it/summary?laptops=1&loan_counts=1", headers=it_headers(app)).get_json()["summary"]
    assert counts["all_loan_units"] == 2 and counts["day_use_assets"] == 1
    with app.app_context():
        assert DailyUnitHold.query.filter_by(request_id=rid).count() == 2
        if app.config["itam_lifecycle_v1"]:
            assert db.session.get(ITAssetUnit,105).custody_json["admin_id"] == 2
        service.retry_pending_pdfs()
        assert not db.session.get(DailyCheckoutRequest,rid).documents
    api("it",path+"acknowledge",{},403)
    api("other",path+"acknowledge",{},403)
    api("employee",path+"return",{},400)
    assert api("employee",path+"acknowledge",{})["created"]
    pdf = api("employee",path+"documents/acceptance")
    assert pdf.startswith(b"%PDF")
    sign("employee")
    assert not api("employee",path+"acknowledge",{})["created"]
    assert pdf == api("inventory",path+"documents/acceptance")
    api("other",path+"documents/acceptance",status=403)
    api("employee",path+"return",{})
    with app.app_context():
        row = db.session.get(DailyCheckoutRequest,rid)
        row.expected_return_at = utc_now()-timedelta(hours=1)
        db.session.commit()
        service.mark_overdue_and_notify()
        assert row.overdue_notified_at and row.status == "return_requested"
    sign("inventory")
    partial = dict(inspections={"104":"damaged"}, remarks="Screen cracked")
    assert api("inventory",path+"complete-return",partial)["request"]["status"] == "return_requested"
    api("inventory",path+"complete-return",partial,400)
    with app.app_context():
        assert db.session.get(ITAssetUnit,104).status == "repair"
        assert db.session.get(ITAssetUnit,105).status == "daily_out"
    api("inventory",path+"complete-return",dict(inspections={"105":"ok"},remarks="Checked"))
    assert api("employee",path+"documents/return_ack").startswith(b"%PDF")
    assert api("employee",path+"documents/acceptance") == pdf
    with app.app_context():
        assert db.session.get(ITAssetUnit,105).status == "available"
        if app.config["itam_lifecycle_v1"]:
            assert db.session.get(ITAssetUnit,105).lifecycle_status == "InStock"
            assert db.session.get(ITAssetUnit,104).lifecycle_status == "InRepair"
        assert not DailyUnitHold.query.filter_by(request_id=rid).count()
        row = db.session.get(DailyCheckoutRequest,rid)
        assert row.return_row.received_by_admin_id == 3
        assert [e.actor_role for e in row.events if e.event_code=="ACCEPTANCE_ACKNOWLEDGED"] == ["employee"]


def test_self_review_expiry_and_cancellation(loans):
    app, api, sign = loans
    sign("it")
    rid = request_devices(api,"Laptop",role="it")
    path = f"requests/{rid}/"
    api("it",path+"approve",{},403)
    api("inventory",path+"approve",{})
    api("it",path+"assign",dict(asset_unit_id=103),403)
    with app.app_context():
        db.session.get(DailyCheckoutRequest,rid).expected_return_at = utc_now()-timedelta(hours=1)
        db.session.commit()
    api("inventory",path+"assign",dict(asset_unit_id=103),409)
    api("it",path+"cancel",dict(reason="Expired"))
    assert api("inventory",path.rstrip("/"))["request"]["status"]=="cancelled"


def test_accessories_and_partial_handover_controls(loans):
    app, api, sign = loans
    sign("it")
    data = dict(items=[dict(line_type="device",hw_type="Laptop",quantity=2),
                       dict(line_type="accessory",description="Charger",quantity=2)],
                expected_return_at=(utc_now()+timedelta(days=1)).isoformat()+"Z")
    rid = api("employee","requests",data,201)["request"]["id"]
    path = f"requests/{rid}/"
    api("inventory",path+"approve",{})
    api("it","units/105/daily-pool",dict(enabled=True),method="PATCH")
    picks = [dict(line_index=0,slot=slot,asset_unit_id=103) for slot in range(2)]
    comments = [dict(line_index=1,description="Charger",quantity=2,comment="Two USB-C chargers")]
    api("it",path+"assign",dict(devices=picks,accessory_comments=comments),400)
    picks[1]["asset_unit_id"] = 105
    api("it",path+"assign",dict(devices=picks),400)
    api("it",path+"assign",dict(devices=picks,accessory_comments=comments))
    api("employee",path+"cancel",dict(reason="Too late"),400)
    receipt = dict(inspections={"103":"ok","105":"not_working"},remarks="One laptop will not boot")
    api("it",path+"complete-return",receipt,400)
    with app.app_context():
        assert DailyUnitHold.query.filter_by(request_id=rid).count() == 2
    api("it",path+"complete-return",dict(receipt,accessories_received=True))
    with app.app_context():
        assert db.session.get(ITAssetUnit,105).status == "not-working"
    assert api("employee",path+"documents/return_ack").startswith(b"%PDF")
    api("employee",path+"documents/acceptance",status=404)
