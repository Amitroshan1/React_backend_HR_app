"""Loan request through both officer workspaces, with real signatures and PDF files."""
from io import BytesIO
from datetime import timedelta

import pytest
from PIL import Image
from pypdf import PdfReader
from flask_jwt_extended import create_access_token

from it_perf_support import make_app, seed, it_headers
from website import db
from website.datetime_utils import utc_now
from website.daily_checkout import service
from website.models.Admin_models import Admin
from website.models.daily_checkout import DailyCheckoutOutbox, DailyCheckoutRequest, DailyUnitHold
from website.models.it_models import ITAssetUnit

BASE = "/api/it/daily-checkout/"


@pytest.fixture(params=[False, True], ids=["legacy", "itam"])
def loans(tmp_path, monkeypatch, request):
    app = make_app(itam_flags_on=request.param, extra_config={"UPLOADS_ROOT": str(tmp_path)})
    from website.finance import finance_bp
    from website.Admin import admin_bp
    app.register_blueprint(finance_bp,url_prefix="/api/finance")
    app.register_blueprint(admin_bp,url_prefix="/api/admin")
    monkeypatch.setattr(service, "flush_outbox", lambda **kwargs: None)
    with app.app_context():
        db.create_all()
        seed()
        # The generic inventory fixture already holds unit 108. Keep this separate borrower.
        db.session.get(DailyCheckoutRequest,1100).requester_admin_id=4
        for uid,role in [(81,"Finance"),(82,"Admin")]:
            db.session.add(Admin(id=uid,tenant_id=1,emp_id=f"X{uid}",emp_type=role,first_name=role,
                email=role+"@example.test",circle="NHQ",is_active=True))
        db.session.get(Admin, 3).emp_type = "Inventory"
        pool_unit = db.session.get(ITAssetUnit, 105)
        pool_unit.is_daily_pool = False
        pool_unit.brand = "Dell"
        pool_unit.project_code = "ALPHA"
        pool_unit.imei1 = "359000000000105"
        mobile = db.session.get(ITAssetUnit, 104)
        mobile.project_code = "BETA"
        mobile.imei1 = "359000000000104"
        db.session.commit()
        def headers(i):
            a = db.session.get(Admin, i)
            token = create_access_token(identity=str(i), additional_claims={
                "email": a.email, "emp_type": a.emp_type, "tenant_id": 1})
            return {"Authorization": "Bearer " + token}
        roles = dict(it=dict(it_headers(app), **{"X-IT-Laptops": "1"}), employee=headers(2),
                     inventory=headers(3), finance=headers(81), admin=headers(82), other=headers(4), foreign=it_headers(app, 900, 2))
    client = app.test_client()

    def api(role, path, data=None, status=200, method=None):
        res = client.open(path if path.startswith("/") else BASE + path, headers=roles[role], json=data,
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
    assert {u["id"] for u in api("inventory", "pool")["units"] if u["state"] == "On loan"} >= {104, 105}
    api("it", "pool", {"remove": [105]}, 409, method="PATCH")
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
    acceptance = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf)).pages)
    for expected in ("Project name", "ALPHA", "BETA", "Code", "LAPTOP-105", "MOBILE-104",
                     "IMEI number", "359000000000105", "359000000000104",
                     "Assigned by: One IT", "Received by: Emp 2"):
        assert expected in acceptance
    for hidden in ("Brand / Model", "Dell", "Mobile spare 1", "Laptop spare 2"):
        assert hidden not in acceptance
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
    assert 105 in {u["id"] for u in api("it", "pool")["units"] if u["state"] == "Available"}
    returned = api("employee",path+"documents/return_ack")
    assert returned.startswith(b"%PDF")
    returned_text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(returned)).pages)
    for expected in ("Project name", "ALPHA", "BETA", "IMEI number",
                     "Assigned by: One IT", "Received by: Emp 3", "physically received by Emp 3"):
        assert expected in returned_text
    assert "received by #" not in returned_text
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


