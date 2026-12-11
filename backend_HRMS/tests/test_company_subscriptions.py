from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from test_platform_super_admin_and_plan_gates import _headers, app
from website import db
from website.Human_resource import _assessment_hash_token
from website.biometric.models import BiometricDevice, BiometricLog
from website.biometric.reprocess import reprocess_one_mapping_log
from website.biometric.routes import biometric_bp
from website.datetime_utils import isoformat_api, utc_now
from website.models.Admin_models import Admin
from website.models.assessment import AssessmentInvite
from website.models.subscription import CompanySubscription
from website.models.tenant import Tenant
from website.models.tenant_kyb import TenantKybInvite
from website.subscription_service import SubscriptionError
from website.tenant_jobs import job_tenant_ids
from website.tenant_kyb_service import KybError, _require_invite

CATALOG = "/api/admin/subscription-catalog"
CUSTOMERS = "/api/admin/customers"


def _platform(app):
    return _headers(app, 1, "owner@one.com", "Super Admin", 1)


def _publish(app):
    client = app.test_client()
    headers = _platform(app)
    catalog = client.get(CATALOG, headers=headers).json["catalog"]
    catalog["trial_seats"] = 1
    catalog["plans"]["basic"]["paid_seats"] = 2
    for plan in ("basic", "essential"):
        catalog["plans"][plan]["prices"] = {"USD": "20.25", "INR": "900", "UGX": "48000"}
    response = client.put(CATALOG, headers=headers, json=catalog)
    assert response.status_code == 200, response.json
    return response.json["catalog"]


def _register(app, **options):
    data = {
        "company_name": "Subscription client",
        "plan": "basic",
        "catalog_version": 1,
        "status": "active",
        "skip_kyb": True,
        "country": "Uganda",
        "admin_email": "first@subscription.example",
        **options,
    }
    return app.test_client().post(CUSTOMERS, headers=_platform(app), json=data)


def test_catalog_authorization_validation_and_price_snapshot(app):
    client = app.test_client()
    headers = _platform(app)
    customer_admin = _headers(app, 2, "admin@beta.com", "Admin", 2)
    assert client.get(CATALOG, headers=customer_admin).status_code == 403
    assert client.put(CATALOG, headers=customer_admin, json={}).status_code == 403
    assert _register(app).status_code == 409
    catalog = _publish(app)
    assert catalog["plans"]["basic"]["prices"]["INR"] == "900.00"
    assert _register(app, billing_currency="EUR").status_code == 400
    assert _register(app, plan="enterprise").status_code == 400
    assert _register(app, quoted_monthly_amount="1").status_code == 400
    response = _register(app, slug="default")
    assert response.status_code == 201, response.json
    company = response.json["customer"]
    assert company["tenant_id"] != 1
    assert company["subscription"]["monthly_amount"] == "48000"
    assert company["subscription"]["currency"] == "UGX"
    catalog["plans"]["basic"]["prices"]["UGX"] = "48000.50"
    assert client.put(CATALOG, headers=headers, json=catalog).status_code == 400
    catalog["plans"]["basic"]["prices"]["UGX"] = "60000"
    assert client.put(CATALOG, headers=headers, json=catalog).status_code == 200
    assert client.put(CATALOG, headers=headers, json=catalog).status_code == 409
    assert _register(app).status_code == 409
    detail = client.get(f"{CUSTOMERS}/{company['id']}", headers=headers).json["customer"]
    assert detail["subscription"]["monthly_amount"] == "48000"
    company_list = client.get(CUSTOMERS, headers=headers)
    assert company_list.status_code == 200
    snapshot = next(row["subscription"] for row in company_list.json["customers"] if row["id"] == company["id"])
    assert snapshot["used_seats"] == 0


