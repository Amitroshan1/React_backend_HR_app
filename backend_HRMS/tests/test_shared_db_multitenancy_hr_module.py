"""Module rollout — HR: employee lists, lookups and approvals stay inside the caller's tenant."""
import importlib
import pkgutil
from datetime import date, timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    # confirmation_request references a Signup model that is not defined.
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin, EmployeeExitHistory  # noqa: E402
from website.models.attendance import LeaveApplication, LeaveBalance  # noqa: E402
from website.models.employee_circle_history import EmployeeCircleHistory  # noqa: E402
from website.models.seperation import Resignation  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402

HR_TYPE = "Human Resource"
TODAY = date.today()


@pytest.fixture()
def app():
    from website.Human_resource import hr

    app = Flask("tenancy_hr_module")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-tenancy-hr-module-secret-32b",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(hr, url_prefix="/api/HumanResource")

    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"),
            Tenant(id=2, name="Two", slug="two", plan="enterprise", status="active"),
        ])
        common = dict(circle="NHQ", is_active=True, is_exited=False, doj=TODAY - timedelta(days=400))
        db.session.add_all([
            Admin(id=1, tenant_id=1, email="hr@one.com", emp_id="H1", first_name="One HR", emp_type=HR_TYPE, **common),
            Admin(id=2, tenant_id=1, email="dup@x.com", emp_id="E1", first_name="Alpha Dev", emp_type="Engineering", **common),
            Admin(id=3, tenant_id=2, email="hr@two.com", emp_id="H1", first_name="Two HR", emp_type=HR_TYPE, **common),
            Admin(id=4, tenant_id=2, email="dup@x.com", emp_id="E1", first_name="Beta Dev", emp_type="Engineering", **common),
        ])
        db.session.flush()
        for aid in (2, 4):
            db.session.add(LeaveBalance(
                admin_id=aid, privilege_leave_balance=5, casual_leave_balance=5, compensatory_leave_balance=0,
            ))
            db.session.add(LeaveApplication(
                id=aid * 10, admin_id=aid, leave_type="Casual Leave", reason="Family function at home",
                start_date=TODAY + timedelta(days=5), end_date=TODAY + timedelta(days=5), status="Pending",
            ))
            db.session.add(Resignation(
                admin_id=aid, resignation_date=TODAY + timedelta(days=30), reason="Moving city", status="Pending",
            ))
            db.session.add(EmployeeCircleHistory(
                admin_id=aid, from_circle="BLR", to_circle="NHQ",
                effective_from=TODAY - timedelta(days=10), recorded_by="hr",
            ))
        db.session.add(EmployeeExitHistory(admin_id=4, exit_date=TODAY, exit_type="Resignation"))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _hr(app, tenant_id):
    admin_id = 1 if tenant_id == 1 else 3
    with app.app_context():
        token = create_access_token(
            identity=str(admin_id),
            additional_claims={"email": f"hr@{'one' if tenant_id == 1 else 'two'}.com",
                               "emp_type": HR_TYPE, "tenant_id": tenant_id},
        )
    return {"Authorization": f"Bearer {token}"}


BASE = "/api/HumanResource"


@pytest.fixture()
def employee360(app, tmp_path):
    from website.Accounts import Accounts
    from website.files import files_bp

    app.config["UPLOADS_ROOT"] = str(tmp_path)
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    app.register_blueprint(files_bp, url_prefix="/api/files")
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = _hr(app, 1)["Authorization"]
    return client


def test_employee360_asset_image(employee360, tmp_path):
    path = "tenants/1/itam/units/example.png"
    image = tmp_path / path
    image.parent.mkdir(parents=True)
    image.write_bytes(b"sample image")
    res = employee360.get("/api/files/resolve", query_string={"path": path})
    assert res.status_code == 200 and res.json["success"]
    for url in (res.json["url"], "/api/files/content/" + path):
        response = employee360.get(url)
        assert response.status_code == 200 and response.data == image.read_bytes()
        response.close()


