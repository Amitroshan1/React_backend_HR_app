import io
import pkgutil
import importlib
from unittest.mock import patch

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin
from website.models.deployed_customer import DeployedCustomer
from website.models.notification import Notification
from website.models.tenant import Tenant
from website.models.tenant_kyb import TenantKybInvite, TenantKybProfile
from website.tenant_context import register_tenant_guards
from website.commands.kyb_identity import make_gstin
from website.tenant_kyb_service import _hash_token


@pytest.fixture()
def app(tmp_path, monkeypatch):
    from website.Admin import admin_bp
    from website import tenant_kyb
    from website.tenant_kyb import tenant_kyb_bp

    monkeypatch.setattr(tenant_kyb, "_RATE", tenant_kyb.defaultdict(list))
    flask_app = Flask("tenant_kyb")
    flask_app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-tenant-kyb-secret-key-32bytes",
        SHOW_DEPLOYMENT_GUIDE=True,
        PLATFORM_SUPER_ADMIN_IDS="1",
        TESTING=True,
        BASE_URL="https://hr.example.test",
        UPLOADS_ROOT=str(tmp_path),
    )
    db.init_app(flask_app)
    jwt = JWTManager(flask_app)
    register_tenant_guards(flask_app, jwt)
    flask_app.register_blueprint(admin_bp, url_prefix="/api/admin")
    flask_app.register_blueprint(tenant_kyb_bp, url_prefix="/api/public/company-kyb")
    with flask_app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="Platform", slug="default", plan="enterprise", status="active"))
        db.session.add(Admin(id=1, email="owner@platform.com", emp_id="P1", emp_type="Super Admin", tenant_id=1))
        db.session.commit()
        yield flask_app
        db.session.remove()
        db.drop_all()


def _auth(app, admin_id=1, tenant_id=1, emp_type="Super Admin", email="owner@platform.com"):
    with app.app_context():
        token = create_access_token(
            identity=str(admin_id),
            additional_claims={"email": email, "emp_type": emp_type, "tenant_id": tenant_id},
        )
    return {"Authorization": f"Bearer {token}"}


def _pdf():
    return io.BytesIO(b"%PDF-1.4 test file content")


def test_register_without_kyb_stays_active(app):
    client = app.test_client()
    res = client.post(
        "/api/admin/customers",
        json={"company_name": "Plain Co", "plan": "basic", "admin_email": "a@plain.com"},
        headers=_auth(app),
    )
    assert res.status_code == 201, res.get_json()
    body = res.get_json()
    assert body["tenant"]["status"] == "active"
    assert body["tenant"]["kyc_status"] == "not_required"


def test_register_send_kyb_invite(app):
    client = app.test_client()
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        res = client.post(
            "/api/admin/customers",
            json={
                "company_name": "Kyb Co",
                "plan": "essential",
                "admin_email": "admin@kyb.com",
                "send_kyb_invite": True,
                "kyb_email": "ops@kyb.com",
            },
            headers=_auth(app),
        )
    assert res.status_code == 201, res.get_json()
    body = res.get_json()
    assert body["tenant"]["status"] == "provisioning"
    assert body["tenant"]["kyc_status"] == "invite_sent"
    assert body["kyb"]["email"] == "ops@kyb.com"
    assert "company-kyb?t=" in body["kyb"]["invite_url"]


def test_register_kyb_defaults_to_admin_email(app):
    client = app.test_client()
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        res = client.post(
            "/api/admin/customers",
            json={
                "company_name": "Same Inbox Co",
                "plan": "essential",
                "admin_email": "lead@same.com",
                "send_kyb_invite": True,
            },
            headers=_auth(app),
        )
    assert res.status_code == 201, res.get_json()
    body = res.get_json()
    assert body["kyb"]["email"] == "lead@same.com"
    assert body["customer"]["contact_email"] == "lead@same.com"
    assert body["tenant"]["contact_email"] == "lead@same.com"
    raw = body["kyb"]["invite_url"].split("t=", 1)[1]
    with app.app_context():
        row = TenantKybInvite.query.filter_by(tenant_id=body["tenant"]["id"]).one()
        assert row.token_hash == _hash_token(raw)
        assert raw not in (row.token_hash or "")


