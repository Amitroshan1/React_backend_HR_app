"""Exercise emergency attendance changes through employee and manager routes."""
from datetime import date, datetime, time, timedelta

import pytest
from flask_jwt_extended import create_access_token

from test_shared_db_multitenancy_manager_module import app  # noqa: F401
from website import db
from website.attendance_changes import attendance_changes, stage_worked_during_leave
from website.models.Admin_models import Admin
from website.models.attendance import AttendanceChangeRequest, LeaveApplication, LeaveBalance, Punch, WorkFromHomeApplication
from website.models.manager_model import ManagerContact
from website.models.query import Query


@pytest.fixture
def case(app):
    from website.auth import auth

    app.register_blueprint(attendance_changes, url_prefix="/changes")
    app.register_blueprint(auth, url_prefix="/api/auth")
    today = date.today()
    monday = today + timedelta(days=(-today.weekday()) % 7)
    first, day, last = monday, monday + timedelta(days=1), monday + timedelta(days=2)
    db.session.query(LeaveApplication).delete()
    db.session.add(LeaveBalance(admin_id=2, casual_leave_balance=4, privilege_leave_balance=10, compensatory_leave_balance=0))
    source = WorkFromHomeApplication(
        admin_id=2, start_date=first, end_date=last, status="Approved", reason="Approved remote work",
    )
    db.session.add(source)
    db.session.commit()
    return app.test_client(), source.id, day


def headers(admin_id, tenant_id=1):
    token = create_access_token(identity=str(admin_id), additional_claims={"tenant_id": tenant_id})
    return {"Authorization": f"Bearer {token}"}


def submit(client, source_id, day, *, kind="wfh", leave_type="Casual Leave"):
    response = client.post("/changes/mine", headers=headers(2), json={
        "kind": kind, "source_id": source_id, "day": day.isoformat(),
        "leave_type": leave_type, "reason": "I need to change the plan due to an emergency.",
    })
    assert response.status_code == 201, response.json
    return response.json["request"]


def decide(client, item, actor=1, **decision):
    return client.post(f"/changes/manager/{item['id']}", headers=headers(actor, 2 if actor == 3 else 1),
                       json={"action": "approve", "revision": item["revision"], **decision})


def test_employee_history_pages_only_own_requests(case):
    client, _, day = case
    for row_id in range(1, 14):
        db.session.add(AttendanceChangeRequest(
            id=row_id, admin_id=4 if row_id == 13 else 2, day=day,
            kind="correction", source_id=0, original={},
            leave_type="Punch correction", reason="Test attendance history.", status="Withdrawn",
        ))
    db.session.commit()

    path = "/changes/mine/history"
    first = client.get(path, headers=headers(2)).json
    assert [row["id"] for row in first["requests"]] == [12, 11, 10, 9, 8]
    next_page = client.get(path, headers=headers(2), query_string={"before": first["next_cursor"]}).json
    assert [row["id"] for row in next_page["requests"]] == [7, 6, 5, 4, 3]
    last = client.get(path, headers=headers(2), query_string={"before": next_page["next_cursor"]}).json
    assert [row["id"] for row in last["requests"]] == [2, 1]
    assert last["next_cursor"] is None
    other = client.get(path, headers=headers(4, 2)).json
    assert [row["id"] for row in other["requests"]] == [13]


def test_punch_preview_only_reads_signed_in_employee(case):
    client, _, day = case
    start = datetime.combine(day, time(9))
    db.session.add(Punch(admin_id=2, punch_date=day, punch_in=start))
    db.session.commit()
    url = f"/changes/mine/punch-preview?day={day.isoformat()}"

    assert client.get(url, headers=headers(2)).json["punch"]["punch_in"] == start.isoformat()
    assert client.get(url, headers=headers(4, 2)).json["punch"]["punch_in"] is None
    assert client.get("/changes/mine/punch-preview?day=invalid", headers=headers(2)).status_code == 400


def test_approved_wfh_conversion_preserves_other_dates_and_debits_once(case):
    client, source_id, day = case
    item = submit(client, source_id, day)
    assert item["approver"] == "One Mgr"
    assert submit(client, source_id, day)["id"] == item["id"]
    assert decide(client, item, actor=2).status_code == 403
    assert decide(client, item, actor=3).status_code == 404
    assert client.get("/changes/manager", headers=headers(3, 2)).json["requests"] == []
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Approved"
    approved = decide(client, item)
    assert approved.status_code == 200, approved.json
    assert decide(client, item).status_code == 409
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Cancelled"
    assert [(row.start_date, row.end_date) for row in WorkFromHomeApplication.query.filter_by(
        admin_id=2, status="Approved").order_by(WorkFromHomeApplication.start_date)] == [
        (day - timedelta(days=1), day - timedelta(days=1)), (day + timedelta(days=1), day + timedelta(days=1)),
    ]
    leave = LeaveApplication.query.filter_by(admin_id=2, status="Approved").one()
    assert leave.start_date == day == leave.end_date
    assert LeaveBalance.query.filter_by(admin_id=2).one().casual_leave_balance == 3


