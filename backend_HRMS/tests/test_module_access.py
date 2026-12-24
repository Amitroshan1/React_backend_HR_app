"""Company Admin module access across the actual panel blueprints."""
import importlib
import pkgutil
from datetime import date

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token, verify_jwt_in_request
from werkzeug.exceptions import Forbidden

from website import db, models as models_pkg
from website.models.Admin_models import Admin
from website.models.company_setting import EmployeeModuleAccess, EmployeeModuleAccessAudit
from website.models.ctc_change_request import CTCChangeRequest
from website.models.inventory_purchase_request import InventoryPurchaseRequest
from website.models.news_feed import PaySlip
from website.models.tenant import Tenant
from website.tenant_context import register_tenant_guards


@pytest.fixture()
def app(tmp_path):
    from website.Accounts import Accounts
    from website.Admin import admin_bp
    from website.Human_resource import hr
    from website.auth import auth
    from website.files import files_bp
    from website.finance import finance_bp
    from website.it import it_bp
    from website.inventory_purchase import purchase_bp

    for module in pkgutil.iter_modules(models_pkg.__path__):
        if module.name != "confirmation_request":
            importlib.import_module(f"website.models.{module.name}")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite:///:memory:", TESTING=True,
                      JWT_SECRET_KEY="module-access-example-test-secret-key", UPLOADS_ROOT=str(tmp_path))
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    for blueprint, url in ((Accounts, "accounts"), (admin_bp, "admin"), (hr, "HumanResource"),
                           (auth, "auth"), (finance_bp, "finance"), (it_bp, "it"), (files_bp, "files"),
                           (purchase_bp, "inventory-purchase")):
        app.register_blueprint(blueprint, url_prefix=f"/api/{url}")
    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, slug="default", name="Example One", plan="enterprise", status="active"),
            Tenant(id=2, slug="other", name="Example Two", plan="basic", status="active"),
        ])
        headers = {}
        for oid, tid, role in ((1, 1, "Admin"), (2, 1, "HR"), (3, 1, "Accounts"),
                               (4, 2, "Admin"), (5, 2, "Engineering"), (6, 1, "HR Admin"), (7, 1, "Finance")):
            email = f"person{oid}@example.test"
            db.session.add(Admin(id=oid, tenant_id=tid, emp_type=role, emp_id=f"EMP{oid}",
                                 email=email, first_name=f"Example {oid}", is_active=True,
                                 circle="NHQ", doj=date(2024, 1, 1)))
            token = create_access_token(identity=str(oid), additional_claims={
                "tenant_id": tid, "emp_type": role, "email": email,
            })
            headers[oid] = {"Authorization": f"Bearer {token}"}
        db.session.commit()
    yield app, headers, tmp_path
    with app.app_context():
        db.drop_all()


BASE = "/api/admin/module-access"
PANELS = {
    "hr": "/api/HumanResource/employees/active",
    "account": "/api/accounts/employee-type-count",
    "it": "/api/it/assets/screen",
    "inventory": "/api/it/inventory/items",
    "finance": "/api/finance/summary",
}


def _change(client, headers, employee, version, **changes):
    return client.put(f"{BASE}/{employee}", headers=headers, json={
        "version": version, "changes": {key: {"mode": value} for key, value in changes.items()},
    })