def test_employee360_documents(employee360, tmp_path):
    from website.models.education import Education, UploadDoc

    keys = ("aadhaar_front", "aadhaar_back", "pan_front", "pan_back", "passbook_front", "appointment_letter")
    docs = {key: f"tenants/1/profile/2_{key}.pdf" for key in keys}
    certificate = "tenants/1/profile/2_education_certificate.pdf"
    (tmp_path / "tenants/1/profile").mkdir(parents=True)
    for path in [certificate, *docs.values()]:
        (tmp_path / path).write_bytes(b"%PDF-" + path.encode())
    db.session.add(UploadDoc(admin_id=2, **docs))
    db.session.add(Education(admin_id=2, qualification="School", institution="School", board="Board",
                             start=TODAY, end=TODAY, marks="A", doc_file=certificate))
    db.session.commit()
    res = employee360.get(f"{BASE}/employee/profile/2")
    assert res.status_code == 200 and res.json["success"]
    profile = res.json["profile"]
    assert profile["admin"]["id"] == 2
    assert profile["education"][0]["doc_file"] == certificate
    assert {key: profile["documents"][key] for key in keys} == docs
    for path in [certificate, *docs.values()]:
        res = employee360.get(f"/api/files/content/{path}")
        assert res.status_code == 200 and res.data == b"%PDF-" + path.encode()
        res.close()
    assert employee360.get("/api/files/content/tenants/2/profile/4_pan_front.pdf").status_code in (403, 404)
    assert employee360.get("/api/files/content/tenants/1/profile/2_missing.pdf").status_code == 404

    db.session.add(Admin(id=5, tenant_id=1, email="acc@one.com", emp_id="A1", first_name="Accounts",
                         emp_type="Accounts", circle="NHQ", is_active=True, is_exited=False))
    db.session.commit()
    token = create_access_token(identity="5", additional_claims={
        "email": "acc@one.com", "emp_type": "Accounts", "tenant_id": 1,
    })
    headers = {"Authorization": f"Bearer {token}"}
    res = employee360.get("/api/accounts/employee-documents/2", headers=headers)
    assert res.status_code == 200 and res.json["documents"]["pan_front"] == docs["pan_front"], res.json
    res = employee360.get("/api/accounts/file/" + docs["pan_front"], headers=headers)
    assert res.status_code == 200 and res.data == b"%PDF-" + docs["pan_front"].encode()
    res.close()


@pytest.mark.parametrize("url,key", [
    ("/display-details?user_id=2&detail_type=Attendance&year=2026&month=1", "attendance"),
    ("/leave-updation/requests?admin_id=2&request_type=all&status=all", "requests"),
    ("/leave-updation/policy", "policy"),
    ("/employees/2/compoff/ledger", "ledger"),
    ("/employees/2/exit-checklist", "offboarding"),
    ("/employee/2/assets", "assets"),
])
def test_employee360_read(employee360, url, key):
    res = employee360.get(BASE + url)
    assert res.status_code == 200 and res.json["success"], res.json
    assert key in res.json


def test_employee360_download(employee360):
    res = employee360.get(f"{BASE}/employee/attendance-download/2?month=2026-01")
    assert res.status_code == 200 and res.data.startswith(b"PK")


def test_employee360_leave(employee360, monkeypatch):
    monkeypatch.setattr("website.Human_resource.send_hr_leave_updation_email", lambda *args, **kwargs: None)
    monkeypatch.setattr("website.approval_settings.maybe_notify_bypass", lambda *args, **kwargs: None)
    balance = BASE + "/leave-balance/2"
    res = employee360.put(balance, json={"casual_leave_balance": 6})
    assert res.status_code == 200 and res.json["success"], res.json
    assert employee360.get(balance).json["leave_balance"]["casual_leave_balance"] == 6
    day = TODAY - timedelta(days=(TODAY.weekday() - 1) % 7)
    payload = dict(admin_id=2, leave_type="Casual Leave", start_date=day.isoformat(), end_date=day.isoformat())
    url = BASE + "/leave-updation/requests"
    res = employee360.post(url + "/preview", json=payload)
    assert res.status_code == 200 and res.json["success"] and res.json["preview"], res.json
    res = employee360.post(url, json=dict(payload, reason="Family function at home"))
    assert res.status_code in (200, 201, 202) and res.json["success"], res.json


def test_employee360_accounts(employee360):
    url = "/api/accounts/employee-accounts-profile"
    res = employee360.put(url, json=dict(admin_id=2, employee_number="E1", designation="Engineer"))
    assert res.status_code == 200 and res.json["success"], res.json
    res = employee360.get(url + "?admin_id=2")
    assert res.status_code == 200 and res.json["profile"]["designation"] == "Engineer", res.json
    bank = employee360.put(url, json={
        "admin_id": 2,
        "employee_number": "E1",
        "tax_regime": "New Tax Regime",
        "pan": "ABCDE1234F",
        "bank": {
            "account_holder": "Eve",
            "bank_account_number": "123456789012",
            "bank_name": "HDFC Bank",
            "ifsc_code": "hdfc0001234",
            "account_type": "Savings",
        },
    })
    assert bank.status_code == 200 and bank.json["success"], bank.json
    saved_bank = (bank.json.get("profile") or {}).get("bank") or {}
    assert saved_bank.get("bank_account_number") == "123456789012"
    assert saved_bank.get("ifsc_code") == "HDFC0001234"
    loaded = employee360.get(url + "?admin_id=2").json["profile"]
    assert loaded["bank"]["ifsc_code"] == "HDFC0001234"
    assert loaded["bank"]["bank_account_number"] == "123456789012"
    assert loaded["bank"]["bank_name"] == "HDFC Bank"
    assert "Account:" in (loaded.get("bank_details") or "")
    bad = employee360.put(url, json={"admin_id": 2, "bank": {"ifsc_code": "BAD"}})
    assert bad.status_code == 400
    assert employee360.get("/api/accounts/employee-documents/2").status_code == 403