def test_provisioning_deadline_and_kyb_start_trial(app):
    _publish(app)
    client = app.test_client()
    operator = _platform(app)
    with patch("website.email.send_company_kyb_invite_email", return_value=(True, "")):
        response = _register(app, skip_kyb=False, send_kyb_invite=True)
    assert response.status_code == 201, response.json
    body = response.json
    company = body["customer"]
    tenant_id = company["tenant_id"]
    path = f"{CUSTOMERS}/{company['id']}"
    assert company["subscription"]["trial_ends_at"] is None
    assert company["subscription"]["state"] == "setup"
    assert client.patch(path, headers=operator, json={"status": "active", "subscription_action": "start_trial"}).status_code == 409
    raw_token = body["kyb"]["invite_url"].split("t=")[-1]
    with app.app_context():
        sub = db.session.get(CompanySubscription, tenant_id)
        invite = TenantKybInvite.query.filter_by(tenant_id=tenant_id).one()
        assert invite.expires_at == sub.setup_due_at
        sub.setup_due_at = utc_now() - timedelta(seconds=1)
        db.session.commit()
        old_deadline = isoformat_api(sub.setup_due_at)
        with pytest.raises(KybError, match="setup deadline"):
            _require_invite(raw_token)
    payload = {"subscription_action": "extend_setup", "extension_days": 3, "expected_deadline": old_deadline}
    overdue = client.get(f"{path}/kyb", headers=operator)
    assert overdue.json["subscription"]["state"] == "setup_overdue"
    assert overdue.json["can_approve"] is False
    assert client.patch(path, headers=operator, json=payload).status_code == 200
    assert client.patch(path, headers=operator, json=payload).status_code == 409
    with app.app_context():
        sub = db.session.get(CompanySubscription, tenant_id)
        invite = TenantKybInvite.query.filter_by(tenant_id=tenant_id).one()
        assert invite.expires_at == sub.setup_due_at
        assert _require_invite(raw_token).id == invite.id
        invite.status = "submitted"
        db.session.get(Tenant, tenant_id).kyc_status = "submitted"
        db.session.commit()
    with patch("website.tenant_kyb_service.TenantKybProfile") as profile, patch(
        "website.tenant_kyb_service._auto_check", return_value={"identity_ok": True, "missing_docs": []}
    ):
        profile.query.filter_by.return_value.first.return_value.to_public_dict.return_value = {}
        approved = client.post(f"{path}/kyb/approve", headers=operator)
    assert approved.status_code == 200, approved.json
    subscription = client.get(path, headers=operator).json["customer"]["subscription"]
    assert subscription["state"] == "trial"
    assert subscription["trial_ends_at"] is not None


def test_employee_seats_release_and_trial_expiry(app):
    app.register_blueprint(biometric_bp, url_prefix="/iclock")
    _publish(app)
    client = app.test_client()
    operator = _platform(app)
    body = _register(app).json
    company = body["customer"]
    tid = company["tenant_id"]
    admin_id = body["tenant_admin"]["id"]
    path = f"{CUSTOMERS}/{company['id']}"
    headers = _headers(app, admin_id, "first@subscription.example", "Admin", tid)
    with app.app_context():
        first = Admin(tenant_id=tid, emp_id="A001", emp_type="Admin")
        db.session.add(first)
        db.session.commit()
        first_id = first.id
        db.session.add(Admin(tenant_id=tid, emp_id="A002", emp_type="Employee"))
        with pytest.raises(SubscriptionError, match="seat limit"):
            db.session.commit()
        db.session.rollback()
        db.session.get(Admin, first_id).is_active = False
        db.session.add(Admin(tenant_id=tid, emp_id="A003", emp_type="Employee"))
        db.session.commit()
        old_session = _headers(app, first_id, "inactive@example.test", "Admin", tid)
        blocked = client.get("/api/auth/employee/module-access", headers=old_session)
        assert blocked.status_code == 401
        assert blocked.json["code"] == "invalid_session"
        db.session.get(Admin, first_id).is_active = True
        with pytest.raises(SubscriptionError, match="seat limit"):
            db.session.commit()
        db.session.rollback()
        sub = db.session.get(CompanySubscription, tid)
        assert sub.setup_admin_id == admin_id
        sub.trial_ends_at = utc_now() - timedelta(seconds=1)
        db.session.add(BiometricDevice(tenant_id=tid, serial_number="TRIAL-ATTLOG"))
        db.session.add(AssessmentInvite(
            tenant_id=tid, full_name="Applicant", department="Engineering",
            candidate_email="applicant@example.com", token_hash=_assessment_hash_token("candidate-link"),
            expires_at=utc_now() + timedelta(minutes=10),
        ))
        db.session.commit()
        assert tid not in job_tenant_ids()
    read = client.get("/api/auth/employee/module-access", headers=headers)
    assert read.status_code == 200, read.json
    home = client.get("/api/auth/employee/homepage", headers=headers)
    assert home.status_code == 200, home.json
    trial = client.get("/api/auth/workspace-subscription", headers=headers)
    assert trial.json["subscription"]["read_only"] is True
    assert client.post("/api/auth/sensitive/revoke", headers=headers).status_code == 403
    assessment = "/api/HumanResource/assessment/public/status?token=candidate-link"
    assert client.get(assessment).status_code == 403
    scan_route = "/iclock/cdata?SN=TRIAL-ATTLOG&table=ATTLOG"
    scan_body = "A003\t2026-05-01 09:00:00\t0\t1\t0\t0"
    assert client.post(scan_route, data=scan_body, content_type="text/plain").status_code == 403
    assert BiometricLog.query.filter_by(device_serial_number="TRIAL-ATTLOG").count() == 0
    old_scan = BiometricLog(device_serial_number="TRIAL-ATTLOG", device_user_id="A003",
                            status="unknown_employee", punch_time=utc_now(), idempotency_key="old-scan")
    db.session.add(old_scan)
    db.session.commit()
    assert reprocess_one_mapping_log(old_scan)["outcome"] == "skipped_workspace_write_blocked"
    assert old_scan.reprocess_attempts == 0
    state = client.get(path, headers=operator).json["customer"]["subscription"]
    assert state["used_seats"] == 1
    assert state["state"] == "trial_expired"
    activated = client.patch(path, headers=operator, json={"subscription_action": "activate_paid", "status": "active"})
    assert activated.status_code == 200, activated.json
    assert activated.json["customer"]["subscription"]["state"] == "paid"
    assert client.get("/api/auth/workspace-subscription", headers=headers).json["subscription"] is None
    assert client.post("/api/auth/sensitive/revoke", headers=headers).status_code == 200
    assert client.get(assessment).status_code == 200
    assert client.post(scan_route, data=scan_body, content_type="text/plain").status_code == 200
    assert BiometricLog.query.filter_by(device_serial_number="TRIAL-ATTLOG").count() == 2
    with app.app_context():
        db.session.get(Admin, first_id).is_active = True
        db.session.commit()
        assert tid in job_tenant_ids()


