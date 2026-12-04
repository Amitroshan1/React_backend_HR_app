"""Accounts submission, Finance publication, and effective-dated CTC history."""
import importlib
import pkgutil
from datetime import date

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db, money_vault
from website.models.Admin_models import Admin
from website.ctc_revision_service import resolve_ctc_snapshot_for_month
from website.models.ctc_change_request import CTCChangeRequest
from website.models.tenant import Tenant
from website.pii_crypto import decrypt_bytes
from website.tenant_context import register_tenant_guards


@pytest.fixture(params=[False, True], ids=["plaintext", "encrypted"])
def workflow(request, monkeypatch):
    from website.Accounts import Accounts
    from website.finance import finance_bp

    for module in pkgutil.iter_modules(models_pkg.__path__):
        if module.name != "confirmation_request":
            importlib.import_module(f"website.models.{module.name}")

    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        JWT_SECRET_KEY="ctc-revision-workflow-test-secret",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    app.register_blueprint(finance_bp, url_prefix="/api/finance")
    money_vault.register_money_vault_hooks(db)

    key = AESGCM.generate_key(bit_length=256)
    monkeypatch.setattr(money_vault, "kek_is_ready", lambda: request.param)
    monkeypatch.setattr(money_vault, "get_or_create_dek", lambda _tenant_id: key)
    monkeypatch.setattr("website.pii_crypto.tenant_crypto_revoked", lambda _tenant_id: False)
    monkeypatch.setattr(
        money_vault, "decrypt_with_tenant_deks",
        lambda _tenant_id, blob, aad: decrypt_bytes(key, blob, aad),
    )

    roles = {1: "Accounts", 2: "Finance", 3: "Engineering"}
    headers = {}
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        for admin_id, role in roles.items():
            email = f"{role.lower()}@example.test"
            db.session.add(Admin(
                id=admin_id, tenant_id=1, emp_id=f"EMP{admin_id}", email=email,
                first_name=role, emp_type=role, circle="NHQ", is_active=True,
                doj=date(2024, 1, 1),
            ))
            token = create_access_token(
                identity=str(admin_id),
                additional_claims={"email": email, "emp_type": role, "tenant_id": 1},
            )
            headers[role] = {"Authorization": f"Bearer {token}"}
        db.session.commit()
    yield app, headers["Accounts"], headers["Finance"]
    with app.app_context():
        db.drop_all()


def _revision(effective_from, basic_salary=30_000, special_allowance=5_000):
    return {
        "admin_id": 3,
        "effective_from": effective_from,
        "basic_salary": basic_salary,
        "dearness_allowance": 0,
        "hra_pct": 40,
        "special_allowance": special_allowance,
        "conveyance_allowance": 0,
        "medical_allowance": 0,
        "lta_allowance": 0,
        "variable_ctc_annual": 12_000,
        "revision_note": "Reviewed salary revision",
    }


def _stage(client, headers, revision):
    response = client.put("/api/accounts/ctc-breakup", json=revision, headers=headers)
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["applied"] is False
    assert body["pending_request"]["status"] == "pending_finance"
    assert body["pending_request"]["payload"]["gross_salary"] > 0
    return body["pending_request"]["id"]


def _approve(client, headers, request_id):
    return client.post(
        f"/api/finance/ctc-approvals/{request_id}/decide", json={"action": "approve"}, headers=headers,
    )


