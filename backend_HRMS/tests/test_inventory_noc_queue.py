"""Inventory NOC queue is separate from IT NOC and usable by Inventory staff."""
import importlib
import pkgutil
from datetime import date, timedelta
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
from website.models.seperation import NocDepartmentRequest, Resignation  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402


@pytest.fixture()
def app():
    from website.it import it_bp

    app = Flask("inventory_noc_queue")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="inventory-noc-queue-secret-key-32b!",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(it_bp, url_prefix="/api/it")
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        db.session.add(Admin(
            id=1, tenant_id=1, email="it@one.com", emp_id="IT1", first_name="Isha",
            emp_type="IT", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=2, tenant_id=1, email="inv@one.com", emp_id="IU1", first_name="Iu",
            emp_type="Inventory", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=3, tenant_id=1, email="emp@one.com", emp_id="E1", first_name="Eve",
            emp_type="Engineering", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        lwd = date.today() + timedelta(days=10)
        db.session.add(Resignation(
            id=40, admin_id=3, resignation_date=lwd,
            reason="Moving city for family reasons and career.", status="Approved",
        ))
        db.session.add(NocDepartmentRequest(
            id=501, admin_id=3, resignation_id=40, department_key="IT",
            noc_date=lwd, status="Pending",
        ))
        db.session.add(NocDepartmentRequest(
            id=502, admin_id=3, resignation_id=40, department_key="INVENTORY",
            noc_date=lwd, status="Pending",
        ))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _headers(app, identity, email, emp_type):
    with app.app_context():
        token = create_access_token(
            identity=str(identity),
            additional_claims={"email": email, "emp_type": emp_type, "tenant_id": 1},
        )
    return {"Authorization": f"Bearer {token}"}


def test_inventory_user_sees_inventory_noc_not_it_noc(app):
    client = app.test_client()
    inv = _headers(app, 2, "inv@one.com", "Inventory")
    with patch("website.plan_features.has_feature", return_value=True):
        listed = client.get("/api/it/inventory/noc-requests?status=Pending", headers=inv)
        it_queue = client.get("/api/it/noc-requests?status=Pending", headers=inv)
    body = listed.get_json() or {}
    assert listed.status_code == 200, body
    ids = [row["id"] for row in (body.get("requests") or [])]
    assert ids == [502]
    assert it_queue.status_code == 403


def test_it_user_sees_it_noc_not_inventory_noc(app):
    client = app.test_client()
    it = _headers(app, 1, "it@one.com", "IT")
    with patch("website.plan_features.has_feature", return_value=True):
        it_queue = client.get("/api/it/noc-requests?status=Pending", headers=it)
        inv_queue = client.get("/api/it/inventory/noc-requests?status=Pending", headers=it)
    body = it_queue.get_json() or {}
    assert it_queue.status_code == 200, body
    ids = [row["id"] for row in (body.get("requests") or [])]
    assert ids == [501]
    assert inv_queue.status_code == 403