def test_employee360_offboarding_access(app):
    client = app.test_client()
    url = f"{BASE}/employees/2/offboarding"
    assert client.get(url).status_code == 401
    token = create_access_token(identity="2", additional_claims={
        "email": "dup@x.com", "emp_type": "Engineering", "tenant_id": 1,
    })
    assert client.get(url, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert client.get(url, headers=_hr(app, 2)).status_code == 404
    empty = client.get(f"{BASE}/employees/1/offboarding", headers=_hr(app, 1)).json
    assert empty["success"] and empty["separation"] is None and not empty["previous"]


def test_employee360_offboarding_clearances(app, tmp_path, monkeypatch):
    from datetime import datetime
    from website.models.seperation import NocDepartmentRequest

    client = app.test_client()
    url = f"{BASE}/employees/2/offboarding"
    headers = _hr(app, 1)
    first = Resignation.query.filter_by(admin_id=2).one()
    first.status = "Revoked"
    first.notice_period_days = 45
    db.session.add(NocDepartmentRequest(admin_id=2, resignation_id=first.id, department_key="IT",
                                        noc_date=TODAY, status="Pending"))
    db.session.commit()
    closed = client.get(url, headers=headers).json["separation"]
    assert closed["bucket"] == "revoked" and closed["noc_items"][0]["status"] == "Rejected"
    assert not closed["noc_items"][0]["is_overdue"]
    assert closed["notice"]["notice_period_days"] == 45

    latest = Resignation(admin_id=2, resignation_date=TODAY, status="Approved", reason="Relocation")
    db.session.add(latest)
    db.session.flush()
    for department, status in (("IT", "Uploaded"), ("HR", "Cleared"), ("MANAGER", "Pending")):
        db.session.add(NocDepartmentRequest(
            admin_id=2, resignation_id=latest.id, department_key=department, status=status,
            noc_date=TODAY, requested_at=datetime.now() - timedelta(days=40),
            file_path="noc/example.pdf" if status == "Uploaded" else None,
        ))
    db.session.commit()
    body = client.get(url, headers=headers).json
    detail = body["separation"]
    assert detail["bucket"] == "noc_pending" and detail["noc_uploaded"] == 2
    assert [row["cleared"] for row in detail["noc_items"]] == [True, True, False]
    assert detail["noc_items"][0]["can_download"] and detail["noc_items"][2]["is_overdue"]
    monkeypatch.setattr(app, "root_path", str(tmp_path))
    file = tmp_path / "static/uploads/noc/example.pdf"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"%PDF-clearance")
    download = f"{BASE}/separations/{latest.id}/noc/{detail['noc_items'][0]['id']}/download"
    assert client.get(download, headers=headers).data == file.read_bytes()
    assert client.get(download, headers=_hr(app, 2)).status_code == 404
    assert body["previous"][0]["resignation_id"] == first.id
    assert len(body["previous"][0]["noc_items"]) == 1
    assert body["leave_pending"] == 1 and body["fnf_status"] == "none"
    latest.admin.is_exited = True
    db.session.add(EmployeeExitHistory(admin_id=2, exit_type="Resigned", exit_date=TODAY, last_working_day=TODAY))
    db.session.commit()
    exited = client.get(url, headers=headers).json
    assert exited["is_exited"] and exited["last_working_day"] == TODAY.isoformat()
    assert client.get(f"{BASE}/employees/2/exit-checklist", headers=headers).status_code == 409


def test_hr_directory_filters_and_isolation(app):
    c = app.test_client()
    url = f"{BASE}/employee-directory"
    assert c.get(url).status_code == 401
    token = create_access_token(identity="2", additional_claims={
        "emp_type": "Engineering", "email": "dup@x.com", "tenant_id": 1,
    })
    assert c.get(url, headers={"Authorization": f"Bearer {token}"}).status_code == 403
    headers = _hr(app, 1)
    assert c.get(url, headers=headers).get_json()["count"] == 2
    for args in ("q=alp", "q=e1", "circle=nhq&emp_type=engineering"):
        data = c.get(f"{url}?{args}", headers=headers).get_json()
        assert [e["id"] for e in data["employees"]] == [2]
    for args in ("q=Beta", "q=%25", "page=2"):
        assert not c.get(f"{url}?{args}", headers=headers).get_json()["employees"]
    assert c.get(f"{url}?page=0", headers=headers).status_code == 400
    db.session.get(Admin, 2).is_active = False
    db.session.commit()
    assert c.get(url, headers=headers).get_json()["count"] == 1