def _history(client, headers):
    response = client.get("/api/accounts/ctc-breakup/history/3", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["history"]


def test_finance_publishes_calculated_amounts_and_marks_latest_publication(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    for effective, basic, allowance in (
        ("2026-01-01", 30_000, 5_000),
        ("2026-03-01", 34_000, 3_000),
        ("2026-02-01", 32_000, 0),
    ):
        payload = _revision(effective, basic, allowance)
        payload.update(hra=0, gross_salary=0, net_salary=0, annual_ctc_computed=0)
        request_id = _stage(client, accounts, payload)
        assert all(item["effective_from"] != effective for item in _history(client, accounts))
        approved = _approve(client, finance, request_id)
        assert approved.status_code == 200, approved.get_json()
        assert approved.get_json()["request"]["status"] == "approved"
        latest = next(item for item in _history(client, accounts) if item["is_latest_published"])
        assert latest["effective_from"] == effective
        assert latest["note"] == payload["revision_note"]
        snapshot = latest["snapshot"]
        assert snapshot["basic_salary"] > 0
        assert snapshot["hra"] == pytest.approx(snapshot["basic_salary"] * 0.4, abs=0.01)
        assert snapshot["special_allowance"] == snapshot["other_allowance"] == allowance
        assert snapshot["gross_salary"] == pytest.approx(snapshot["basic_salary"] + snapshot["hra"] + allowance, abs=0.01)
        assert snapshot["total_ctc_annual"] == pytest.approx(snapshot["annual_ctc_computed"] + 12_000)
        live = client.get("/api/accounts/ctc-breakup/3", headers=accounts).get_json()["ctc_breakup"]
        assert live["gross_salary"] == snapshot["gross_salary"]

    history = _history(client, accounts)
    assert [item["effective_from"] for item in history] == ["2026-03-01", "2026-02-01", "2026-01-01"]
    assert [item["is_latest_published"] for item in history] == [False, True, False]
    duplicate = _approve(client, finance, request_id)
    assert duplicate.status_code == 400, duplicate.get_json()
    assert _history(client, accounts) == history
    with app.app_context():
        assert resolve_ctc_snapshot_for_month(3, 2026, 3)["effective_from"] == "2026-03-01"


def test_invalid_ctc_leaves_prior_salary_and_history_intact(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    approved = _approve(client, finance, _stage(client, accounts, _revision("2026-01-01")))
    assert approved.status_code == 200, approved.get_json()
    original = _history(client, accounts)

    for override in ({"basic_salary": 0}, {"basic_salary": -1}, {"basic_salary": "NaN"},
                     {"effective_from": "2026-02-30"}, {"hra_pct": 999}, {"variable_ctc_annual": 10**12}):
        response = client.put(
            "/api/accounts/ctc-breakup", json={**_revision("2026-02-01"), **override}, headers=accounts,
        )
        assert response.status_code == 400, response.get_json()

    with app.app_context():
        row = CTCChangeRequest(
            tenant_id=1, admin_id=3, kind="employee_ctc", status="pending_finance",
            payload=_revision("2026-02-01", basic_salary=0), effective_from=date(2026, 2, 1),
        )
        db.session.add(row)
        db.session.flush()
        request_id = row.id
        db.session.commit()
    invalid = _approve(client, finance, request_id)
    assert invalid.status_code == 400, invalid.get_json()
    assert "greater than zero" in invalid.get_json()["message"]
    with app.app_context():
        assert db.session.get(CTCChangeRequest, request_id).status == "pending_finance"
    assert _history(client, accounts) == original
    live = client.get("/api/accounts/ctc-breakup/3", headers=accounts).get_json()["ctc_breakup"]
    assert live["gross_salary"] == original[0]["snapshot"]["gross_salary"]


def test_immediate_publish_uses_same_validation_and_snapshot(workflow, monkeypatch):
    app, accounts, _finance = workflow
    monkeypatch.setattr("website.ctc_approval_service.approval_settings", lambda: {
        "require_finance_approve_ctc": False,
    })
    client = app.test_client()
    invalid = client.put("/api/accounts/ctc-breakup", json=_revision("2026-01-01", 0), headers=accounts)
    assert invalid.status_code == 400
    assert not _history(client, accounts)
    response = client.put("/api/accounts/ctc-breakup", json=_revision("2026-01-01"), headers=accounts)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["applied"] is True
    snapshot = _history(client, accounts)[0]["snapshot"]
    assert response.get_json()["ctc_breakup"]["gross_salary"] == snapshot["gross_salary"] > 0