def test_assign_and_return_emails_list_project_code_and_imei(loans, monkeypatch):
    app, api, sign = loans
    sent = []

    def capture(**kwargs):
        sent.append(kwargs)
        return True, "ok"

    monkeypatch.setattr("website.daily_checkout.email_service.send_email_via_zeptomail", capture)
    app.config["ZEPTO_SENDER_EMAIL"] = "noreply@example.test"

    def send_event(request_id, event):
        from website.daily_checkout.email_service import send_outbox_row
        with app.app_context():
            item = DailyCheckoutOutbox.query.filter_by(request_id=request_id, event_code=event).one()
            send_outbox_row(item)
            db.session.commit()
        assert sent, event
        return sent[-1]

    def assert_device_mail(mail, *extra):
        body = mail["body"]
        for expected in (
            "Type", "Mobile", "Laptop",
            "Device no", "LAPTOP-105", "MOBILE-104",
            "Asset name", "Mobile spare 1", "Laptop spare 2",
            "Serial number",
            "Project name", "ALPHA", "BETA",
            "IMEI number", "359000000000105", "359000000000104",
            "Assigned by", "One IT", "Regards,", "IT Services",
        ) + extra:
            assert expected in body, expected
        for hidden in ("Brand / Model", "Dell"):
            assert hidden not in body, hidden

    sign("it")
    rid = request_devices(api, "Mobile", "Laptop")
    path = f"requests/{rid}/"
    requested_mail = send_event(rid, "REQUEST_CREATED")
    assert requested_mail["subject"].startswith("Loan assets request")
    for expected in (
        "Dear IT Team", "Emp 2", "Requested items", "Mobile", "Laptop",
        "Expected return", "awaiting approval", "Regards,", "IT Services",
    ):
        assert expected in requested_mail["body"], expected
    api("it", path + "approve", {})
    api("inventory", "units/105/daily-pool", dict(enabled=True), method="PATCH")
    api("it", path + "assign", dict(devices=[
        dict(line_index=0, slot=0, asset_unit_id=104),
        dict(line_index=1, slot=0, asset_unit_id=105),
    ]))
    assigned = send_event(rid, "ASSIGNED")
    assert assigned["subject"].startswith("Loan assets assigned")
    assert assigned["recipient_email"] == "emp2@x.com"
    assert_device_mail(assigned, "Dear Emp 2", "Received by", "Emp 2", "acknowledge receipt")

    assert api("employee", path + "acknowledge", {})["created"]
    api("employee", path + "return", {})
    requested = send_event(rid, "RETURN_REQUESTED")
    assert "return requested" in requested["subject"]
    assert_device_mail(requested, "Emp 2", "Pending IT receipt", "complete the return inspection")

    sign("inventory")
    api("inventory", path + "complete-return", dict(inspections={"104": "ok", "105": "ok"}, remarks="Checked"))
    returned = send_event(rid, "RETURNED")
    assert returned["subject"].startswith("Loan assets returned")
    assert returned["recipient_email"] == "emp2@x.com"
    assert_device_mail(returned, "Dear Emp 2", "Received by", "Emp 3", "return is complete")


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


def test_extension_and_investigation(loans):
    app,api,sign=loans
    sign("it")
    rid=request_devices(api,"Mobile")
    path=f"requests/{rid}/"
    api("it",path+"approve",{})
    api("it",path+"assign",dict(asset_unit_id=104))
    api("employee",path+"acknowledge",{})
    original=api("employee",path+"documents/acceptance")
    extension=dict(kind="extension",reason="More field work",due=(utc_now()+timedelta(days=3)).isoformat()+"Z")
    item=api("employee",path+"cases",extension)["item"]
    api("employee",path+"cases",extension,409)
    assert api("it","inbox?status=extensions&page=1")["requests"][0]["id"]==rid
    case="cases/"+str(item["id"])
    review=dict(action="approve",reason="Confirmed assignment",version=item["version"])
    api("employee",case,review,403)
    api("inventory",case,review,403)
    api("it",case,review)
    api("it",case,review,409)
    assert api("employee",case+"/confirmation").startswith(b"%PDF")
    api("other",case+"/confirmation",status=403)
    assert api("employee",path+"documents/acceptance")==original
    api("employee",path+"cases",dict(extension,due=(utc_now()+timedelta(days=5)).isoformat()+"Z"))
    incident=dict(kind="damage",reason="Screen cracked",unit_id=104)
    c=api("employee",path+"cases",incident)["item"]
    api("employee",path+"cases",incident,409)
    assert api("it","inbox?status=extensions&page=1")["requests"]==[]
    api("employee",path+"return",{})
    api("it",path+"complete-return",dict(inspections={"104":"damaged"},remarks="Screen confirmed"))
    from website.daily_checkout.cases import clearance
    with app.app_context():
        assert clearance(2)[0]["incidents"]==["damage"]
    api("it","cases/"+str(c["id"]),dict(action="resolve",version=c["version"],reason="Warranty repair"))
    with app.app_context():
        assert clearance(2)==[]


