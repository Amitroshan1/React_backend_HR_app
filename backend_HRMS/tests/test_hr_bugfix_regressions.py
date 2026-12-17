"""Focused regressions for the HR bugfix batch (compensation, lifecycle, inbox)."""
from __future__ import annotations

import importlib
import pkgutil
from datetime import date, timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin  # noqa: E402
from website.models.salary_revision_request import SalaryRevisionRequest  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402

HR_TYPE = "Human Resource"
TODAY = date.today()
BASE = "/api/HumanResource"


@pytest.fixture()
def app():
    from website.Human_resource import hr

    app = Flask("tenancy_hr_bugfix")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-hr-bugfix-secret-key-32bytes",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(hr, url_prefix="/api/HumanResource")

    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"),
        ])
        common = dict(circle="NHQ", is_active=True, is_exited=False, doj=TODAY - timedelta(days=400))
        db.session.add_all([
            Admin(id=1, tenant_id=1, email="hr@one.com", emp_id="H1", first_name="One HR", emp_type=HR_TYPE, **common),
            Admin(
                id=2,
                tenant_id=1,
                email="emp@one.com",
                emp_id="E1",
                first_name="Alpha Dev",
                emp_type="Engineering",
                **common,
            ),
        ])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _hr(app, admin_id=1):
    with app.app_context():
        admin = db.session.get(Admin, admin_id)
        token = create_access_token(
            identity=str(admin.id),
            additional_claims={
                "email": admin.email,
                "emp_type": admin.emp_type or HR_TYPE,
                "tenant_id": admin.tenant_id,
            },
        )
    return {"Authorization": f"Bearer {token}"}


def test_lifecycle_new_hires_excludes_exited(app):
    client = app.test_client()
    with app.app_context():
        hire = db.session.get(Admin, 2)
        hire.doj = TODAY - timedelta(days=5)
        hire.is_exited = True
        hire.is_active = False
        db.session.commit()

    res = client.get(f"{BASE}/dashboard/lifecycle?kind=new_hires&days=30", headers=_hr(app, 1))
    assert res.status_code == 200
    body = res.get_json()
    assert body["success"] is True
    assert all(row.get("id") != 2 for row in body.get("employees") or [])


def test_hr_approve_stamps_and_clears_inbox(app):
    client = app.test_client()
    with app.app_context():
        row = SalaryRevisionRequest(
            admin_id=2,
            revision_type="increment",
            status="pending",
            proposed_annual_ctc=900000,
            effective_from=TODAY,
            notes="test",
        )
        db.session.add(row)
        db.session.commit()
        proposal_id = row.id

    headers = {**_hr(app, 1), "Content-Type": "application/json"}
    ok = client.post(
        f"{BASE}/compensation/proposals/{proposal_id}/approve",
        headers=headers,
        json={"notes": "forward"},
    )
    assert ok.status_code == 200, ok.get_json()
    assert ok.get_json()["proposal"]["hr_approved_at"]
    assert ok.get_json()["proposal"]["status"] == "pending"

    again = client.post(
        f"{BASE}/compensation/proposals/{proposal_id}/approve",
        headers=headers,
        json={"notes": "again"},
    )
    assert again.status_code == 400

    reject = client.post(
        f"{BASE}/compensation/proposals/{proposal_id}/reject",
        headers=headers,
        json={"notes": "too late"},
    )
    assert reject.status_code == 400

    inbox = client.get(f"{BASE}/inbox", headers=_hr(app, 1)).get_json()
    salary_ids = [i["ref_id"] for i in inbox.get("items") or [] if i.get("type") == "salary_revision"]
    assert proposal_id not in salary_ids