def test_hr_directory_combines_name_circle_and_department(app):
    db.session.get(Admin, 1).first_name = "Amit"
    db.session.commit()
    c = app.test_client()
    url = f"{BASE}/employee-directory"
    filters = dict(q="Amit", circle="NHQ", emp_type="Human Resource", page=1)
    headers = _hr(app, 1)
    data = c.get(url, query_string=filters, headers=headers).get_json()
    assert [row["id"] for row in data["employees"]] == [1]
    for change in (dict(q="Alpha"), dict(circle="Pune"), dict(emp_type="Engineering")):
        data = c.get(url, query_string={**filters, **change}, headers=headers).get_json()
        assert data["employees"] == []
        assert data["count"] == 0


def test_hr_directory_pages_have_stable_order_and_skip_exits(app):
    for number in range(5, 11):
        db.session.add(Admin(
            id=number, tenant_id=1, email=f"dev{number}@example.com", emp_id=f"E{number}",
            first_name="Same Name", emp_type="Engineering", circle="NHQ",
            is_active=True, is_exited=number == 10, doj=TODAY,
        ))
    db.session.commit()
    c = app.test_client()
    for page, expected in [(1, [5, 6, 7, 8]), (2, [9])]:
        data = c.get(f"{BASE}/employee-directory?q=same&page={page}", headers=_hr(app, 1)).get_json()
        assert data["count"] == 5
        assert [e["id"] for e in data["employees"]] == expected


def test_hr_dashboard_attendance_export(app):
    from io import BytesIO
    from openpyxl import load_workbook

    db.session.add(Admin(id=5, tenant_id=1, email="other@one.com", emp_id="E2",
                         first_name="Other Dev", emp_type="Engineering", circle="BLR",
                         is_active=True, is_exited=False))
    db.session.commit()
    c = app.test_client()
    url = f"{BASE}/download-excel"
    headers = _hr(app, 1)
    for params in ({}, {"circle": "NHQ"}, {"emp_type": "Engineering"}):
        assert c.get(url, query_string=params, headers=headers).status_code == 400
    res = c.get(f"{url}?circle=NHQ&emp_type=Engineering&month=2026-01", headers=headers)
    assert res.status_code == 200
    workbook = load_workbook(BytesIO(res.data), read_only=True)
    try:
        rows = workbook.active.values
        header = next(rows)
        assert (header[1], header[4], header[7]) == ("Engineering", "NHQ", "January 2026")
        assert [row[4] for row in rows if row[0] == "Emp ID:"] == ["Alpha Dev"]
    finally:
        workbook.close()


def test_search_lists_only_own_tenant(app):
    c = app.test_client()
    res = c.get(f"{BASE}/search?circle=NHQ&emp_type=Engineering", headers=_hr(app, 1))
    assert [e["id"] for e in res.get_json()["employees"]] == [2]
    res = c.get(f"{BASE}/employee/search?circle=NHQ&emp_type=Engineering", headers=_hr(app, 2))
    assert [e["id"] for e in res.get_json()["employees"]] == [4]


def test_employee_search_empty_returns_no_employee_message(app):
    res = app.test_client().get(
        f"{BASE}/employee/search?circle=HO&emp_type=Accounts",
        headers=_hr(app, 1),
    )
    body = res.get_json()
    assert res.status_code == 200
    assert body["success"] is True
    assert body["employees"] == []
    assert "No employee exists for Accounts in HO" in (body.get("message") or "")


def test_active_employees_only_own_tenant(app):
    res = app.test_client().get(f"{BASE}/employees/active", headers=_hr(app, 1))
    assert sorted(e["id"] for e in res.get_json()["employees"]) == [1, 2]


def test_dashboard_counts_only_own_tenant(app):
    c = app.test_client()
    one = c.get(f"{BASE}/dashboard", headers=_hr(app, 1)).get_json()["counts"]
    two = c.get(f"{BASE}/dashboard", headers=_hr(app, 2)).get_json()["counts"]
    assert one["total_employees"] == 2 and two["total_employees"] == 2
    assert one["exits_this_month"] == 0 and two["exits_this_month"] == 1


def test_leave_requests_list_only_own_tenant(app):
    res = app.test_client().get(f"{BASE}/leave-updation/requests?request_type=leave", headers=_hr(app, 1))
    assert [r["id"] for r in res.get_json()["requests"]] == [20]


def test_cannot_update_other_tenants_leave(app):
    c = app.test_client()
    res = c.patch(f"{BASE}/leave-updation/requests/40", json={"status": "Rejected"}, headers=_hr(app, 1))
    assert res.status_code == 404
    with app.app_context():
        assert db.session.get(LeaveApplication, 40).status == "Pending"
    assert c.get(f"{BASE}/leave-updation/requests/40/audit", headers=_hr(app, 1)).status_code == 404


def test_leave_on_behalf_rejects_other_tenants_employee(app):
    body = {"admin_id": 4, "leave_type": "Casual Leave", "start_date": TODAY.isoformat(), "end_date": TODAY.isoformat()}
    res = app.test_client().post(f"{BASE}/leave-updation/requests/preview", json=body, headers=_hr(app, 1))
    assert res.status_code == 404