def test_multiple_modules_can_be_granted_and_revoked_with_the_same_login(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    worker = headers[2]
    assert client.get(PANELS["hr"], headers=worker).status_code == 200
    assert client.get(PANELS["it"], headers=worker).status_code == 403

    edit = _change(client, headers[1], 2, 0, account="view", it="view", inventory="manage", finance="view")
    assert edit.status_code == 200, edit.get_json()
    assert edit.get_json()["version"] == 1
    assert len(edit.get_json()["history"][0]["changes"]) == 4
    for name, path in PANELS.items():
        result = client.get(path, headers=worker)
        assert result.status_code == 200, (name, result.get_json())
    assert client.get("/api/auth/employee/module-access", headers=worker).get_json()["module_access"] == {
        **dict.fromkeys(PANELS, True), "admin": False,
    }

    assert client.post("/api/it/assignments/units", headers=worker, json={}).status_code == 403
    assert client.post("/api/finance/expense-claims/1/payout", headers=worker, json={}).status_code == 403
    assert client.put("/api/accounts/ctc-breakup", headers=worker, json={}).status_code == 403
    stock = client.post("/api/it/inventory/items", headers=worker, json={
        "name": "Test shelf bins", "category": "Stock", "inventory_category": "Office Assets", "initial_quantity": 2,
    })
    assert stock.status_code == 201, stock.get_json()

    edit = _change(client, headers[1], 2, 1, hr="blocked", it="blocked", account="default")
    assert edit.status_code == 200, edit.get_json()
    for module in ("hr", "it", "account"):
        assert client.get(PANELS[module], headers=worker).status_code == 403
    for module in ("inventory", "finance"):
        assert client.get(PANELS[module], headers=worker).status_code == 200
    assert client.post("/api/it/assignments/units", headers=worker, json={}).status_code == 403
    assert _change(client, headers[1], 2, 2, hr="default").status_code == 200
    assert client.get(PANELS["hr"], headers=worker).status_code == 200


def test_admin_panel_view_grant_is_tenant_scoped_and_cannot_delegate_access(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    worker = headers[5]
    dashboard = "/api/admin/dashboard"
    assert client.get(dashboard, headers=worker).status_code == 403
    grant = _change(client, headers[4], 5, 0, admin="view")
    assert grant.status_code == 200
    assert grant.get_json()["modules"]["admin"]["effective"] == "view"
    access = client.get("/api/auth/employee/module-access", headers=worker).get_json()
    assert access["module_access"]["admin"] is True
    assert access["admin_view_only"] is True
    result = client.get(dashboard, headers=worker).get_json()
    assert result["company_total_employees"] == 2
    assert result["can_manage_customers"] is False
    for path in ("/api/admin/leaves", "/api/admin/resignations"):
        assert client.get(path, headers=worker).status_code == 200
    for path in (BASE, "/api/admin/approval-settings", "/api/admin/customers", "/api/admin/employees"):
        assert client.get(path, headers=worker).status_code == 403
    assert _change(client, worker, 5, 1, admin="default").status_code == 403
    assert _change(client, headers[4], 5, 1, admin="default").status_code == 200
    assert client.get(dashboard, headers=worker).status_code == 403


def test_admin_manage_is_live_company_authority_without_platform_access(app):
    flask_app, headers, _ = app
    flask_app.config["SHOW_DEPLOYMENT_GUIDE"] = True
    client = flask_app.test_client()
    worker = headers[2]
    assert _change(client, headers[1], 2, 0, account="blocked", admin="manage").status_code == 200
    access = client.get("/api/auth/employee/module-access", headers=worker).get_json()
    assert access["company_admin_manage"] is True
    assert access["admin_view_only"] is False
    assert access["module_access"] == {**dict.fromkeys(PANELS, True), "admin": True}
    for path in (*PANELS.values(), "/api/admin/employees", "/api/admin/work-schedule", "/api/admin/approval-settings", BASE):
        response = client.get(path, headers=worker)
        assert response.status_code == 200, (path, response.get_json())
    approval_url = "/api/admin/approval-settings"
    assert client.put(approval_url, headers=worker, json={"settings": {"signup": False}}).status_code == 200
    assert client.get(approval_url, headers=headers[1]).json["settings"]["signup"] is False
    assert client.get("/api/admin/customers", headers=worker).status_code == 403
    assert _change(client, worker, 5, 0, hr="manage").status_code == 404
    assert _change(client, worker, 2, 1, admin="default").status_code == 400
    assert _change(client, worker, 3, 0, hr="view").status_code == 200

    assert _change(client, headers[1], 2, 1, admin="default").status_code == 200
    assert client.get("/api/admin/work-schedule", headers=worker).status_code == 403
    assert client.get(PANELS["account"], headers=worker).status_code == 403

    assert _change(client, headers[4], 5, 0, admin="manage").status_code == 200
    assert client.get("/api/admin/dashboard", headers=headers[5]).json["company_total_employees"] == 2
    assert client.get(PANELS["it"], headers=headers[5]).status_code == 403


def test_delegated_company_admin_preserves_native_admin_accounts(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    assert _change(client, headers[1], 2, 0, admin="manage").status_code == 200
    with flask_app.test_request_context(headers=headers[2]):
        verify_jwt_in_request()
        owner = db.session.get(Admin, 1)
        owner.first_name = "A different name"
        with pytest.raises(Forbidden):
            db.session.flush()
        db.session.rollback()
        assert db.session.get(Admin, 1).first_name == "Example 1"


def test_department_admin_can_be_limited_blocked_and_restored(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    path = "/api/admin/leaves"
    assert client.get(path, headers=headers[6]).status_code == 200
    assert _change(client, headers[1], 6, 0, admin="view").status_code == 200
    assert client.get(path, headers=headers[6]).status_code == 200
    assert client.get("/api/admin/employees", headers=headers[6]).status_code == 403
    assert _change(client, headers[1], 6, 1, admin="blocked").status_code == 200
    assert client.get(path, headers=headers[6]).status_code == 403
    assert _change(client, headers[1], 6, 2, admin="default").status_code == 200
    assert client.get(path, headers=headers[6]).status_code == 200


def test_access_management_is_company_scoped_and_atomic(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    people = client.get(f"{BASE}?q=EMP2", headers=headers[1]).get_json()["employees"]
    assert [person["id"] for person in people] == [2]
    assert client.get(BASE, headers=headers[6]).status_code == 403
    assert _change(client, headers[1], 1, 0, hr="blocked").status_code == 400
    assert _change(client, headers[1], 5, 0, hr="manage").status_code == 404
    assert _change(client, headers[4], 5, 0, hr="view", finance="manage").status_code == 400
    assert _change(client, headers[1], 2, 0, hr="blocked", it="invalid").status_code == 400
    with flask_app.app_context():
        assert EmployeeModuleAccess.query.count() == EmployeeModuleAccessAudit.query.count() == 0
    assert _change(client, headers[1], 2, 0, inventory="manage").status_code == 200
    assert _change(client, headers[1], 2, 0, it="manage").status_code == 409
    assert _change(client, headers[1], 3, 0, finance="manage").status_code == 200
    assert client.get(PANELS["finance"], headers=headers[3]).status_code == 200
    denied = client.post("/api/finance/payroll-batches/1/decide", headers=headers[3], json={"action": "approve"})
    assert denied.status_code == 403


def test_employee_search_requires_a_term_and_limits_tenant_matches(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    for query in ("", "?q=", "?q=%20%20", "?q=E", "?q=%25%25"):
        assert client.get(BASE + query, headers=headers[1]).get_json()["employees"] == []
    for query in ("example%202", "EMP2", "PERSON2%40example.test"):
        result = client.get(f"{BASE}?q={query}", headers=headers[1]).get_json()
        assert [employee["id"] for employee in result["employees"]] == [2]
        assert result["employees"][0]["email"] == "person2@example.test"
    assert client.get(f"{BASE}?q=EMP5", headers=headers[1]).get_json()["employees"] == []

    with flask_app.app_context():
        db.session.add_all(Admin(
            id=oid, tenant_id=1, first_name=f"Another Search Test {oid}", emp_type="Engineering",
            emp_id=f"EMP2{oid}", email=f"search{oid}@example.test",
        ) for oid in range(100, 130))
        db.session.commit()
    result = client.get(f"{BASE}?q=Search", headers=headers[1]).get_json()
    assert len(result["employees"]) == 20
    assert result["has_more"] is True
    exact = client.get(f"{BASE}?q=EMP2", headers=headers[1]).get_json()
    assert exact["has_more"] is True
    assert exact["employees"][0]["id"] == 2


def test_assigned_access_pages_and_restores_only_the_selected_module(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    endpoint = f"{BASE}/assigned"
    assert client.get(endpoint, headers=headers[6]).status_code == 403
    assert client.get(endpoint, headers=headers[1]).get_json()["assignments"] == []
    assert _change(client, headers[4], 5, 0, hr="view").status_code == 200
    assert _change(client, headers[1], 2, 0, hr="blocked", it="view").status_code == 200
    with flask_app.app_context():
        db.session.add(EmployeeModuleAccess(tenant_id=1, admin_id=3, version=3, overrides={}))
        db.session.add(EmployeeModuleAccess(tenant_id=1, admin_id=7, version=1, overrides={
            "hr": {"mode": "view", "expires_on": "2020-01-01"},
        }))
        db.session.add_all(Admin(
            id=oid, tenant_id=1, first_name=f"Assigned {oid}", emp_type="Engineering",
            emp_id=f"Assigned{oid}", email=f"assigned{oid}@example.test",
        ) for oid in range(100, 130))
        db.session.flush()
        db.session.add_all(EmployeeModuleAccess(tenant_id=1, admin_id=oid, version=1, overrides={
            "it": {"mode": "view", "expires_on": None},
        }) for oid in range(100, 130))
        db.session.commit()
    first_page = client.get(endpoint, headers=headers[1]).get_json()
    first_ids = [item["employee"]["id"] for item in first_page["assignments"]]
    assert first_ids == [2, 7, *range(100, 123)]
    item, expired, *_ = first_page["assignments"]
    assert item["version"] == 1
    assert set(item["modules"]) == {"hr", "it"}
    assert expired["modules"]["hr"]["expired"] is True
    assert first_page["next_after_id"] == 122
    next_page = client.get(f"{endpoint}?after_id=122", headers=headers[1]).get_json()
    assert [item["employee"]["id"] for item in next_page["assignments"]] == list(range(123, 130))
    assert next_page["next_after_id"] is None
    assert [item["employee"]["id"] for item in client.get(endpoint, headers=headers[4]).get_json()["assignments"]] == [5]

    restored = _change(client, headers[1], 2, item["version"], hr="default").get_json()
    assert restored["version"] == 2
    assert restored["modules"]["hr"]["effective"] == "role"
    assert client.get(PANELS["hr"], headers=headers[2]).status_code == 200
    assert _change(client, headers[1], 2, item["version"], it="default").status_code == 409
    current = client.get(endpoint, headers=headers[1]).get_json()["assignments"][0]
    assert set(current["modules"]) == {"it"}
    assert _change(client, headers[1], 2, current["version"], it="default").status_code == 200
    assert 2 not in [item["employee"]["id"] for item in client.get(endpoint, headers=headers[1]).get_json()["assignments"]]
    assert client.get(PANELS["it"], headers=headers[2]).status_code == 403


def test_issued_file_link_rechecks_permissions_after_revoke(app):
    from website.secure_file_service import build_signed_file_url

    flask_app, headers, root = app
    client = flask_app.test_client()
    relative = "tenants/1/payslips/example.pdf"
    path = root / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(b"%PDF-test")
    with flask_app.app_context():
        db.session.add(PaySlip(admin_id=2, month="November", year="2026", file_path=relative))
        db.session.commit()
        link = build_signed_file_url(relative)
    assert client.get(link).status_code == 401
    assert client.get(link, headers=headers[3]).status_code == 200
    assert _change(client, headers[1], 3, 0, account="blocked").status_code == 200
    assert client.get(link, headers=headers[3]).status_code == 403


def test_temporary_hr_grant_and_expiry_for_non_hr_employee(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    assert client.get(PANELS["hr"], headers=headers[5]).status_code == 403
    assert _change(client, headers[4], 5, 0, hr="manage").status_code == 200
    assert client.get(PANELS["hr"], headers=headers[5]).status_code == 200
    assert client.post("/api/HumanResource/reset-password", headers=headers[5], json={}).status_code == 403
    with flask_app.app_context():
        access = db.session.get(EmployeeModuleAccess, (2, 5))
        access.overrides = {"hr": {"mode": "manage", "expires_on": "2020-01-01"}}
        db.session.commit()
    assert client.get(PANELS["hr"], headers=headers[5]).status_code == 403


def test_inventory_grant_can_open_import_export_lists(app):
    from website.module_access import is_protected_operation

    flask_app, headers, _ = app
    client = flask_app.test_client()
    worker = headers[2]
    parcel_reads = (
        "/api/it/parcels/imports?page=1&per_page=50",
        "/api/it/parcels/exports?page=1&per_page=50",
        "/api/it/parcels/monthly-summary?year=2026",
        "/api/it/activity-log?scope=parcel",
    )

    with flask_app.test_request_context("/api/it/parcels/exports", method="GET"):
        assert is_protected_operation() is False
    with flask_app.test_request_context("/api/HumanResource/org-chart/export", method="GET"):
        assert is_protected_operation() is True
    with flask_app.test_request_context("/api/it/activity-log.xlsx?scope=parcel", method="GET"):
        assert is_protected_operation() is True

    assert _change(client, headers[1], 2, 0, inventory="view").status_code == 200
    for path in parcel_reads:
        result = client.get(path, headers=worker)
        assert result.status_code == 200, (path, result.get_json())
    denied_write = client.post(
        "/api/it/parcels/imports",
        headers=worker,
        json={"source": "Vendor", "assetName": "Dock", "count": 1},
    )
    assert denied_write.status_code == 403
    assert denied_write.get_json()["message"] == "Your Inventory access does not allow this action."
    assert client.get("/api/it/activity-log.xlsx?scope=parcel", headers=worker).status_code == 403
    assert client.post(
        "/api/it/parcels/exports",
        headers=worker,
        json={"destination": "Site B", "items": [{"id": 1}]},
    ).status_code == 403

    assert _change(client, headers[4], 5, 0, hr="view").status_code == 200
    assert client.get("/api/HumanResource/org-chart", headers=headers[5]).status_code == 200
    hr_export = client.get("/api/HumanResource/org-chart/export", headers=headers[5])
    assert hr_export.status_code == 403
    assert hr_export.get_json()["message"] == "Your HR access does not allow this action."

    assert _change(client, headers[1], 2, 1, inventory="manage").status_code == 200
    for path in parcel_reads:
        result = client.get(path, headers=worker)
        assert result.status_code == 200, (path, result.get_json())
    created = client.post(
        "/api/it/parcels/imports",
        headers=worker,
        json={"source": "Vendor", "assetName": "Dock", "count": 1, "received_by_name": "Example 2"},
    )
    assert created.status_code == 201, created.get_json()
    listed = client.get("/api/it/parcels/imports?page=1&per_page=50", headers=worker).get_json()
    assert any(row.get("assetName") == "Dock" for row in listed.get("imports") or [])
    export_guard = client.post(
        "/api/it/parcels/exports",
        headers=worker,
        json={"destination": "Site B", "items": []},
    )
    assert export_guard.status_code == 400, export_guard.get_json()
    assert client.get("/api/it/activity-log.xlsx?scope=parcel", headers=worker).status_code == 403


def test_finance_cannot_approve_own_work_after_receiving_extra_modules(app):
    flask_app, headers, _ = app
    client = flask_app.test_client()
    assert _change(client, headers[1], 7, 0, account="manage", inventory="manage").status_code == 200
    with flask_app.app_context():
        ctc = CTCChangeRequest(tenant_id=1, admin_id=2, kind="employee_ctc", status="pending_finance",
                               submitted_by_admin_id=7, payload={"basic_salary": 30000, "hra_pct": 40})
        purchase = InventoryPurchaseRequest(tenant_id=1, request_no="PR-EXAMPLE", title="Stock", justification="Test",
                                            requested_by_admin_id=7, status="pending_finance")
        db.session.add_all([ctc, purchase])
        db.session.flush()
        ctc_id, purchase_id = ctc.id, purchase.id
        db.session.commit()
    action = {"action": "approve"}
    ctc_result = client.post(f"/api/finance/ctc-approvals/{ctc_id}/decide", json=action, headers=headers[7])
    assert ctc_result.status_code == 400
    assert "you submitted" in ctc_result.get_json()["message"]
    purchase_result = client.post(f"/api/inventory-purchase/{purchase_id}/finance-action", json=action, headers=headers[7])
    assert purchase_result.status_code == 403
    with flask_app.app_context():
        assert db.session.get(CTCChangeRequest, ctc_id).status == "pending_finance"
        assert db.session.get(InventoryPurchaseRequest, purchase_id).status == "pending_finance"