def test_finance_review_filters(loans):
    from website.models.loan_case import LoanCase
    app, api, _ = loans
    rid = request_devices(api, "Mobile")
    with app.app_context():
        loan = db.session.get(DailyCheckoutRequest, rid)
        loan.requester_name_snapshot = "Sample employee"
        loan.requester_emp_id_snapshot = "EMP-421"
        for i in range(14):
            db.session.add(LoanCase(tenant_id=2 if i == 13 else 1, request_id=rid,
                unit_id=100+i, kind="lost" if i == 0 else "damage", opened_by=2,
                proposed_by=81 if i == 1 else 1, reason="Test", has_evidence=i == 0,
                status="reviewed" if i == 12 else "finance"))
        db.session.commit()
    path = "/api/finance/loan-reviews"
    first = api("finance", path + "?q=sample")
    assert first["counts"] == {"all": 12, "writeoff": 1, "recovery": 11}
    assert len(first["items"]) == 10 and first["has_more"]
    assert not first["items"][1]["can_decide"]
    last = api("finance", path + "?group=recovery&page=2&q=emp-421")
    assert not last["has_more"] and [r["unit_id"] for r in last["items"]] == [111]
    assert api("finance", path + "?group=writeoff&photo=yes")["total"] == 1
    assert api("finance", path + "?group=writeoff&photo=no")["total"] == 0
    assert api("finance", path + "?q=105")["items"][0]["unit_id"] == 105
    assert api("finance", path + "?q=%25")["total"] == 0
    api("finance", path + "?group=bad", status=400)


def test_loss_review_and_exit(loans):
    from website.daily_checkout.cases import clearance,separation
    from website.models.seperation import Resignation,NocDepartmentRequest
    from website.offboarding_service import close_overdue_noc,validate_employee_exit
    app,api,sign=loans
    sign("it")
    data=dict(items=[dict(line_type="device",hw_type="Mobile",quantity=1),
                     dict(line_type="accessory",description="Charger",quantity=1)],
              expected_return_at=(utc_now()+timedelta(days=1)).isoformat()+"Z")
    rid=api("employee","requests",data,201)["request"]["id"]
    pending=request_devices(api,"Laptop")
    path=f"requests/{rid}/"
    api("it",path+"approve",{})
    api("it",path+"assign",dict(asset_unit_id=104,accessory_comments=[
        dict(line_index=1,description="Charger",quantity=1,comment="One charger")]))
    api("employee",path+"acknowledge",{})
    item=api("employee",path+"cases",dict(kind="lost",unit_id=104,reason="Missing on site"))["item"]
    case="cases/"+str(item["id"])
    with app.app_context():
        worker=db.session.get(Admin,2)
        officer=db.session.get(Admin,1)
        db.session.add(Resignation(id=876,admin_id=2,status="Approved",reason="Leaving",resignation_date=utc_now().date()))
        db.session.add(NocDepartmentRequest(id=877,admin_id=2,resignation_id=876,department_key="IT",
                         status="Pending",requested_at=utc_now()-timedelta(days=10),noc_date=utc_now().date()))
        separation(2,officer)
        db.session.commit()
        assert close_overdue_noc(officer,877)[1]==409
        ok,message,_=validate_employee_exit(worker,exit_type="Resigned",force_override=True,
                                           force_override_reason="Testing ordinary HR override")
        assert not ok and "loan" in message
        from website.models.fnf_settlement import FnfSettlement
        from website.payroll_lifecycle_service import update_fnf_settlement_status
        for start, target in (("draft","finalized"),("finalized","paid")):
            settlement=FnfSettlement(admin_id=2,separation_date=utc_now().date(),
                last_working_day=utc_now().date(),status=start,snapshot={})
            db.session.add(settlement)
            db.session.flush()
            with pytest.raises(ValueError, match="outstanding loan"):
                update_fnf_settlement_status(settlement.id,target)
            assert settlement.status==start
    assert api("employee",f"requests/{pending}")["request"]["status"]=="cancelled"
    item=api("it",case,dict(action="investigate",version=item["version"],reason="Police report reviewed"))["item"]
    item=api("it",case,dict(action="propose",amount="1250.25",version=item["version"],reason="Assessed value"))["item"]
    decision=dict(action="authorize",version=item["version"],reason="Write-off approved")
    api("it",case,decision,409)
    api("it","/api/finance/loan-reviews",status=403)
    rows=api("finance","/api/finance/loan-reviews")["items"]
    assert api("finance","/api/finance/loan-reviews?case=999999")["items"]==[]
    assert len(rows)==1 and rows[0]["recovery"]=="1250.25"
    endpoint="/api/finance/loan-reviews/"+str(item["id"])
    api("finance",endpoint,decision,400)
    with app.app_context():
        assert db.session.get(DailyUnitHold,104)
        assert db.session.get(ITAssetUnit,104).status=="daily_out"
    decision["accessories_confirmed"]="yes"
    api("finance",endpoint,decision)
    assert not api("finance","/api/finance/loan-reviews")["items"]
    api("finance",endpoint,decision,409)
    with app.app_context():
        assert clearance(2)==[]
        assert db.session.get(ITAssetUnit,104).status=="retired"
        assert not db.session.get(DailyUnitHold,104)
        assert db.session.get(DailyCheckoutRequest,rid).status=="closed_loss"