def test_display_details_rejects_other_tenants_employee(app):
    c = app.test_client()
    url = f"{BASE}/display-details?user_id={{}}&detail_type=Leave%20Details"
    assert c.get(url.format(4), headers=_hr(app, 1)).status_code == 404
    assert c.get(url.format(2), headers=_hr(app, 1)).status_code == 200


def test_employee_by_email_resolves_in_own_tenant(app):
    c = app.test_client()
    one = c.get(f"{BASE}/employee/by-email/dup@x.com", headers=_hr(app, 1)).get_json()["employee"]
    two = c.get(f"{BASE}/employee/by-email/dup@x.com", headers=_hr(app, 2)).get_json()["employee"]
    assert one["first_name"] == "Alpha Dev" and two["first_name"] == "Beta Dev"


def test_url_employee_id_of_other_tenant_is_not_found(app):
    c = app.test_client()
    assert c.get(f"{BASE}/employee/profile/4", headers=_hr(app, 1)).status_code == 404
    assert c.get(f"{BASE}/leave-balance/4", headers=_hr(app, 1)).status_code == 404
    assert c.get(f"{BASE}/leave-balance/2", headers=_hr(app, 1)).status_code == 200


def test_noc_list_only_own_tenant(app):
    res = app.test_client().get(f"{BASE}/noc", headers=_hr(app, 1))
    assert [r["admin_id"] for r in res.get_json()["noc_list"]] == [2]


def test_circle_transfers_only_own_tenant(app):
    res = app.test_client().get(f"{BASE}/circle-transfers", headers=_hr(app, 2))
    assert {t.get("admin_id") for t in res.get_json()["transfers"]} == {4}


def test_offboarding_dashboard_only_own_tenant(app):
    c = app.test_client()
    one = c.get(f"{BASE}/offboarding/dashboard", headers=_hr(app, 1)).get_json()
    two = c.get(f"{BASE}/offboarding/dashboard", headers=_hr(app, 2)).get_json()
    assert one["analytics"]["total_exits"] == 0
    assert two["analytics"]["total_exits"] == 1


def test_employee_lookup_by_emp_id_resolves_in_own_tenant(app):
    c = app.test_client()
    assert c.get(f"{BASE}/employee/lookup?emp_id=E1", headers=_hr(app, 2)).get_json()["employee"]["admin_id"] == 4
    assert c.get(f"{BASE}/employee/lookup?emp_id=E1", headers=_hr(app, 1)).get_json()["employee"]["admin_id"] == 2


def test_family_photo_is_saved_in_the_employee_company(app, tmp_path):
    import io

    from website.models.family_models import FamilyDetails

    app.root_path = str(tmp_path / "site")
    (tmp_path / "site").mkdir()
    with app.app_context():
        row = FamilyDetails(
            admin_id=4, name="Kid", dob=TODAY, age=8, relation="Son",
            occupation="Student", address="Home",
        )
        db.session.add(row)
        db.session.commit()
        family_id = row.id
    client = app.test_client()
    saved = client.post(
        f"{BASE}/family/{family_id}/photo",
        data={"photo": (io.BytesIO(b"png"), "kid.png")},
        headers=_hr(app, 2),
    )
    assert saved.status_code == 200, saved.get_json()
    key = saved.get_json()["photo_filename"]
    assert key.startswith("tenants/2/family/")
    assert (tmp_path / "site" / "static" / "uploads").joinpath(*key.split("/")).is_file()
    denied = client.post(
        f"{BASE}/family/{family_id}/photo",
        data={"photo": (io.BytesIO(b"png"), "kid.png")},
        headers=_hr(app, 1),
    )
    assert denied.status_code == 404


def test_designation_change_waits_for_admin_approval(app, monkeypatch):
    from website.employee_profile_change_service import decide_profile_change, get_change_request
    from website.models.emp_detail_models import Employee

    client = app.test_client()
    res = client.put(
        f"{BASE}/employee/by-email/dup@x.com",
        json={"designation": "Software Engineer"},
        headers=_hr(app, 1),
    )
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["pending_approval"] is True
    assert body["pending_fields"] == ["designation"]

    with app.app_context():
        employee = Employee.query.filter_by(admin_id=2).first()
        assert employee is None or employee.designation != "Software Engineer"
        pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    assert pending["count"] == 1
    request_id = pending["requests"][0]["id"]
    hidden = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 2)).get_json()
    assert hidden["count"] == 0

    monkeypatch.setattr(
        "website.employee_profile_change_service.current_admin",
        lambda: db.session.get(Admin, 1),
    )
    with app.app_context():
        row = get_change_request(1, request_id)
        payload, message, status = decide_profile_change(row, "approve")
        assert status == 200, message
        assert payload["status"] == "approved"
        employee = Employee.query.filter_by(admin_id=2).first()
        assert employee is not None
        assert employee.designation == "Software Engineer"
        history = client.get(f"{BASE}/employee-change-requests?status=approved", headers=_hr(app, 1)).get_json()
    assert history["requests"][0]["decided_by_name"]


