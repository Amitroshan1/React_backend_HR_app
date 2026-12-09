"""Platform Super Admin (tenant 1) vs company Admin plan gates and reserved role."""
import importlib
import pkgutil
from datetime import date
from unittest.mock import patch

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.plan_features import (  # noqa: E402
    can_access_accounts_panel,
    can_access_inventory_panel,
    can_access_it_panel,
    is_org_admin,
    is_platform_super_admin,
    reserved_platform_role_error,
)
from website.tenant_context import register_tenant_guards  # noqa: E402


@pytest.fixture()
def app():
    from website.Admin import admin_bp
    from website.Human_resource import hr
    from website.auth import auth
    from website.crm_api import crm_bp
    from website.it import it_bp

    app = Flask("platform_super_admin_gates")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="platform-super-admin-secret-key-32b!!",
        SHOW_DEPLOYMENT_GUIDE=True,
        PLATFORM_SUPER_ADMIN_IDS="1",
        TESTING=True,
        ZEPTO_SENDER_EMAIL="noreply@test.com",
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(hr, url_prefix="/api/HumanResource")
    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(crm_bp, url_prefix="/api/admin/crm")
    app.register_blueprint(it_bp, url_prefix="/api/it")
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="Owner", slug="default", plan="enterprise", status="active"))
        db.session.add(Tenant(id=2, name="Beta", slug="beta", plan="basic", status="active"))
        db.session.add(Tenant(id=3, name="Gamma", slug="gamma", plan="essential", status="active"))
        db.session.add(Admin(
            id=1, tenant_id=1, email="owner@one.com", emp_id="P1", first_name="Owner",
            emp_type="Super Admin", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=2, tenant_id=2, email="admin@beta.com", emp_id="B1", first_name="Beta Admin",
            emp_type="Admin", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=3, tenant_id=3, email="admin@gamma.com", emp_id="G1", first_name="Gamma Admin",
            emp_type="Admin", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(id=4, tenant_id=1, email="admin@one.com", emp_id="A1", emp_type="Admin"))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _headers(app, identity, email, emp_type, tenant_id):
    with app.app_context():
        token = create_access_token(
            identity=str(identity),
            additional_claims={"email": email, "emp_type": emp_type, "tenant_id": tenant_id},
        )
    return {"Authorization": f"Bearer {token}"}


def test_helpers_lock_super_admin_to_tenant_one():
    assert not is_platform_super_admin({"emp_type": "Super Admin", "tenant_id": 1})
    assert not is_platform_super_admin({"emp_type": "Super Admin", "tenant_id": 2})
    assert not is_platform_super_admin({"emp_type": "Admin", "tenant_id": 1})
    assert not is_platform_super_admin({"emp_type": "Admin", "tenant_id": 2})
    assert not is_platform_super_admin({"emp_type": "HR Admin", "tenant_id": 1})
    assert not is_platform_super_admin({"emp_type": "Admin"})
    assert is_org_admin({"emp_type": "Admin", "tenant_id": 2})
    assert not is_org_admin({"emp_type": "Super Admin", "tenant_id": 2})
    assert reserved_platform_role_error(2, "SuperAdmin")
    assert reserved_platform_role_error(1, "Super Admin")
    assert reserved_platform_role_error(2, "Platform Super Admin")


def test_basic_plan_admin_has_no_accounts_or_it(app):
    claims = {"emp_type": "Admin", "tenant_id": 2}
    with app.app_context():
        assert can_access_accounts_panel(claims) is False
        assert can_access_it_panel(claims) is False


def test_it_and_inventory_emp_types_are_separate(app):
    it_claims = {"emp_type": "IT", "tenant_id": 1}
    inv_claims = {"emp_type": "Inventory", "tenant_id": 1}
    with app.app_context():
        assert can_access_it_panel(it_claims) is True
        assert can_access_inventory_panel(it_claims) is False
        assert can_access_it_panel(inv_claims) is False
        assert can_access_inventory_panel(inv_claims) is True


def test_essential_plan_admin_has_accounts_not_it(app):
    claims = {"emp_type": "Admin", "tenant_id": 3}
    with app.app_context():
        assert can_access_accounts_panel(claims) is True
        assert can_access_it_panel(claims) is False


def test_company_cannot_create_super_admin_department(app):
    client = app.test_client()
    with patch("website.plan_features.can_access_hr_operations", return_value=True):
        res = client.post(
            "/api/HumanResource/master/department",
            json={"name": "Super Admin"},
            headers=_headers(app, 2, "admin@beta.com", "Admin", 2),
        )
    assert res.status_code == 400
    assert "reserved" in (res.get_json() or {}).get("message", "").lower()


def test_company_cannot_open_customers_or_crm(app):
    client = app.test_client()
    headers = _headers(app, 2, "admin@beta.com", "Admin", 2)
    assert client.get("/api/admin/customers", headers=headers).status_code == 403
    assert client.get("/api/admin/crm/deals", headers=headers).status_code == 403


@pytest.mark.parametrize("admin_id, emp_type, platform", [
    (1, "Super Admin", True),
    (1, "Admin", True),
    (1, "Engineering", True),
    (4, "Admin", False),
    (4, "Super Admin", False),
    (2, "Admin", False),
])
def test_login_uses_tenant_to_grant_platform_access(app, admin_id, emp_type, platform):
    from website.auth import _issue_login_token

    row = db.session.get(Admin, admin_id)
    row.emp_type = emp_type
    db.session.commit()
    payload = _issue_login_token(row)
    assert payload["is_platform_super_admin"] is platform
    assert payload["user"]["is_platform_super_admin"] is platform
    assert payload["user"]["id"] == admin_id
    assert payload["user"]["emp_type"] == emp_type
    headers = {"Authorization": f"Bearer {payload['token']}"}
    client = app.test_client()
    response = client.get("/api/admin/customers", headers=headers)
    assert response.status_code == (200 if platform else 403)
    assert client.get("/api/auth/employee/module-access", headers=headers).json["is_platform_super_admin"] is platform


def test_company_super_admin_label_grants_no_admin_access(app):
    from website.auth import _issue_login_token

    with app.app_context():
        row = db.session.get(Admin, 2)
        row.emp_type = "Super Admin"
        db.session.commit()
        payload = _issue_login_token(row)
        assert payload["success"] is True
        assert payload["is_platform_super_admin"] is False
        assert db.session.get(Admin, 2).emp_type == "Super Admin"
        headers = {"Authorization": f"Bearer {payload['token']}"}
        assert app.test_client().get("/api/admin/dashboard", headers=headers).status_code == 403


def test_platform_assignment_is_live_and_limited_to_active_tenant_one_accounts(app):
    client = app.test_client()
    owner = _headers(app, 1, "owner@one.com", "Super Admin", 1)
    admin = _headers(app, 4, "admin@one.com", "Admin", 1)
    assert client.get("/api/admin/customers", headers=owner).status_code == 200
    assert client.get("/api/admin/dashboard", headers=admin).status_code == 200
    assert client.get("/api/admin/customers", headers=admin).status_code == 403
    config = "/api/HumanResource/geo-analytics/config"
    assert client.get(config, headers=owner).json["can_manage"] is True
    assert client.get(config, headers=admin).json["can_manage"] is False
    assert client.put(config, headers=admin, json={}).status_code == 403
    assert client.get(f"{config}/history", headers=admin).status_code == 403

    app.config["PLATFORM_SUPER_ADMIN_IDS"] = "2"
    assert client.get("/api/admin/customers", headers=owner).status_code == 403
    assert client.get("/api/auth/employee/module-access", headers=owner).json["is_platform_super_admin"] is False
    other_company = _headers(app, 2, "admin@beta.com", "Admin", 2)
    assert client.get("/api/admin/customers", headers=other_company).status_code == 403

    app.config["PLATFORM_SUPER_ADMIN_IDS"] = "4"
    db.session.get(Admin, 4).is_active = False
    db.session.commit()
    assert client.get("/api/admin/customers", headers=admin).status_code == 403


def test_allowlist_file_changes_revoke_and_grant_access_without_relogin(app, tmp_path, monkeypatch):
    file = tmp_path / '.env'
    monkeypatch.delenv('PLATFORM_SUPER_ADMIN_IDS', raising=False)
    app.config.pop('PLATFORM_SUPER_ADMIN_IDS')
    app.config['PLATFORM_SUPER_ADMIN_ENV_FILE'] = file
    account = db.session.get(Admin, 1)
    account.emp_type = 'Human Resource'
    db.session.add(Admin(id=11, tenant_id=1, email='exited@one.com', emp_type='HR', is_exited=True))
    db.session.commit()

    client = app.test_client()
    dashboard = '/api/admin/dashboard'
    access = '/api/auth/employee/module-access'
    owner = _headers(app, 1, 'owner@one.com', 'Human Resource', 1)
    exited = _headers(app, 11, 'exited@one.com', 'HR', 1)
    other = _headers(app, 2, 'admin@beta.com', 'Admin', 2)

    file.write_text('PLATFORM_SUPER_ADMIN_IDS=1\n', encoding='utf-8')
    assert client.get(dashboard, headers=owner).status_code == 200
    assert client.get(access, headers=owner).json['is_platform_super_admin'] is True

    file.write_text('PLATFORM_SUPER_ADMIN_IDS=11,2,99\n', encoding='utf-8')
    flags = client.get(access, headers=owner).json
    assert flags['emp_type'] == 'Human Resource'
    assert flags['is_platform_super_admin'] is False
    assert flags['module_access']['admin'] is False
    assert flags['module_access']['hr'] is True
    assert client.get(dashboard, headers=owner).status_code == 403
    assert client.get('/api/admin/customers', headers=owner).status_code == 403
    assert client.get(dashboard, headers=exited).status_code == 403
    assert client.get('/api/admin/customers', headers=other).status_code == 403

    file.write_text('PLATFORM_SUPER_ADMIN_IDS=1\n', encoding='utf-8')
    assert client.get(dashboard, headers=owner).status_code == 200
    monkeypatch.setenv('PLATFORM_SUPER_ADMIN_IDS', '')
    assert client.get(dashboard, headers=owner).status_code == 403
    monkeypatch.delenv('PLATFORM_SUPER_ADMIN_IDS')
    file.unlink()
    assert client.get(dashboard, headers=owner).status_code == 403


def test_old_admin_token_obeys_the_current_role_and_separate_company_grants(app):
    from website.auth import _issue_login_token
    from website.models.company_setting import EmployeeModuleAccess

    admin = db.session.get(Admin, 4)
    old_token = _headers(app, 4, 'admin@one.com', 'Admin', 1)
    client = app.test_client()
    dashboard = '/api/admin/dashboard'
    assert client.get(dashboard, headers=old_token).status_code == 200
    admin.emp_type = 'Human Resource'
    db.session.commit()
    assert client.get(dashboard, headers=old_token).status_code == 403
    assert _issue_login_token(admin)['user']['module_access']['admin'] is False

    policy = EmployeeModuleAccess(tenant_id=1, admin_id=4, overrides={'admin': {'mode': 'view'}})
    db.session.add(policy)
    db.session.commit()
    assert _issue_login_token(admin)['user']['admin_view_only'] is True
    assert client.get(dashboard, headers=old_token).status_code == 200
    assert client.get('/api/admin/employees', headers=old_token).status_code == 403

    policy.overrides = {'admin': {'mode': 'manage'}}
    db.session.commit()
    assert _issue_login_token(admin)['user']['company_admin_manage'] is True
    assert client.get('/api/admin/employees', headers=old_token).status_code == 200
    assert client.get('/api/admin/customers', headers=old_token).status_code == 403