def test_two_levels_and_manager_amendment_preserve_punches(case):
    client, source_id, day = case
    db.session.add(Admin(id=5, tenant_id=1, email="second@x.com", emp_id="M5",
                         first_name="Second", emp_type="Manager", circle="NHQ", is_active=True))
    db.session.flush()
    db.session.get(ManagerContact, 1).l2_admin_id = 5
    db.session.add(Punch(admin_id=2, punch_date=day, punch_in=datetime.combine(day, time(9)),
                         punch_out=datetime.combine(day, time(13)), today_work="04:00:00"))
    db.session.commit()
    item = submit(client, source_id, day)
    assert decide(client, item, actor=5).status_code == 403
    amended = decide(client, item, action="amend", leave_type="Half Day Leave", note="Four hours worked.")
    assert amended.status_code == 200, amended.json
    assert amended.json["request"]["status"] == "L1 Approved"
    assert LeaveApplication.query.count() == 0
    final = decide(client, amended.json["request"], actor=5)
    assert final.status_code == 200, final.json
    assert LeaveApplication.query.one().leave_type == "Half Day Leave"
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Approved"
    assert Punch.query.one().punch_out == datetime.combine(day, time(13))
    assert LeaveBalance.query.filter_by(admin_id=2).one().casual_leave_balance == 3.5


def test_worked_during_approved_leave_is_reconciled_to_half_day(case):
    client, source_id, day = case
    db.session.get(WorkFromHomeApplication, source_id).status = "Cancelled"
    leave = LeaveApplication(
        admin_id=2, leave_type="Casual Leave", status="Approved", reason="Approved for personal reasons",
        start_date=day, end_date=day, deducted_days=1, requested_deducted_days=1,
    )
    balance = LeaveBalance.query.filter_by(admin_id=2).one()
    balance.casual_leave_balance = 3
    balance.used_casual_leave = 1
    db.session.add_all([leave, Punch(admin_id=2, punch_date=day, punch_in=datetime.combine(day, time(9)),
                                    punch_out=datetime.combine(day, time(13)), today_work="04:00:00")])
    db.session.commit()
    stage_worked_during_leave(2, day, "I was called in to handle an emergency.")
    stage_worked_during_leave(2, day, "I was called in to handle an emergency.")
    db.session.commit()
    item, = client.get("/changes/manager", headers=headers(1)).json["requests"]
    result = decide(client, item, action="amend", leave_type="Half Day Leave", note="Worked four hours.")
    assert result.status_code == 200, result.json
    assert db.session.get(LeaveApplication, leave.id).status == "Cancelled"
    assert LeaveApplication.query.filter_by(status="Approved").one().deducted_days == 0.5
    assert balance.casual_leave_balance == 3.5
    assert balance.used_casual_leave == 0.5
    assert Punch.query.one().today_work == "04:00:00"


def test_locked_payroll_routes_to_hr_without_mutating_attendance(case, monkeypatch):
    client, source_id, day = case
    monkeypatch.setattr("website.Human_resource._payroll_lock_error_for_leave_range", lambda *_: "Locked")
    item = submit(client, source_id, day)
    outcome = decide(client, item)
    assert outcome.status_code == 200, outcome.json
    assert outcome.json["request"]["status"] == "Needs HR"
    assert Query.query.one().department == "Human Resource"
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Approved"
    assert LeaveApplication.query.count() == 0



def test_pending_leave_with_work_requires_explicit_manager_outcome(case):
    client, source_id, day = case
    db.session.get(WorkFromHomeApplication, source_id).status = "Cancelled"
    leave = LeaveApplication(
        admin_id=2, leave_type="Casual Leave", status="Pending", reason="Emergency leave",
        start_date=day, end_date=day,
    )
    db.session.add_all([leave, Punch(admin_id=2, punch_date=day, punch_in=datetime.combine(day, time(9)),
                                    punch_out=datetime.combine(day, time(13)), today_work="04:00:00")])
    db.session.commit()
    stage_worked_during_leave(2, day, None)
    db.session.commit()
    item, = client.get("/changes/manager", headers=headers(1)).json["requests"]
    assert item["requires_outcome"]
    assert decide(client, item).status_code == 409
    amended = decide(client, item, action="amend", leave_type="Cancel leave", note="Employee worked instead.")
    assert amended.status_code == 200, amended.json
    assert db.session.get(LeaveApplication, leave.id).status == "Cancelled"
    assert LeaveBalance.query.filter_by(admin_id=2).one().casual_leave_balance == 4