def test_policy_validation(loans):
    app,api,sign=loans
    url="/api/admin/loan-policy"
    api("employee",url,status=403)
    rules=api("admin",url)["settings"]
    api("admin",url,dict(rules,max_days=0),400,method="PUT")
    api("admin",url,dict(rules,purpose_required=True,max_open=1),method="PUT")
    req=dict(items=[dict(line_type="device",hw_type="Laptop",quantity=1)])
    api("employee","requests",req,400)
    api("employee","requests",dict(req,notes="Work trip"),201)
    api("employee","requests",dict(req,notes="Work trip"),409)


def test_extension_past_initial_window_and_reminder(loans):
    from website.models.daily_checkout import DailyCheckoutEvent
    app,api,sign=loans
    sign("it")
    data=dict(items=[dict(line_type="device",hw_type="Mobile",quantity=1)],
              expected_return_at=(utc_now()+timedelta(days=29)).isoformat()+"Z")
    rid=api("employee","requests",data,201)["request"]["id"]
    path=f"requests/{rid}/"
    api("it",path+"approve",{})
    api("it",path+"assign",dict(asset_unit_id=104))
    api("employee",path+"acknowledge",{})
    due=utc_now()+timedelta(days=33)
    item=api("employee",path+"cases",dict(kind="extension",reason="More field work",due=due.isoformat()+"Z"))["item"]
    api("it","cases/"+str(item["id"]),dict(action="approve",reason="Field work approved",version=item["version"]))
    with app.app_context():
        for _ in range(2):
            service._notify_upcoming_returns(due-timedelta(hours=12))
        assert DailyCheckoutEvent.query.filter_by(request_id=rid).filter(
            DailyCheckoutEvent.event_code.like("RETURN_DUE_%")).count()==1


def test_manage_pool_with_large_photos_and_stale_assignment(loans):
    from it_perf_support import count_queries

    app, api, _ = loans
    with app.app_context():
        photo = "data:image/jpeg;base64," + "A" * 450000
        for i in range(21):
            db.session.add(ITAssetUnit(
                id=500+i, tenant_id=1, inventory_item_id=10, asset_name="Pool test",
                unit_code=f"POOL-{i}", serial_number=f"POOLSN{i}", hw_type="Laptop",
                category="Hardware", status="available", is_daily_pool=False,
                photos_json=[photo] if i == 0 else [], assignment_photos_json=[photo] if i == 1 else [],
            ))
        db.session.commit()
        engine = db.engine

    with count_queries(engine) as queries:
        first = api("it", "pool-units?q=Pool%20test&page=1")
        second = api("inventory", "pool-units?q=Pool%20test&page=2")
        assert first["has_more"] and not second["has_more"]
        assert [r["id"] for r in first["units"] + second["units"]] == list(range(500,521))
        for role, enabled in (("it", True), ("inventory", False)):
            saved = api(role, "units/500/daily-pool", {"is_daily_pool": enabled}, method="PATCH")
            assert saved["unit"]["isDailyPool"] is enabled
            assert api(role, "pool-units?q=POOLSN0")["units"] == [saved["unit"]]
    reads = [sql.lower() for sql in queries if "from it_asset_units" in sql.lower()]
    assert reads and all("photos_json" not in sql and "custody_json" not in sql for sql in reads)
    with app.app_context():
        db.session.get(ITAssetUnit,500).assigned_to_admin_id = 2
        db.session.commit()
    api("it", "units/500/daily-pool", {"enabled": True}, 409, method="PATCH")
    assert api("inventory", "pool-units?q=POOLSN0")["units"] == []
    api("employee", "pool-units", status=403)
    api("foreign", "units/500/daily-pool", {"enabled": True}, 404, method="PATCH")