@pytest.mark.parametrize(("country", "currency"), [("Uganda", "UGX"), ("USA", "USD")])
def test_local_pricing_verification_and_link_recovery(app, country, currency):
    client = app.test_client()
    operator = _auth(app)
    catalog_url = "/api/admin/subscription-catalog"
    catalog = client.get(catalog_url, headers=operator).json["catalog"]
    for plan in ("basic", "essential"):
        catalog["plans"][plan]["prices"] = {"INR": "1200", "UGX": "50000", "USD": "20"}
    assert client.put(catalog_url, headers=operator, json=catalog).status_code == 200
    public = "/api/public/company-kyb"
    with patch("website.email.send_company_kyb_invite_email", return_value=(False, "mail unavailable")) as mail:
        response = client.post("/api/admin/customers", headers=operator, json={
            "company_name": "Local Company",
            "country": country,
            "plan": "basic",
            "catalog_version": 1,
            "admin_email": "admin@example.test",
            "kyb_email": "verification@example.test",
            "send_kyb_invite": True,
        })
        assert response.status_code == 201, response.json
        assert response.json["customer"]["subscription"]["currency"] == currency
        assert response.json["customer"]["subscription"]["trial_ends_at"] is None
        company = f"/api/admin/customers/{response.json['customer']['id']}"
        token = response.json["kyb"]["invite_url"].split("t=")[-1]
        context = client.get(public, query_string={"t": token})
        assert context.status_code == 200
        assert context.json["country_locked"] is True
        changed_country = client.put(f"{public}/profile", json={"token": token, "country": "India"})
        assert changed_country.status_code == 409
        saved = client.put(f"{public}/profile", json={
            "token": token, "country": country, "legal_name": "Local Company", "entity_type": "pvt_ltd",
            "signatory_name": "Test Representative", "signatory_email": "representative@example.test",
        })
        assert saved.status_code == 200, saved.json
        uploaded = client.post(f"{public}/documents", data={
            "token": token, "doc_type": "coi", "file": (_pdf(), "registration.pdf"),
        })
        assert uploaded.status_code == 200, uploaded.json
        recovered = client.post(f"{company}/kyb-invite", headers=operator)
        assert recovered.status_code == 200, recovered.json
        assert recovered.json["kyb"]["email"] == "verification@example.test"
        assert not recovered.json["kyb"]["email_sent"]
        assert mail.call_args.kwargs["to_email"] == "verification@example.test"
        new_token = recovered.json["kyb"]["invite_url"].split("t=")[-1]
        assert client.get(public, query_string={"t": token}).status_code == 404
        context = client.get(public, query_string={"t": new_token})
        assert [doc["doc_type"] for doc in context.json["documents"]] == ["coi"]
        assert client.post(f"{public}/submit", json={"token": new_token}).status_code == 400
        uploaded = client.post(f"{public}/documents", data={
            "token": new_token, "doc_type": "authorization", "file": (_pdf(), "authorization.pdf"),
        })
        assert uploaded.status_code == 200, uploaded.json
    with patch("website.email.send_company_kyb_submitted_ops_email", return_value=(True, "")):
        submitted = client.post(f"{public}/submit", json={"token": new_token})
    assert submitted.status_code == 200, submitted.json
    review = client.get(f"{company}/kyb", headers=operator)
    assert review.json["auto_check"]["review_mode"] == "local_documents"
    approved = client.post(f"{company}/kyb/approve", headers=operator)
    assert approved.status_code == 200, approved.json
    assert approved.json["subscription"]["state"] == "trial"
    assert approved.json["subscription"]["currency"] == currency


def test_public_bad_token(app):
    client = app.test_client()
    res = client.get("/api/public/company-kyb?t=nope")
    assert res.status_code == 404
    assert "invalid" in res.get_json()["message"].lower()