def test_new_signup_cannot_sign_in_until_admin_approves(app, monkeypatch):
    from website.employee_profile_change_service import decide_profile_change, get_change_request
    from website.models.master_data import MasterData

    with app.app_context():
        db.session.add_all([
            MasterData(tenant_id=1, master_type="department", name="Engineering", is_active=True),
            MasterData(tenant_id=1, master_type="circle", name="NHQ", is_active=True),
        ])
        db.session.commit()

    client = app.test_client()
    res = client.post(
        f"{BASE}/signup",
        json={
            "email": "newhire@one.com",
            "first_name": "New Hire",
            "user_name": "newhire",
            "mobile": "9999999999",
            "emp_id": "NH1",
            "doj": TODAY.isoformat(),
            "emp_type": "Engineering",
            "circle": "NHQ",
            "designation": "Software Engineer",
            "employment_status": "probation",
        },
        headers=_hr(app, 1),
    )
    body = res.get_json()
    assert res.status_code == 201, body
    assert body["pending_approval"] is True
    with app.app_context():
        assert Admin.query.filter_by(email="newhire@one.com").first() is None

    pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    signup = next(row for row in pending["requests"] if row["request_type"] == "signup")
    assert any(item["to"] == "90 (default)" for item in signup["fields"])
    from website.notice_settings import save_notice_settings
    save_notice_settings({"default_days": 60}, 1)
    monkeypatch.setattr(
        "website.employee_profile_change_service.current_admin",
        lambda: db.session.get(Admin, 1),
    )
    with app.app_context():
        row = get_change_request(1, signup["id"])
        payload, message, status = decide_profile_change(row, "approve")
        assert status == 200, message
        created = Admin.query.filter_by(email="newhire@one.com").one()
        assert created.is_active is True
        assert created.emp_id == "NH1"
        assert created.notice_period_days == 90


def test_exit_and_rehire_wait_for_admin_approval(app, monkeypatch):
    from website.employee_profile_change_service import decide_profile_change, get_change_request

    client = app.test_client()
    past = (TODAY - timedelta(days=100)).isoformat()
    exit_body = {
        "employee_email": "dup@x.com",
        "exit_type": "Resigned",
        "exit_reason": "Moving city",
        "exit_date": past,
        "last_working_day": past,
    }
    res = client.post(f"{BASE}/mark-exit", json=exit_body, headers=_hr(app, 1))
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["pending_approval"] is True
    with app.app_context():
        assert db.session.get(Admin, 2).is_exited is False

    pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    exit_row = next(row for row in pending["requests"] if row["request_type"] == "exit")
    assert exit_row["request_label"] == "Employee exit"
    hidden = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 2)).get_json()
    assert all(row["id"] != exit_row["id"] for row in hidden["requests"])

    monkeypatch.setattr(
        "website.employee_profile_change_service.current_admin",
        lambda: db.session.get(Admin, 1),
    )
    with app.app_context():
        row = get_change_request(1, exit_row["id"])
        payload, message, status = decide_profile_change(row, "reject", "Not now")
        assert status == 200, message
        assert payload["status"] == "rejected"
        assert db.session.get(Admin, 2).is_exited is False

    res = client.post(f"{BASE}/mark-exit", json=exit_body, headers=_hr(app, 1))
    assert res.status_code == 200, res.get_json()
    pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    exit_row = next(row for row in pending["requests"] if row["request_type"] == "exit")
    with app.app_context():
        row = get_change_request(1, exit_row["id"])
        payload, message, status = decide_profile_change(row, "approve")
        assert status == 200, message
        employee = db.session.get(Admin, 2)
        assert employee.is_exited is True

    res = client.post(f"{BASE}/archive/employee/2/rejoin", headers=_hr(app, 1))
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["pending_approval"] is True
    with app.app_context():
        assert db.session.get(Admin, 2).is_exited is True

    pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    rehire = next(row for row in pending["requests"] if row["request_type"] == "rehire")
    with app.app_context():
        row = get_change_request(1, rehire["id"])
        payload, message, status = decide_profile_change(row, "approve")
        assert status == 200, message
        employee = db.session.get(Admin, 2)
        assert employee.is_exited is False
        assert employee.is_active is True