def test_punch_correction_requires_manager_and_preserves_original_log(case):
    client, _, _ = case
    day = date.today() - timedelta(days=2)
    punch_in = datetime.combine(day, time(9))
    original_out = datetime.combine(day, time(12))
    db.session.add(Punch(admin_id=2, punch_date=day, punch_in=punch_in, punch_out=original_out))
    db.session.commit()
    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(), "punch_in": punch_in.isoformat(),
        "punch_out": datetime.combine(day, time(17)).isoformat(),
        "reason": "The browser stopped responding before my final punch out.",
    })
    assert response.status_code == 201, response.json
    item = response.json["request"]
    assert Query.query.count() == 0
    assert decide(client, item, actor=2).status_code == 403
    result = decide(client, item)
    assert result.status_code == 200, result.json
    assert result.json["request"]["status"] == "Needs HR"
    assert "17:00:00" in Query.query.one().query_text
    assert Query.query.one().id == result.json["request"]["support_query_id"]
    assert Punch.query.one().punch_out == original_out


def test_employee_amendment_invalidates_a_stale_manager_decision(case):
    client, source_id, day = case
    item = submit(client, source_id, day)
    result = client.patch(f"/changes/mine/{item['id']}", headers=headers(2), json={
        "day": day.isoformat(), "leave_type": "Half Day Leave", "revision": item["revision"],
        "reason": "I can work the morning and need the afternoon off.",
    })
    assert result.status_code == 200, result.json
    assert decide(client, item).status_code == 409
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Approved"
    assert decide(client, result.json["request"]).status_code == 200


def test_reassignment_blocks_prior_manager(case):
    client, source_id, day = case
    item = submit(client, source_id, day)
    db.session.add(Admin(id=5, tenant_id=1, email="second@x.com", emp_id="M5",
                         first_name="Second", emp_type="Manager", circle="NHQ", is_active=True))
    db.session.flush()
    db.session.get(ManagerContact, 1).l1_admin_id = 5
    db.session.commit()
    assert decide(client, item).status_code == 403
    assert decide(client, item, actor=5).status_code == 200


def test_paid_half_day_and_short_punch_add_up_in_accounts():
    from website.attendance_engine import AttendanceMonthContext, calculate_accounts_totals

    day = date(2026, 11, 3)
    context = AttendanceMonthContext(
        admin_id=2, year=day.year, month=day.month, emp_type="Engineering",
        today=day, first_day=day, last_day=day, working_days_end=day,
    )
    context.worked_half_dates.add(day)
    context.leave_units_accounts[day] = 0.5
    assert calculate_accounts_totals(context) == (1.0, 0.0)
    context.accounts_lop_total = 0.5
    assert calculate_accounts_totals(context) == (1.0, 0.5)



def test_web_punch_during_approved_leave_opens_review_and_punch_out_still_works(case, monkeypatch):
    from types import SimpleNamespace
    from website import geo_mode_orchestrator

    client, _, _ = case
    day = date.today()
    db.session.add(LeaveApplication(
        admin_id=2, leave_type="Casual Leave", status="Approved", reason="Emergency leave",
        start_date=day, end_date=day,
    ))
    db.session.commit()
    result = SimpleNamespace(
        zone="INSIDE", location_status="inside", requires_reason=False, geo_decision="INSIDE",
        policy_action="ALLOW", confidence=1.0, diagnostics={}, audit_id=None,
        attempt_id="test-attempt", engine="test",
    )
    monkeypatch.setattr(geo_mode_orchestrator, "validate_employee_location", lambda **kwargs: result)
    monkeypatch.setattr(geo_mode_orchestrator, "apply_session_geo_fields", lambda *args, **kwargs: None)
    monkeypatch.setattr(geo_mode_orchestrator, "attach_audit_to_session", lambda *args: None)
    punch_payload = {"lat": 28.5, "lon": 77.1}
    incomplete = client.post("/api/auth/employee/punch-in", headers=headers(2), json=punch_payload)
    assert incomplete.status_code == 400, incomplete.json
    assert incomplete.json["requires_work_override_reason"]
    punch_in = client.post("/api/auth/employee/punch-in", headers=headers(2), json={
        **punch_payload, "work_override_reason": "I was asked to handle an urgent issue.",
    })
    assert punch_in.status_code == 200, punch_in.json
    pending, = client.get("/changes/manager", headers=headers(1)).json["requests"]
    assert pending["punch_in"] and not pending["punch_out"]
    punch_out = client.post("/api/auth/employee/punch-out", headers=headers(2), json=punch_payload)
    assert punch_out.status_code == 200, punch_out.json
    pending, = client.get("/changes/manager", headers=headers(1)).json["requests"]
    assert pending["punch_out"]

