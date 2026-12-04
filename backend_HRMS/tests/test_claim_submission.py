"""Regression coverage for the employee's final claim report submission."""

import json

import pytest

from test_shared_db_multitenancy_master_data_module import _token, app  # noqa: F401
from website.models.expense import ExpenseClaimHeader, ExpenseLineItem


def _report():
    return {
        "employee_name": "Alpha",
        "designation": "Engineer",
        "emp_id": "E1",
        "email": "alpha@x.com",
        "project_name": "Customer rollout",
        "country_state": "Maharashtra",
        "travel_from_date": "2026-11-20",
        "travel_to_date": "2026-11-21",
        "expenses": json.dumps([{
            "sr_no": 1, "date": "2026-11-20", "purpose": "Train fare",
            "amount": 150, "currency": "INR",
        }]),
    }


@pytest.mark.parametrize("missing", [
    {"project_name": "", "country_state": ""},
    {"project_name": "  "},
    {"country_state": None},
    {"country_state": " n/a "},
    {"travel_from_date": ""},
    {"travel_to_date": None},
    {"employee_name": " "},
    {"designation": ""},
    {"emp_id": None},
    {"email": " "},
])
def test_missing_claim_header_blocks_submission(app, monkeypatch, missing):
    def unexpected_email(*args, **kwargs):
        pytest.fail("A rejected claim must not send a submission email.")

    monkeypatch.setattr("website.leave_attendence.send_claim_submission_email", unexpected_email)
    report = {**_report(), **missing}
    client = app.test_client()
    response = client.post(
        "/api/leave/claim-expense",
        headers=_token(app, 2, 1, "Engineering", "alpha@x.com"),
        data={key: value for key, value in report.items() if value is not None},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "success": False, "message": "Please fill in all employee and travel details.",
    }
    assert ExpenseClaimHeader.query.count() == 0
    assert ExpenseLineItem.query.count() == 0


def test_completed_claim_header_can_submit_and_reload(app, monkeypatch):
    sent = []
    monkeypatch.setattr("website.leave_attendence.send_claim_submission_email", lambda claim: sent.append(claim.id))
    client = app.test_client()
    headers = _token(app, 2, 1, "Engineering", "alpha@x.com")
    response = client.post(
        "/api/leave/claim-expense",
        headers=headers,
        data={**_report(), "project_name": " Customer rollout ", "country_state": " Maharashtra "},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201, response.get_json()
    claim_id = response.get_json()["claim_id"]
    assert sent == [claim_id]
    reloaded = client.get("/api/leave/claim-expense", headers=headers).get_json()
    claim, = reloaded["claims"]
    assert claim["id"] == claim_id
    assert claim["project_name"] == "Customer rollout"
    assert claim["country_state"] == "Maharashtra"
    assert claim["items"][0]["status"] == "Pending"