def test_public_draft_upload_submit_and_duplicate_gstin(app):
    client = app.test_client()
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        created = client.post(
            "/api/admin/customers",
            json={
                "company_name": "First Ltd",
                "plan": "basic",
                "admin_email": "a@first.com",
                "send_kyb_invite": True,
                "kyb_email": "ops@first.com",
            },
            headers=_auth(app),
        ).get_json()
    token = created["kyb"]["invite_url"].split("t=", 1)[1]
    profile = {
        "token": token,
        "company_name": "First Ltd",
        "contact_email": "ops@first.com",
        "country": "India",
        "legal_name": "First Private Limited",
        "entity_type": "pvt_ltd",
        "cin": "U12345MH2014PTC123456",
        "gstin": make_gstin(27, "AABCU9603R"),
        "pan": "AABCU9603R",
        "signatory_name": "Asha",
        "signatory_email": "asha@first.com",
    }
    put = client.put("/api/public/company-kyb/profile", json=profile)
    assert put.status_code == 200, put.get_json()
    for doc_type in ("coi", "company_pan", "authorization", "gst_cert"):
        up = client.post(
            "/api/public/company-kyb/documents",
            data={"token": token, "doc_type": doc_type, "file": (_pdf(), f"{doc_type}.pdf")},
            content_type="multipart/form-data",
        )
        assert up.status_code == 200, up.get_json()
    documents = up.get_json()["documents"]
    gst = next(doc for doc in documents if doc["doc_type"] == "gst_cert")
    removed = client.delete(f"/api/public/company-kyb/documents/{gst['id']}", json={"token": token})
    assert removed.status_code == 200
    remaining = {doc["id"] for doc in documents} - {gst["id"]}
    refreshed = client.get("/api/public/company-kyb", query_string={"t": token}).get_json()
    assert {doc["id"] for doc in refreshed["documents"]} == remaining
    replacement = client.post(
        "/api/public/company-kyb/documents",
        data={"token": token, "doc_type": "gst_cert", "file": (_pdf(), "replacement.pdf")},
    )
    assert replacement.status_code == 200
    with patch("website.email.send_company_kyb_submitted_ops_email", return_value=(True, "ok")):
        sub = client.post("/api/public/company-kyb/submit", json={"token": token})
    assert sub.status_code == 200, sub.get_json()
    assert sub.get_json()["already_submitted"] is True
    twice = client.post("/api/public/company-kyb/submit", json={"token": token})
    assert twice.status_code == 409

    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        second = client.post(
            "/api/admin/customers",
            json={
                "company_name": "Copycat Ltd",
                "plan": "basic",
                "admin_email": "a@copy.com",
                "send_kyb_invite": True,
                "kyb_email": "ops@copy.com",
            },
            headers=_auth(app),
        ).get_json()
    token2 = second["kyb"]["invite_url"].split("t=", 1)[1]
    dup = client.put(
        "/api/public/company-kyb/profile",
        json={**profile, "token": token2, "legal_name": "Copycat"},
    )
    assert dup.status_code == 409


def test_provisioning_customer_jwt_blocked(app):
    client = app.test_client()
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        created = client.post(
            "/api/admin/customers",
            json={
                "company_name": "Wait Ltd",
                "plan": "basic",
                "admin_email": "boss@wait.com",
                "send_kyb_invite": True,
                "kyb_email": "ops@wait.com",
            },
            headers=_auth(app),
        ).get_json()
    tenant_id = created["tenant"]["id"]
    admin_id = created["tenant_admin"]["id"]
    headers = _auth(app, admin_id=admin_id, tenant_id=tenant_id, emp_type="Admin", email="boss@wait.com")
    blocked = client.get("/api/admin/customers", headers=headers)
    assert blocked.status_code in (401, 403)


def test_statutory_gate_respects_kyc_status(app):
    from website.kyb_gates import tenant_kyb_allows_statutory

    with app.app_context():
        assert tenant_kyb_allows_statutory(1) is True
        pending = Tenant(
            name="Pending Co", slug="pending_co", plan="basic", status="provisioning", kyc_status="submitted"
        )
        skipped = Tenant(
            name="Skip Co", slug="skip_co", plan="basic", status="active", kyc_status="skipped"
        )
        db.session.add_all([pending, skipped])
        db.session.commit()
        assert tenant_kyb_allows_statutory(pending.id) is False
        assert tenant_kyb_allows_statutory(skipped.id) is True
        pending.kyc_status = "verified"
        db.session.commit()
        assert tenant_kyb_allows_statutory(pending.id) is True