def test_hr_written_request_is_visible_only_to_that_company(app, monkeypatch):
    from website.employee_profile_change_service import decide_profile_change, get_change_request

    client = app.test_client()
    res = client.post(
        f"{BASE}/admin-requests",
        json={"subject": "Add Finance department", "details": "Please add a Finance department for the new team."},
        headers=_hr(app, 1),
    )
    body = res.get_json()
    assert res.status_code == 201, body
    assert body["pending_approval"] is True

    pending = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 1)).get_json()
    row_json = next(row for row in pending["requests"] if row["request_type"] == "general")
    assert row_json["request_label"] == "General request"
    assert row_json["employee_name"] == "Add Finance department"
    hidden = client.get(f"{BASE}/employee-change-requests?status=pending", headers=_hr(app, 2)).get_json()
    assert all(row["id"] != row_json["id"] for row in hidden["requests"])

    monkeypatch.setattr(
        "website.employee_profile_change_service.current_admin",
        lambda: db.session.get(Admin, 1),
    )
    with app.app_context():
        row = get_change_request(1, row_json["id"])
        payload, message, status = decide_profile_change(row, "approve")
        assert status == 200, message
        assert payload["status"] == "approved"
        assert any(field["field"] == "details" for field in payload["fields"])


def test_notice_legacy_policy_edit_and_active_resignation(app, monkeypatch):
    from website.company_settings import save_settings
    from website.notice_settings import save_notice_settings, notice_period_days_for
    from website.employee_profile_change_service import decide_profile_change, get_change_request
    from website.leave_attendence import _serialize_notice
    from website.models.Admin_models import AuditLog

    client = app.test_client()
    headers = _hr(app, 1)
    path = f"{BASE}/employee/by-email/dup@x.com"
    policy = f"{BASE}/notice-policy?circle=nhq"
    save_settings("notice", 1, {"default_days": 30, "by_circle": {"NHQ": 55}})
    assert client.get(policy, headers=headers).json["days"] == 55
    assert client.get(policy, headers=_hr(app, 2)).json["days"] == 90
    assert client.get(path, headers=_hr(app, 2)).json["employee"]["notice_period_days"] == 30
    save_notice_settings({"default_days": 95, "by_circle": {"NHQ": 65}}, 1)
    save_notice_settings({"default_days": 80}, 1)
    assert client.get(policy, headers=headers).json["days"] == 65
    assert client.get(f"{BASE}/notice-policy?circle=Delhi", headers=headers).json["days"] == 80
    assert client.put(path, headers=headers, json={"first_name": "Updated"}).status_code == 200
    assert db.session.get(Admin, 2).notice_period_days is None
    assert client.get(path, headers=headers).json["employee"]["notice_period_days"] == 55
    for bad in [0, 366, -1, True, 1.5, "60", None]:
        assert client.put(path, headers=headers, json={"notice_period_days": bad}).status_code == 400
    pending = client.put(path, headers=headers, json={"notice_period_days": 45}).json
    assert pending["pending_fields"] == ["notice_period_days"]
    assert client.get(path, headers=headers).json["employee"]["notice_period_days"] == 55
    requests = client.get(f"{BASE}/employee-change-requests?status=pending", headers=headers).json
    row = get_change_request(1, requests["requests"][0]["id"])
    monkeypatch.setattr("website.employee_profile_change_service.current_admin", lambda: db.session.get(Admin, 1))
    assert decide_profile_change(row, "approve")[2] == 200
    assert client.get(path, headers=headers).json["employee"]["notice_period_days"] == 45
    res = Resignation.query.filter_by(admin_id=2).one()
    assert _serialize_notice(res)["notice_period_days"] == 55
    assert notice_period_days_for(db.session.get(Admin, 4)) == 30
    assert AuditLog.query.filter_by(action="Notice period: 55 to 45 days").count() == 1
    monkeypatch.setattr("website.approval_settings.approval_required", lambda key: False)
    assert client.put(path, headers=headers, json={"notice_period_days": 37}).status_code == 200
    assert client.get(path, headers=headers).json["employee"]["notice_period_days"] == 37
    assert _serialize_notice(res)["notice_period_days"] == 55