def test_loan_search_covers_project_code_and_second_imei(loans):
    app, api, _ = loans
    with app.app_context():
        unit = db.session.get(ITAssetUnit, 105)
        unit.project_ref_code, unit.imei2, unit.asset_tag = "REF-LOAN", "880011223344", "TAG-LOAN"
        db.session.commit()
    for term in ("ref-loan", "223344", "tag-loan"):
        found = api("it", "pool-units?candidates=1&q=" + term)["units"]
        assert [u["id"] for u in found] == [105], term
        assert (found[0]["projectRefCode"], found[0]["imei2"]) == ("REF-LOAN", "880011223344")
    api("it", "pool", {"add": [105]}, method="PATCH")
    member = next(u for u in api("it", "pool")["units"] if u["id"] == 105)
    assert (member["projectRefCode"], member["imei2"], member["assetTag"]) == ("REF-LOAN", "880011223344", "TAG-LOAN")
    for term in ("REF-LOAN", "223344"):
        found = api("it", "available-units?q=" + term)["units"]
        assert [u["id"] for u in found] == [105], term
        assert found[0]["projectRefCode"] == "REF-LOAN"


def test_pool_bulk_edit_and_isolation(loans):
    from website.models.it_models import ITAssetTransition

    app, api, _ = loans
    def members(role="it"):
        return {u["id"] for u in api(role, "pool")["units"]}

    before = members()
    assert 105 not in before and 104 in before
    assert not before.intersection(members("foreign"))
    api("employee", "pool", status=403)
    api("employee", "pool", {"add": [105]}, 403, method="PATCH")
    api("foreign", "pool", {"add": [105]}, 404, method="PATCH")
    search = "pool-units?candidates=1&q="
    for term in ("", "L", "%25%25", "LAP-100", "MOBILE-104"):
        assert not api("it", search + term)["units"]
    assert [u["id"] for u in api("inventory", search + "LAPTOP-105")["units"]] == [105]
    found = api("it", search + "ALPHA")["units"]
    assert [u["id"] for u in found] == [105]
    assert found[0]["brand"] == "Dell" and found[0]["projectCode"] == "ALPHA" and found[0]["imei1"] == "359000000000105"
    assert [u["id"] for u in api("it", search + "Dell")["units"]] == [105]
    assert [u["id"] for u in api("it", search + "359000000000105")["units"]] == [105]
    for bad in ({}, {"add": True}, {"add": [True]}, {"add": [105, 105]}, {"add": [105], "remove": [105]}):
        api("it", "pool", bad, 400, method="PATCH")
    for invalid in (100, 104):
        api("inventory", "pool", {"add": [105, invalid]}, 409, method="PATCH")
        assert members() == before
    changes = {"add": [105], "remove": [104]}
    api("inventory", "pool", changes, method="PATCH")
    assert members() == (before - {104}) | {105}
    assert not api("it", search + "LAPTOP-105")["units"]
    assert 104 not in {u["id"] for u in api("it", "available-units?hw_type=Mobile")["units"]}
    api("it", "pool", changes, 409, method="PATCH")
    with app.app_context():
        logs = ITAssetTransition.query.filter_by(action_code="LOAN_POOL").all()
        assert sorted((r.asset_unit_id, r.actor_admin_id) for r in logs) == [(104, 3), (105, 3)]
    api("it", "pool", {"add": [104], "remove": [105]}, method="PATCH")
    assert members("inventory") == before
