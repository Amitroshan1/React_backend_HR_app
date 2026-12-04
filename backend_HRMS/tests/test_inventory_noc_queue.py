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
    from website.leave_attendence import leave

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
    app.register_blueprint(leave, url_prefix="/api/leave")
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
        db.session.add(Admin(
            id=4, tenant_id=1, email="admin@one.com", emp_id="ADM1", first_name="Amar",
            emp_type="Admin", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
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


def test_exit_noc_submission_updates_it_and_company_admin_queues(app, monkeypatch):
    # Begin with Inventory clearance only, plus another company's pending IT request.
    db.session.delete(db.session.get(NocDepartmentRequest, 501))
    db.session.add(Tenant(id=2, name="Two", slug="two", plan="enterprise", status="active"))
    db.session.add(Admin(
        id=5, tenant_id=2, email="emp@two.com", emp_id="E1", first_name="Other company",
        emp_type="Engineering", circle="NHQ", is_active=True, is_exited=False,
    ))
    lwd = date.today() + timedelta(days=14)
    db.session.add(Resignation(
        id=41, admin_id=5, resignation_date=lwd,
        reason="Moving city for family reasons.", status="Pending",
    ))
    db.session.add(NocDepartmentRequest(
        id=503, admin_id=5, resignation_id=41, department_key="IT",
        noc_date=lwd, status="Pending",
    ))
    db.session.commit()
    monkeypatch.setattr(
        "website.leave_attendence._noc_application_department_emails", lambda *_: ("IT Department", []),
    )
    client = app.test_client()
    employee = _headers(app, 3, "emp@one.com", "Engineering")
    it = _headers(app, 1, "it@one.com", "IT")
    admin = _headers(app, 4, "admin@one.com", "Admin")
    for headers in (it, admin):
        initial = client.get("/api/it/summary", headers=headers).get_json()
        assert initial["summary"]["pending_noc"] == 0

    for request_keys in (["IT", "Information Technology"], ["IT"]):
        response = client.post("/api/leave/noc-applications", headers=employee, json={
            "request_type": "exit_no_dues", "department_keys": request_keys,
            "details": "Please issue IT clearance for my separation.",
        })
        assert response.status_code == 201, response.get_json()
        assert response.get_json()["departments"] == ["IT"]

    for headers, can_manage in ((it, True), (admin, False)):
        response = client.get("/api/it/noc-requests?status=All", headers=headers)
        assert response.status_code == 200, response.get_json()
        request, = response.get_json()["requests"]
        assert request["employee_name"] == "Eve"
        assert request["department_key"] == "IT"
        assert request["status"] == "Pending"
        assert request["can_manage_document"] is can_manage
        response = client.get("/api/it/summary", headers=headers)
        assert response.get_json()["summary"]["pending_noc"] == 1

    assert client.post(f"/api/it/noc-requests/{request['id']}/upload", headers=admin).status_code == 403


def test_it_clearance_counts_normalize_pending_and_drop_after_upload(app, monkeypatch, tmp_path):
    from io import BytesIO

    row = db.session.get(NocDepartmentRequest, 501)
    row.status = "pending"
    db.session.commit()
    monkeypatch.setattr(
        "website.upload_tenancy.tenant_upload_path",
        lambda _, path, tenant: (str(tmp_path / "noc.pdf"), path),
    )
    client = app.test_client()
    it = _headers(app, 1, "it@one.com", "IT")
    assert client.get("/api/it/summary", headers=it).get_json()["summary"]["pending_noc"] == 1
    result = client.post("/api/it/noc-requests/501/upload", headers=it, data={
        "file": (BytesIO(b"%PDF-1.4"), "noc.pdf"),
    })
    assert result.status_code == 200, result.get_json()
    assert (tmp_path / "noc.pdf").exists()
    assert client.get("/api/it/summary", headers=it).get_json()["summary"]["pending_noc"] == 0
    request, = client.get("/api/it/noc-requests?status=All", headers=it).get_json()["requests"]
    assert request["status"] == "Uploaded"