def test_exe_upload_rejected(app):
    client = app.test_client()
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        created = client.post(
            "/api/admin/customers",
            json={
                "company_name": "Safe Ltd",
                "plan": "basic",
                "admin_email": "a@safe.com",
                "send_kyb_invite": True,
                "kyb_email": "ops@safe.com",
            },
            headers=_auth(app),
        ).get_json()
    token = created["kyb"]["invite_url"].split("t=", 1)[1]
    up = client.post(
        "/api/public/company-kyb/documents",
        data={"token": token, "doc_type": "coi", "file": (io.BytesIO(b"MZ executable"), "x.exe")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 400


def _submit_full_pack(client, *, name, gstin=None):
    gstin = gstin or make_gstin(27, "AABCU9603R")
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "ok")):
        created = client.post(
            "/api/admin/customers",
            json={
                "company_name": name,
                "plan": "basic",
                "admin_email": f"admin@{name.replace(' ', '').lower()}.com",
                "send_kyb_invite": True,
                "kyb_email": f"ops@{name.replace(' ', '').lower()}.com",
            },
            headers=_auth(client.application),
        ).get_json()
    token = created["kyb"]["invite_url"].split("t=", 1)[1]
    pan = gstin[2:12]
    client.put("/api/public/company-kyb/profile", json={
        "token": token,
        "company_name": name,
        "contact_email": f"ops@{name.replace(' ', '').lower()}.com",
        "country": "India",
        "legal_name": name,
        "entity_type": "pvt_ltd",
        "cin": "U12345MH2014PTC123456",
        "gstin": gstin,
        "pan": pan,
        "signatory_name": "Patel",
        "signatory_email": "patel@co.com",
    })
    for doc_type in ("coi", "company_pan", "authorization", "gst_cert"):
        client.post(
            "/api/public/company-kyb/documents",
            data={"token": token, "doc_type": doc_type, "file": (_pdf(), f"{doc_type}.pdf")},
            content_type="multipart/form-data",
        )
    with patch("website.email.send_company_kyb_submitted_ops_email", return_value=(True, "ok")):
        sub = client.post("/api/public/company-kyb/submit", json={"token": token})
    assert sub.status_code == 200, sub.get_json()
    return created, token


def test_kyb_notify_approve_and_block_manual_activate(app):
    client = app.test_client()
    created, token = _submit_full_pack(client, name="Review Ltd")
    cid = created["customer"]["id"]
    with app.app_context():
        notes = Notification.query.filter_by(notif_type="tenant_kyb", recipient_admin_id=1).all()
        assert notes
    listed = client.get("/api/admin/customers", headers=_auth(app)).get_json()
    row = next(c for c in listed["customers"] if c["id"] == cid)
    assert row["kyc_status"] == "submitted"
    assert row["kyb_has_pack"] is True
    assert row.get("kyb_submitted_at")
    blocked = client.patch(
        f"/api/admin/customers/{cid}",
        json={"status": "active"},
        headers=_auth(app),
    )
    assert blocked.status_code == 409
    ok = client.post(f"/api/admin/customers/{cid}/kyb/approve", json={}, headers=_auth(app))
    assert ok.status_code == 200, ok.get_json()
    assert ok.get_json()["tenant"]["status"] == "active"
    assert ok.get_json()["tenant"]["kyc_status"] == "verified"
    admin_id = created["tenant_admin"]["id"]
    tenant_id = created["tenant"]["id"]
    live = client.get(
        "/api/admin/customers",
        headers=_auth(app, admin_id=admin_id, tenant_id=tenant_id, emp_type="Admin", email="admin@reviewltd.com"),
    )
    assert live.status_code == 403
    again = client.post(f"/api/admin/customers/{cid}/kyb/approve", json={}, headers=_auth(app))
    assert again.status_code == 200


def test_kyb_request_changes_rotates_token(app):
    client = app.test_client()
    created, old_token = _submit_full_pack(client, name="Fixme Ltd", gstin=make_gstin(19, "AABCT1234A"))
    cid = created["customer"]["id"]
    with patch("website.email.send_company_kyb_changes_email", return_value=(True, "ok")):
        res = client.post(
            f"/api/admin/customers/{cid}/kyb/request-changes",
            json={"note": "GST certificate is blurry, please re-upload."},
            headers=_auth(app),
        )
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["tenant"]["kyc_status"] == "needs_fix"
    stale = client.get(f"/api/public/company-kyb?t={old_token}")
    assert stale.status_code == 404
    new_url = res.get_json()["invite_url"]
    fresh = client.get(f"/api/public/company-kyb?t={new_url.split('t=', 1)[1]}")
    assert fresh.status_code == 200
    assert "blurry" in (fresh.get_json().get("review_note") or "")