def test_enterprise_upgrade_uses_the_agreed_trial_allowance(app):
    catalog = _publish(app)
    client = app.test_client()
    headers = _platform(app)
    reg = _register(app)
    assert reg.status_code == 201, reg.json
    company_url = f"{CUSTOMERS}/{reg.json['customer']['id']}"
    catalog["trial_seats"] = 2
    published = client.put(CATALOG, headers=headers, json=catalog)
    assert published.status_code == 200, published.json
    response = client.patch(company_url, headers=headers, json={
        "plan": "enterprise", "catalog_version": published.json["catalog"]["version"],
        "quoted_monthly_amount": "80000", "contract_seats": 1,
    })
    assert response.status_code == 200, response.json
    terms = response.json["customer"]["subscription"]
    assert terms["trial_seats"] == terms["paid_seats"] == 1
    assert terms["monthly_amount"] == "80000"


def test_expired_trial_extension_restores_access_once(app):
    _publish(app)
    client = app.test_client()
    registration = _register(app)
    assert registration.status_code == 201
    company = registration.json["customer"]
    owner = registration.json["tenant_admin"]
    url = f"{CUSTOMERS}/{company['id']}"
    company_headers = _headers(app, owner["id"], owner["email"], "Admin", company["tenant_id"])
    subscription = db.session.get(CompanySubscription, company["tenant_id"])
    subscription.trial_ends_at = utc_now() - timedelta(days=2)
    db.session.commit()
    edit = {"subscription_action": "extend_trial", "extension_days": 5,
            "expected_deadline": isoformat_api(subscription.trial_ends_at)}
    assert client.post("/api/auth/sensitive/revoke", headers=company_headers).status_code == 403
    extended = client.patch(url, headers=_platform(app), json=edit)
    assert extended.status_code == 200, extended.json
    assert extended.json["customer"]["subscription"]["state"] == "trial"
    assert client.patch(url, headers=_platform(app), json=edit).status_code == 409
    assert client.post("/api/auth/sensitive/revoke", headers=company_headers).status_code == 200


def test_only_one_concurrent_onboarding_can_take_last_seat(tmp_path):
    engine = create_engine("sqlite:///" + (tmp_path / "seats.sqlite").as_posix())
    for table in (Tenant.__table__, Admin.__table__, CompanySubscription.__table__):
        table.create(engine)
    with Session(engine) as session:
        session.add(Tenant(id=2, name="Client", slug="client"))
        session.flush()
        session.add(CompanySubscription(
            tenant_id=2, currency="USD", monthly_amount=20, paid_seats=2, trial_seats=1,
            trial_days=30, setup_days=14, launch_mode="trial", trial_ends_at=utc_now() + timedelta(days=30),
        ))
        session.commit()
    ready = Barrier(2)

    def create_employee(emp_id):
        with Session(engine) as session:
            session.add(Admin(tenant_id=2, emp_id=emp_id, emp_type="Employee"))
            ready.wait(timeout=5)
            try:
                session.commit()
            except SubscriptionError as exc:
                assert "seat limit" in str(exc)
                return False
            return True

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(create_employee, ("A01", "A02"))) == [False, True]
    finally:
        engine.dispose()