def test_notice_transfer_and_accepted_offer(app):
    from website.Human_resource import _apply_circle_transfer
    from website.notice_settings import save_notice_settings, notice_period_days_for, signup_notice
    from website.company_settings import save_settings
    from website.ats_service import create_or_update_offer, candidate_signup_payload
    from website.models.recruitment import Candidate, JobRequisition
    from website.offer_acceptance_service import issue_acceptance_token, get_public_offer_context, accept_offer
    from website.offer_letter_service import build_offer_letter_payload, generate_offer_letter_pdf

    save_settings("notice", 1, {"by_circle": {"NHQ": 60, "Delhi": 15}})
    employee = db.session.get(Admin, 2)
    assert _apply_circle_transfer(employee, "Delhi", TODAY, "HR")[0]
    db.session.commit()
    assert notice_period_days_for(employee) == 60
    save_notice_settings({"by_circle": {"Delhi": 40}}, 1)
    assert notice_period_days_for(employee) == 60
    assert signup_notice({}, "Delhi", 1) == (40, "circle")
    assert signup_notice({"notice_period_days": 60}, "Delhi", 1) == (60, "custom")
    with pytest.raises(ValueError):
        signup_notice({"notice_period_days": 15, "notice_source": "circle"}, "Delhi", 1)
    candidate = Candidate(full_name="Test Hire", email="hire@one.com", tenant_id=1,
                          requisition=JobRequisition(title="Engineer", tenant_id=1, circle="Delhi"))
    db.session.add(candidate)
    db.session.commit()
    offer = create_or_update_offer(candidate.id, {})
    assert offer.notice_period_days == 40
    offer = create_or_update_offer(candidate.id, {"notice_period_days": 48})
    token = issue_acceptance_token(candidate.id)
    assert get_public_offer_context(token)["notice_period_days"] == 48
    assert accept_offer(token, signer_name="Test Hire")["notice_period_days"] == 48
    assert generate_offer_letter_pdf(candidate.id).read(4) == b"%PDF"
    assert build_offer_letter_payload(candidate.id)["offer"]["notice_period_days"] == 48
    payload = candidate_signup_payload(candidate.id)["signup"]
    assert payload["notice_locked"] and payload["notice_period_days"] == 48
    data = {"candidate_id": candidate.id}
    assert signup_notice(data, "Delhi", 1) == (48, "offer")
    with pytest.raises(ValueError):
        signup_notice(dict(data, notice_period_days=42), "Delhi", 1)
    with pytest.raises(ValueError):
        signup_notice(data, "Delhi", 2)
    with pytest.raises(ValueError):
        create_or_update_offer(candidate.id, {"notice_period_days": 30})


def test_new_resignation_keeps_notice_for_reminders(app, monkeypatch):
    from website.leave_attendence import _create_separation_request, _serialize_notice
    from website.commands.offboarding_reminders import _lwd_targets_for_offset
    from website.notice_settings import change_employee_notice

    employee = db.session.get(Admin, 2)
    employee.notice_period_days = 43
    Resignation.query.filter_by(admin_id=2).one().status = "Revoked"
    db.session.commit()
    monkeypatch.setattr("website.leave_attendence._resolve_admin_from_jwt", lambda: employee)
    monkeypatch.setattr("website.leave_attendence.send_resignation_email", lambda *args: (True, ""))
    with app.test_request_context():
        stale, code = _create_separation_request({"reason": "Moving abroad", "expected_notice_days": 90})
        assert code == 409 and stale.json["notice"]["notice_period_days"] == 43
        response, code = _create_separation_request({"reason": "Moving abroad", "notice_period_days": 1,
                                                     "expected_notice_days": 43})
    assert code == 201
    resignation = db.session.get(Resignation, response.json["resignation_id"])
    assert response.json["notice"]["notice_period_days"] == 43
    assert response.json["notice"]["notice_end_date"] == (resignation.resignation_date + timedelta(days=43)).isoformat()
    assert resignation.notice_period_days == 43
    resignation.status = "Approved"
    change_employee_notice(employee, 30, "hr@one.com")
    db.session.commit()
    end = resignation.resignation_date + timedelta(days=43)
    assert _serialize_notice(resignation)["notice_end_date"] == end.isoformat()
    assert _serialize_notice(None, employee)["notice_period_days"] == 30
    targets = _lwd_targets_for_offset(end - timedelta(days=7), 7, tenant_id=1)
    assert any(row["admin_id"] == 2 for row in targets)


def test_notice_additive_schema_upgrade(app):
    from sqlalchemy import text
    from website.schema_align import align_schema

    # Simulate the old schema only in this fixture's isolated SQLite database.
    assert str(db.engine.url) == "sqlite:///:memory:"
    db.session.remove()
    with db.engine.begin() as conn:
        for table in ("admins", "candidate_offers", "resignations"):
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN notice_period_days"))
    upgrade = align_schema(db, load_modules=False)
    assert set(upgrade["added_columns"]) >= {
        "admins.notice_period_days", "candidate_offers.notice_period_days", "resignations.notice_period_days"}
    assert db.session.get(Admin, 2).notice_period_days is None
    assert db.session.get(Admin, 2).first_name == "Alpha Dev"
    assert not align_schema(db, load_modules=False)["added_columns"]


def test_manual_notice_when_policy_unavailable(monkeypatch):
    from website import notice_settings

    def unavailable(*args):
        raise RuntimeError("Notice policy unavailable")

    monkeypatch.setattr(notice_settings, "hiring_policy", unavailable)
    manual = {"notice_source": "custom", "notice_period_days": 47}
    assert notice_settings.signup_notice(manual, "Delhi", 1) == (47, "custom")
    for invalid in (0, 366, 1.5, None, True):
        with pytest.raises(ValueError):
            notice_settings.signup_notice(dict(manual, notice_period_days=invalid), "Delhi", 1)
    with pytest.raises(RuntimeError):
        notice_settings.signup_notice({}, "Delhi", 1)
