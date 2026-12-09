"""Probation HR decision must go to Admin; employee mail only after confirm/extend approve."""
import importlib
import pkgutil
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin, AuditLog  # noqa: E402
from website.models.employee_profile_change import EmployeeProfileChangeRequest  # noqa: E402
from website.models.probation import ProbationReview  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.probation_utils import (  # noqa: E402
    STATUS_HR_CLOSED,
    STATUS_MANAGER_SUBMITTED,
    STATUS_PENDING_ADMIN,
    STATUS_HR_CONFIRMED,
)
from website.tenant_context import register_tenant_guards  # noqa: E402


@pytest.fixture()
def app():
    from website.Human_resource import hr
    from website.Admin import admin_bp
    from website.probation_api import probation_api
    from website.manager import manager

    app = Flask("probation_admin_approval")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="probation-admin-secret-key-32bytes!!",
        TESTING=True,
        ZEPTO_SENDER_EMAIL="noreply@test.com",
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(hr, url_prefix="/api/HumanResource")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(probation_api, url_prefix="/api/probation")
    app.register_blueprint(manager, url_prefix="/api/manager")
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        db.session.add(Admin(
            id=1, tenant_id=1, email="admin@one.com", emp_id="A1", first_name="Ada",
            emp_type="Admin", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=2, tenant_id=1, email="hr@one.com", emp_id="H1", first_name="Hari",
            emp_type="HR", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        end = date.today() + timedelta(days=5)
        db.session.add(Admin(
            id=3, tenant_id=1, email="emp@one.com", emp_id="E1", first_name="Eve",
            emp_type="Employee", circle="NHQ", is_active=True, is_exited=False,
            doj=date.today() - timedelta(days=170),
            employment_status="probation",
            probation_end_date=end,
        ))
        db.session.add(ProbationReview(
            id=10,
            admin_id=3,
            probation_end_date=end,
            status=STATUS_MANAGER_SUBMITTED,
            reviewed_at=date.today(),
            rating="4",
            manager_recommendation="confirm",
            feedback="Good work",
        ))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _hr_headers(app):
    with app.app_context():
        token = create_access_token(
            identity="2",
            additional_claims={"email": "hr@one.com", "emp_type": "HR", "tenant_id": 1},
        )
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(app):
    with app.app_context():
        token = create_access_token(
            identity="1",
            additional_claims={"email": "admin@one.com", "emp_type": "Admin", "tenant_id": 1},
        )
    return {"Authorization": f"Bearer {token}"}


def test_hr_stages_on_role_for_admin(app):
    client = app.test_client()
    with patch("website.plan_features.can_access_hr_operations", return_value=True):
        res = client.post(
            "/api/HumanResource/probation-decision",
            json={"probation_review_id": 10, "decision": "confirmed", "notes": "Ready for confirmation"},
            headers=_hr_headers(app),
        )
    body = res.get_json() or {}
    assert res.status_code == 200, body
    assert body.get("pending_approval") is True

    with app.app_context():
        review = ProbationReview.query.get(10)
        assert review.status == STATUS_PENDING_ADMIN
        assert review.hr_decision is None
        pending = EmployeeProfileChangeRequest.query.filter_by(
            request_type="probation", status="pending"
        ).first()
        assert pending is not None
        assert pending.employee_admin_id == 3


def test_admin_approve_confirm_applies_on_role_and_mails_employee(app):
    client = app.test_client()
    with patch("website.plan_features.can_access_hr_operations", return_value=True):
        stage = client.post(
            "/api/HumanResource/probation-decision",
            json={"probation_review_id": 10, "decision": "confirmed", "notes": "Confirm after strong review"},
            headers=_hr_headers(app),
        )
    assert stage.status_code == 200, stage.get_json()

    with app.app_context():
        req = EmployeeProfileChangeRequest.query.filter_by(request_type="probation", status="pending").first()
        req_id = req.id

    with patch("website.employee_profile_change_service._send_decision_email", return_value=(True, "")), \
         patch("website.probation_api.send_probation_decision_notifications") as notify, \
         patch("website.employment_status.transition_to_on_role") as on_role:
        decide = client.post(
            f"/api/admin/employee-change-requests/{req_id}/decide",
            json={"decision": "approve", "note": "Approved"},
            headers=_admin_headers(app),
        )
    body = decide.get_json() or {}
    assert decide.status_code == 200, body
    on_role.assert_called_once()
    notify.assert_called_once()
    result = notify.call_args[0][0]
    assert result["decision"] == "confirmed"
    assert result["send_employee_mail"] is True

    with app.app_context():
        review = ProbationReview.query.get(10)
        assert review.status == STATUS_HR_CONFIRMED
        assert review.hr_decision == "confirmed"


def test_admin_reject_returns_review_to_hr(app):
    client = app.test_client()
    with patch("website.plan_features.can_access_hr_operations", return_value=True):
        stage = client.post(
            "/api/HumanResource/probation-decision",
            json={"probation_review_id": 10, "decision": "extended", "extended_until": (date.today() + timedelta(days=90)).isoformat()},
            headers=_hr_headers(app),
        )
    assert stage.status_code == 200, stage.get_json()

    with app.app_context():
        req_id = EmployeeProfileChangeRequest.query.filter_by(request_type="probation", status="pending").first().id

    with patch("website.employee_profile_change_service._send_decision_email", return_value=(True, "")):
        decide = client.post(
            f"/api/admin/employee-change-requests/{req_id}/decide",
            json={"decision": "reject", "note": "Please revise date"},
            headers=_admin_headers(app),
        )
    assert decide.status_code == 200, decide.get_json()

    with app.app_context():
        review = ProbationReview.query.get(10)
        assert review.status == STATUS_MANAGER_SUBMITTED
        assert review.hr_decision is None
        req = EmployeeProfileChangeRequest.query.get(req_id)
        assert req.status == "rejected"


@pytest.fixture()
def review_states(app):
    today = date.today()
    db.session.add(Tenant(id=2, name="Two", slug="two", plan="enterprise", status="active"))
    for employee_id, tenant, review_status, day_offset in (
        (4, 1, None, 2),
        (5, 1, "reminder_sent", -2),
        (6, 1, "pending_admin", -100),
        (7, 1, "hr_confirmed", -4),
        (8, 2, "manager_submitted", 2),
    ):
        db.session.add(Admin(
            id=employee_id, tenant_id=tenant, email=f"employee{employee_id}@review.test",
            emp_id=f"REV{employee_id}", emp_type="Engineering", first_name=f"Reviewer {employee_id}",
            is_active=True, employment_status="probation", doj=today - timedelta(days=180),
        ))
        db.session.add(ProbationReview(
            id=10 + employee_id, admin_id=employee_id,
            status=review_status, probation_end_date=today + timedelta(days=day_offset),
            reviewed_at=datetime.now() if employee_id in (6, 7, 8) else None,
            hr_decision="confirmed" if employee_id == 7 else None,
        ))
    db.session.get(ProbationReview, 10).status = "reminder_sent"  # Feedback already exists.
    db.session.commit()


@pytest.mark.parametrize("endpoint", ["/api/HumanResource/probation-reviews", "/api/probation/hr/reviews"])
def test_summary_remains_consistent_across_filters(app, review_states, endpoint):
    client = app.test_client()
    expected = {"awaiting_hr": 1, "pending_manager": 2, "overdue": 1, "pending_admin": 1}
    for status, ids in {
        "all": {10, 14, 15, 16},
        "awaiting_hr": {10},
        "pending_manager": {14, 15},
        "overdue": {15},
        "pending_admin": {16},
        "closed": {17},
    }.items():
        response = client.get(endpoint, query_string={"status": status}, headers=_hr_headers(app))
        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert body["summary"] == {"total": len(ids), **expected}
        assert {row["id"] for row in body["reviews"]} == ids
    invalid = client.get(endpoint, query_string={"status": "unknown"}, headers=_hr_headers(app))
    assert invalid.status_code == 400


@pytest.mark.parametrize("endpoint", ["/api/HumanResource/probation-decision", "/api/probation/hr/decision"])
def test_hr_decision_updates_card_counts_and_filters(app, review_states, endpoint):
    client = app.test_client()
    response = client.post(endpoint, json={"probation_review_id": 10, "decision": "confirmed"}, headers=_hr_headers(app))
    assert response.status_code == 200, response.get_json()
    body = client.get("/api/HumanResource/probation-reviews?status=pending_admin", headers=_hr_headers(app)).get_json()
    assert body["summary"]["awaiting_hr"] == 0
    assert body["summary"]["pending_admin"] == 2
    assert {row["id"] for row in body["reviews"]} == {10, 16}


def test_cross_company_decisions_and_confirmation_letters_are_scoped(app, review_states):
    client = app.test_client()
    headers = _hr_headers(app)
    for path in ("/api/HumanResource/probation-decision", "/api/probation/hr/decision"):
        actual = client.post(path, json={"probation_review_id": 18, "decision": "confirmed"}, headers=headers)
        assert actual.status_code == 404
    assert db.session.get(ProbationReview, 18).status == "manager_submitted"

    pdf = "/api/HumanResource/employees/{}/confirmation-letter/pdf"
    assert client.get(pdf.format(8), headers=headers).status_code == 404
    assert client.get(pdf.format(3), headers=headers).status_code == 400
    result = client.get(pdf.format(7), headers=headers)
    assert result.status_code == 200
    assert result.mimetype == "application/pdf"
    assert result.data.startswith(b"%PDF")



def test_manager_submission_moves_the_review_between_hr_counts(app, review_states, monkeypatch):
    from website.models.manager_model import ManagerContact

    employee = db.session.get(Admin, 4)
    employee.circle = "NHQ"
    db.session.add(Admin(
        id=9, tenant_id=1, email="manager@review.test", emp_id="M1", emp_type="Manager",
        first_name="Reporting Manager", circle="NHQ", is_active=True,
    ))
    db.session.add(ManagerContact(tenant_id=1, circle_name="NHQ", user_type="Engineering", l1_admin_id=9))
    db.session.commit()
    monkeypatch.setattr("website.manager.send_probation_review_submitted_email", lambda *args, **kwargs: None)
    token = create_access_token(identity="9", additional_claims={"tenant_id": 1, "emp_type": "Manager"})
    manager_headers = {"Authorization": f"Bearer {token}"}
    client = app.test_client()

    pending = client.get("/api/manager/probation-reviews-due", headers=manager_headers)
    assert pending.status_code == 200, pending.get_json()
    assert 14 in {row["id"] for row in pending.get_json()["reviews"]}
    submitted = client.post("/api/manager/probation-review", headers=manager_headers, json={
        "probation_review_id": 14, "rating": "4", "manager_recommendation": "confirm", "feedback": "Ready.",
    })
    assert submitted.status_code == 200, submitted.get_json()

    hr_list = client.get("/api/HumanResource/probation-reviews?status=awaiting_hr", headers=_hr_headers(app)).get_json()
    assert hr_list["summary"]["awaiting_hr"] == 2
    assert hr_list["summary"]["pending_manager"] == 1
    assert {row["id"] for row in hr_list["reviews"]} == {10, 14}


def test_probation_cycle_sync_preserves_review_waiting_for_admin(app, review_states):
    from website.commands.probation import sync_probation_for_admin

    employee = db.session.get(Admin, 6)
    review = db.session.get(ProbationReview, 16)
    end = date.today() + timedelta(days=1)
    employee.probation_end_date = end
    review.probation_end_date = end
    db.session.commit()
    result = sync_probation_for_admin(employee, send_notifications=False)
    assert result["review"].id == review.id
    assert review.status == STATUS_PENDING_ADMIN
    assert review.reminder_sent_at is None


@pytest.mark.parametrize(
    "endpoint",
    [
        "/api/HumanResource/probation-reviews/{}/close",
        "/api/probation/hr/reviews/{}/close",
    ],
)
def test_hr_can_close_only_an_overdue_probation_review(app, review_states, endpoint):
    client = app.test_client()
    headers = {**_hr_headers(app), "Content-Type": "application/json"}
    employee = db.session.get(Admin, 5)
    assert employee.employment_status == "probation"

    for review_id in (10, 14, 16, 17):
        refused = client.post(endpoint.format(review_id), data="{}", headers=headers)
        assert refused.status_code == 409, refused.get_json()

    missing = client.post(endpoint.format(18), data="{}", headers=headers)
    assert missing.status_code == 404

    closed = client.post(endpoint.format(15), data="{}", headers=headers)
    assert closed.status_code == 200, closed.get_json()
    body = closed.get_json()
    assert body["success"] is True
    assert body["overdue_count"] == 0
    assert body["review"]["status"] == STATUS_HR_CLOSED
    assert body["review"]["hr_decision"] is None

    again = client.post(endpoint.format(15), data="{}", headers=headers)
    assert again.status_code == 200, again.get_json()
    assert again.get_json()["already_closed"] is True

    review = db.session.get(ProbationReview, 15)
    assert review.status == STATUS_HR_CLOSED
    assert review.hr_decision is None
    assert db.session.get(Admin, 5).employment_status == "probation"
    assert AuditLog.query.filter_by(action="PROBATION_OVERDUE_CLOSED_BY_HR").count() == 1

    overdue = client.get("/api/HumanResource/probation-reviews?status=overdue", headers=headers)
    assert overdue.status_code == 200
    overdue_body = overdue.get_json()
    assert overdue_body["summary"]["overdue"] == 0
    assert overdue_body["summary"]["pending_manager"] == 1
    assert overdue_body["reviews"] == []
    closed_list = client.get("/api/HumanResource/probation-reviews?status=closed", headers=headers).get_json()
    assert {row["id"] for row in closed_list["reviews"]} == {15, 17}

    from website.commands.probation import sync_probation_for_admin

    sync_probation_for_admin(db.session.get(Admin, 5), send_notifications=False)
    assert db.session.get(ProbationReview, 15).status == STATUS_HR_CLOSED
