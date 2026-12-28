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
    from website.notifications import notifications

    app.register_blueprint(attendance_changes, url_prefix="/changes")
    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(notifications, url_prefix="/api/notifications")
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
        "leave_type": leave_type, "reason": "Emergency",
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
    month = {"month": day.month, "year": day.year}
    first = client.get(path, headers=headers(2), query_string=month).json
    assert [row["id"] for row in first["requests"]] == [12, 11, 10, 9, 8]
    next_page = client.get(path, headers=headers(2), query_string={**month, "before": first["next_cursor"]}).json
    assert [row["id"] for row in next_page["requests"]] == [7, 6, 5, 4, 3]
    last = client.get(path, headers=headers(2), query_string={**month, "before": next_page["next_cursor"]}).json
    assert [row["id"] for row in last["requests"]] == [2, 1]
    assert last["next_cursor"] is None
    other = client.get(path, headers=headers(4, 2), query_string=month).json
    assert [row["id"] for row in other["requests"]] == [13]


def test_history_pages_five_then_ten_inside_the_selected_month(case):
    client, _, day = case
    db.session.query(AttendanceChangeRequest).delete()
    today = date.today()
    previous = today.replace(day=1) - timedelta(days=1)
    for row_id in range(1, 13):
        db.session.add(AttendanceChangeRequest(
            id=row_id, admin_id=2, day=today, kind="correction", source_id=0, original={},
            leave_type="Punch correction", reason="Test attendance history.",
            status="Approved" if row_id % 2 == 0 else "Pending",
        ))
    db.session.add(AttendanceChangeRequest(
        id=20, admin_id=2, day=previous, end_day=today, kind="leave", source_id=0, original={},
        leave_type="Casual Leave", reason="This request crosses into the current month.", status="Rejected",
    ))
    db.session.add(AttendanceChangeRequest(
        id=21, admin_id=2, day=previous, kind="correction", source_id=0, original={},
        leave_type="Punch correction", reason="This request stays in the earlier month.", status="Withdrawn",
    ))
    db.session.commit()

    first = client.get("/changes/mine/history", headers=headers(2), query_string={"limit": "5"}).json
    assert [row["id"] for row in first["requests"]] == [20, 12, 11, 10, 9]
    more = client.get("/changes/mine/history", headers=headers(2), query_string={"limit": "10", "before": first["next_cursor"]}).json
    assert [row["id"] for row in more["requests"]] == [8, 7, 6, 5, 4, 3, 2, 1]
    assert more["next_cursor"] is None
    earlier = client.get("/changes/mine/history", headers=headers(2), query_string={"month": previous.month, "year": previous.year}).json
    assert [row["id"] for row in earlier["requests"]] == [21, 20]
    assert client.get("/changes/mine/history", headers=headers(2), query_string={"limit": "3"}).status_code == 400
    assert client.get("/changes/company", headers=headers(2)).status_code == 403

    db.session.get(Admin, 1).emp_type = "Admin"
    db.session.commit()
    token = create_access_token(identity="1", additional_claims={"tenant_id": 1, "emp_type": "Admin"})
    hr = {"Authorization": f"Bearer {token}"}
    current = {"month": today.month, "year": today.year, "status": "approved", "limit": "5"}
    approved = client.get("/changes/company", headers=hr, query_string=current).json
    assert approved["summary"] == {"all": 13, "open": 6, "approved": 6, "rejected": 1}
    assert [row["id"] for row in approved["requests"]] == [12, 10, 8, 6, 4]
    rest = client.get("/changes/company", headers=hr, query_string={**current, "limit": "10", "before": approved["next_cursor"]}).json
    assert [row["id"] for row in rest["requests"]] == [2]
    assert rest["next_cursor"] is None
    assert client.get("/changes/company", headers=hr, query_string={"month": 13, "year": today.year}).status_code == 400
    db.session.query(AttendanceChangeRequest).delete()
    db.session.commit()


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


def test_manager_amendment_can_finalize_and_preserve_punches(case):
    client, source_id, day = case
    db.session.add(Admin(id=5, tenant_id=1, email="second@x.com", emp_id="M5",
                         first_name="Second", emp_type="Manager", circle="NHQ", is_active=True))
    db.session.flush()
    db.session.get(ManagerContact, 1).l2_admin_id = 5
    db.session.add(Punch(admin_id=2, punch_date=day, punch_in=datetime.combine(day, time(9)),
                         punch_out=datetime.combine(day, time(13)), today_work="04:00:00"))
    db.session.commit()
    item = submit(client, source_id, day)
    amended = decide(client, item, actor=5, action="amend", leave_type="Half Day Leave", note="Four hours worked.")
    assert amended.status_code == 200, amended.json
    assert amended.json["request"]["status"] == "Approved"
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
    assert result.json["request"]["status"] == "Approved"
    assert Query.query.count() == 0
    assert Punch.query.one().punch_out == datetime.combine(day, time(17))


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
    context.paid_leave_units[day] = 0.5
    assert calculate_accounts_totals(context) == (1.0, 0.0)
    context.paid_leave_units.clear()
    context.unpaid_leave_units[day] = 0.5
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


def test_cancel_leave_range_keeps_the_days_outside_it(case):
    client, source_id, day = case
    db.session.get(WorkFromHomeApplication, source_id).status = "Cancelled"
    start, end = day - timedelta(days=1), day + timedelta(days=1)
    leave = LeaveApplication(
        admin_id=2, leave_type="Privilege Leave", status="Approved", reason="Family travel across the week",
        start_date=start, end_date=end, deducted_days=3, requested_deducted_days=3,
    )
    db.session.add(leave)
    db.session.commit()
    response = client.post("/changes/mine", headers=headers(2), json={
        "kind": "leave", "source_id": leave.id, "day": day.isoformat(), "end_day": day.isoformat(),
        "leave_type": "Cancel leave", "reason": "I will work on the middle day of this leave.",
    })
    assert response.status_code == 201, response.json
    approved = decide(client, response.json["request"])
    assert approved.status_code == 200, approved.json
    assert db.session.get(LeaveApplication, leave.id).status == "Cancelled"
    kept = [(row.start_date, row.end_date) for row in LeaveApplication.query.filter_by(
        admin_id=2, status="Approved").order_by(LeaveApplication.start_date)]
    assert kept == [(start, start), (end, end)]


@pytest.mark.parametrize(("kind", "reviewer"), [("wfh", 1), ("leave", 5), ("correction", 6)])
def test_change_notifies_all_managers_and_first_approval_is_final(case, monkeypatch, kind, reviewer):
    from website.models.notification import Notification

    sent = []

    def capture(*args, **kwargs):
        sent.append((args, kwargs))
        return True, "ok"

    monkeypatch.setattr("website.email.send_email_via_zeptomail", capture)
    monkeypatch.setattr("website.email.get_department_email", lambda *args, **kwargs: "hr@example.test")
    client, source_id, day = case
    client.application.config["ZEPTO_SENDER_EMAIL"] = "noreply@example.test"
    db.session.add_all([
        Admin(id=5, tenant_id=1, email="second@x.com", emp_id="M5",
              first_name="Second", emp_type="Manager", circle="NHQ", is_active=True),
        Admin(id=6, tenant_id=1, email="third@x.com", emp_id="M6",
              first_name="Third", emp_type="Manager", circle="NHQ", is_active=True),
    ])
    contact = db.session.get(ManagerContact, 1)
    contact.l2_admin_id = 5
    contact.l3_admin_id = 6
    db.session.commit()

    if kind == "correction":
        day = date.today() - timedelta(days=2)
        response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
            "day": day.isoformat(),
            "sessions": [{"id": None, "punch_in": f"{day}T09:00", "punch_out": f"{day}T17:00"}],
            "reason": "The original punches are missing for this date.",
        })
        assert response.status_code == 201, response.json
        item = response.json["request"]
    elif kind == "leave":
        db.session.get(WorkFromHomeApplication, source_id).status = "Cancelled"
        leave = LeaveApplication(admin_id=2, start_date=day, end_date=day, status="Pending",
                                 leave_type="Casual Leave", reason="Original request")
        db.session.add(leave)
        db.session.commit()
        item = submit(client, leave.id, day, kind="leave", leave_type="Cancel leave")
    else:
        item = submit(client, source_id, day)

    assert item["approver"] == "One Mgr, Second, Third"
    [(args, kwargs)] = sent
    assert args[3] == "mgr@x.com"
    assert set(kwargs["cc_emails"]) == {"second@x.com", "third@x.com", "dup@x.com", "hr@example.test"}
    assert {notice.recipient_admin_id for notice in Notification.query.filter_by(
        entity_type="attendance_change", entity_id=item["id"], title="Attendance change to review",
    )} == {1, 5, 6}
    for manager in (1, 5, 6):
        queued, = client.get("/changes/manager", headers=headers(manager)).json["requests"]
        assert queued["id"] == item["id"]
        assert queued["can_act"] and queued["can_amend"]
        counts = client.get("/api/manager/pending-counts", headers=headers(manager)).json["counts"]
        assert counts["attendance_changes"] == 1
        alert, = client.get("/api/notifications/?type=attendance_change", headers=headers(manager)).json["notifications"]
        assert alert["entity_id"] == item["id"]
        assert not alert["is_read"]

    approved = decide(client, item, actor=reviewer)
    assert approved.status_code == 200, approved.json
    assert approved.json["request"]["status"] == "Approved"
    assert approved.json["request"]["history"][-1]["actor"] == reviewer
    decision_args, decision_kwargs = sent[1]
    assert decision_args[3] == "dup@x.com"
    assert set(decision_kwargs["cc_emails"]) == {"mgr@x.com", "second@x.com", "third@x.com", "hr@example.test"}
    for manager in (1, 5, 6):
        assert client.get("/changes/manager", headers=headers(manager)).json["requests"] == []
        assert decide(client, item, actor=manager).status_code == 409
        counts = client.get("/api/manager/pending-counts", headers=headers(manager)).json["counts"]
        assert counts["attendance_changes"] == 0
    assert len(sent) == 2


def test_manager_status_filters_paginate_and_keep_history_read_only(case):
    client, _, _ = case
    today = date.today()

    def correction(days_ago):
        day = (today - timedelta(days=days_ago)).isoformat()
        response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
            "day": day, "punch_in": f"{day}T09:00", "punch_out": f"{day}T17:00",
            "reason": "The original punches are missing for this date.",
        })
        assert response.status_code == 201, response.json
        return response.json["request"]

    approved = correction(9)
    rejected = correction(8)
    pending = [correction(offset) for offset in range(7, 2, -1)]
    assert decide(client, approved).json["request"]["status"] == "Approved"
    assert decide(client, rejected, action="reject", note="The recorded day needs clarification.").json["request"]["status"] == "Rejected"

    def queue(status, **params):
        response = client.get("/changes/manager", headers=headers(1), query_string={"status": status, **params})
        assert response.status_code == 200, response.json
        return response.json

    page = queue("All", limit=4)
    assert [item["id"] for item in page["requests"]] == [item["id"] for item in reversed(pending[1:])]
    remaining = queue("All", limit=5, before=page["next_cursor"])
    assert [item["id"] for item in remaining["requests"]] == [pending[0]["id"], rejected["id"], approved["id"]]
    assert remaining["next_cursor"] is None
    assert all(item["can_act"] for item in queue("Pending")["requests"])
    for status, record in (("Approved", approved), ("Rejected", rejected)):
        item, = queue(status)["requests"]
        assert item["id"] == record["id"]
        assert not item["can_act"] and not item["can_amend"]
    other_headers = headers(3, 2)
    assert client.get("/changes/manager?status=All", headers=other_headers).json["requests"] == []
    assert client.get("/api/manager/pending-counts", headers=other_headers).json["counts"]["attendance_changes"] == 0
    assert client.get("/api/notifications/?type=attendance_change", headers=other_headers).json["notifications"] == []


def test_legacy_l1_approved_request_can_be_finalized_with_only_l3_assigned(case):
    client, source_id, day = case
    item = submit(client, source_id, day)
    row = db.session.get(AttendanceChangeRequest, item["id"])
    row.status = "L1 Approved"
    row.first_approver_id = 1
    contact = db.session.get(ManagerContact, 1)
    contact.l1_admin_id = None
    contact.l3_admin_id = 1
    db.session.commit()

    queued, = client.get("/changes/manager", headers=headers(1)).json["requests"]
    assert queued["approver"] == "One Mgr"
    result = decide(client, queued)
    assert result.status_code == 200, result.json
    assert result.json["request"]["status"] == "Approved"


@pytest.mark.parametrize("end_offset", [0, 1])
def test_overnight_punch_correction_stays_on_shift_start(case, end_offset):
    from website.models.attendance import PunchSession

    client, _, _ = case
    day = date.today() - timedelta(days=3)
    start = datetime.combine(day, time(20))
    end = datetime.combine(day + timedelta(days=end_offset), time(7))
    reason = "The overnight shift ran late and my final punch was missing."
    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(), "punch_in": start.isoformat(), "punch_out": end.isoformat(), "reason": reason,
    })
    assert response.status_code == 201, response.json
    result = decide(client, response.json["request"])
    assert result.status_code == 200, result.json
    punch = Punch.query.one()
    assert punch.punch_date == day
    assert punch.punch_out == datetime.combine(day + timedelta(days=1), time(7))
    assert punch.today_work == "11:00:00"
    assert PunchSession.query.one().extended_hours_reason == reason


def test_correction_keeps_separate_sessions_and_breaks(case):
    from website.models.attendance import PunchSession
    from website.punch_aggregate import recompute_punch_aggregate

    client, _, _ = case
    day = date.today() - timedelta(days=3)

    def at(hour):
        return datetime.combine(day, time(hour))

    punch = Punch(admin_id=2, punch_date=day)
    db.session.add(punch)
    db.session.flush()
    first = PunchSession(punch_id=punch.id, clock_in=at(9), clock_out=at(12))
    last = PunchSession(punch_id=punch.id, clock_in=at(14), clock_out=at(17), repeat_reason="Break")
    db.session.add_all([first, last])
    recompute_punch_aggregate(punch)
    db.session.commit()
    request_data = {"day": day.isoformat(), "punch_in": at(8).isoformat(), "punch_out": at(18).isoformat(),
                    "reason": "The first and last punches need correction."}
    invalid = client.post("/changes/mine/punch-correction", headers=headers(2),
                          json={**request_data, "punch_in": at(13).isoformat()})
    assert invalid.status_code == 400
    assert "conflict" in invalid.json["message"]
    response = client.post("/changes/mine/punch-correction", headers=headers(2), json=request_data)
    assert response.status_code == 201, response.json
    result = decide(client, response.json["request"])
    assert result.status_code == 200, result.json
    db.session.refresh(punch)
    assert punch.today_work == "8:00:00"
    assert (first.clock_in, first.clock_out) == (at(8), at(12))
    assert (last.clock_in, last.clock_out, last.repeat_reason) == (at(14), at(18), "Break")


def test_punch_correction_rejects_future_and_overlapping_dates(case):
    client, _, _ = case
    day = date.today() - timedelta(days=3)
    next_day = day + timedelta(days=1)
    db.session.add(Punch(admin_id=2, punch_date=next_day, punch_in=datetime.combine(next_day, time(9)),
                         punch_out=datetime.combine(next_day, time(17))))
    db.session.commit()
    values = {"day": day.isoformat(), "punch_in": datetime.combine(day, time(20)).isoformat(),
              "reason": "I forgot to punch out after my overnight work."}
    for finish, message in [
        (datetime.combine(next_day, time(10)), "overlap"),
        (datetime.combine(date.today() + timedelta(days=2), time(10)), "future"),
    ]:
        result = client.post("/changes/mine/punch-correction", headers=headers(2),
                             json={**values, "punch_out": finish.isoformat()})
        assert result.status_code == 400
        assert message in result.json["message"]

@pytest.mark.parametrize(("source", "prior_has_session"), [("biometric", True), ("web", False)])
def test_correction_updates_selected_session_after_an_older_open_record(case, source, prior_has_session):
    from website.models.attendance import PunchSession
    from website.punch_aggregate import recompute_punch_aggregate

    client, _, _ = case
    day = date.today() - timedelta(days=2)
    previous_day = day - timedelta(days=1)
    previous_in = datetime.combine(previous_day, time(17))
    older = Punch(admin_id=2, punch_date=previous_day, punch_in=previous_in)
    punch = Punch(admin_id=2, punch_date=day)
    db.session.add_all([older, punch])
    db.session.flush()
    previous_session = PunchSession(punch_id=older.id, clock_in=previous_in, source=source)
    if prior_has_session:
        db.session.add(previous_session)
    original_in = datetime.combine(day, time(10))
    original_out = datetime.combine(day, time(17))
    session = PunchSession(punch_id=punch.id, clock_in=original_in, clock_out=original_out, source=source)
    db.session.add(session)
    recompute_punch_aggregate(punch)
    db.session.commit()

    start = datetime.combine(day, time(9, 30))
    finish = datetime.combine(day, time(19))
    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(),
        "sessions": [{"id": session.id, "punch_in": start.isoformat(), "punch_out": finish.isoformat()}],
        "reason": "I need to correct the start and end times I actually worked.",
    })
    assert response.status_code == 201, response.json
    assert (session.clock_in, session.clock_out) == (original_in, original_out)

    approved = decide(client, response.json["request"])
    assert approved.status_code == 200, approved.json
    preview = client.get("/changes/mine/punch-preview", headers=headers(2), query_string={"day": day.isoformat()})
    assert preview.json["punch"]["sessions"] == [
        {"id": session.id, "punch_in": start.isoformat(), "punch_out": finish.isoformat()}
    ]
    assert preview.json["punch"]["work_hours"] == "9:30:00"
    db.session.refresh(session)
    db.session.refresh(older)
    assert session.source == source
    assert session.closed_by == "manager"
    assert (older.punch_in, older.punch_out) == (previous_in, None)
    if prior_has_session:
        db.session.refresh(previous_session)
        assert (previous_session.clock_in, previous_session.clock_out) == (previous_in, None)


def test_correction_reports_an_overlapping_overnight_biometric_session(case):
    from website.models.attendance import PunchSession

    client, _, _ = case
    day = date.today() - timedelta(days=2)
    previous_day = day - timedelta(days=1)
    older = Punch(admin_id=2, punch_date=previous_day)
    punch = Punch(admin_id=2, punch_date=day)
    db.session.add_all([older, punch])
    db.session.flush()
    start = datetime.combine(day, time(9))
    previous_out = datetime.combine(day, time(10))
    current = PunchSession(punch_id=punch.id, clock_in=start, clock_out=datetime.combine(day, time(17)), source="web")
    db.session.add_all([
        current,
        PunchSession(punch_id=older.id, clock_in=datetime.combine(previous_day, time(22)),
                     clock_out=previous_out, source="biometric"),
    ])
    db.session.commit()

    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(),
        "sessions": [{"id": current.id, "punch_in": start.isoformat(),
                      "punch_out": datetime.combine(day, time(19)).isoformat()}],
        "reason": "I worked until seven and need my punch-out updated.",
    })
    assert response.status_code == 400, response.json
    assert f"overlap the attendance record for {previous_day:%d %b %Y}" in response.json["message"]
    assert f"{previous_out:%d %b %Y %H:%M}" in response.json["message"]


@pytest.mark.parametrize("with_session", [True, False])
@pytest.mark.parametrize(("days_before", "start_offset", "closed"), [
    (200, 30, False),  # old record holding a later open punch-in
    (1, 1, False),     # previous day still open
    (1, 0, True),      # previous day's record holding times on the selected date
])
def test_new_session_ignores_unrelated_attendance(case, with_session, days_before, start_offset, closed):
    from website.models.attendance import PunchSession

    client, _, _ = case
    day = date.today() - timedelta(days=2)
    other_day = day - timedelta(days=days_before)
    other_in = datetime.combine(day - timedelta(days=start_offset), time(10, 9))
    other_out = other_in + timedelta(hours=4) if closed else None
    other = Punch(admin_id=2, punch_date=other_day, punch_in=other_in, punch_out=other_out)
    db.session.add(other)
    db.session.flush()
    if with_session:
        db.session.add(PunchSession(punch_id=other.id, clock_in=other_in, clock_out=other_out))
    db.session.commit()

    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(),
        "sessions": [{"id": None, "punch_in": f"{day}T10:10", "punch_out": f"{day}T18:45"}],
        "reason": "I forgot to log in and worked the full day.",
    })
    assert response.status_code == 201, response.json
    approved = decide(client, response.json["request"])
    assert approved.status_code == 200, approved.json
    assert Punch.query.filter_by(admin_id=2, punch_date=day).one().today_work == "8:35:00"
    db.session.refresh(other)
    assert (other.punch_in, other.punch_out) == (other_in, other_out)


def test_overnight_correction_respects_next_day_open_punch_and_one_day_limit(case):
    client, _, _ = case
    day = date.today() - timedelta(days=4)
    next_day = day + timedelta(days=1)
    db.session.add(Punch(admin_id=2, punch_date=next_day, punch_in=datetime.combine(next_day, time(9))))
    db.session.commit()
    values = {"day": day.isoformat(), "punch_in": datetime.combine(day, time(20)).isoformat(),
              "reason": "I forgot to punch out after my overnight work."}
    for finish, message in [
        (datetime.combine(next_day, time(10)), "missing punch-out"),
        (datetime.combine(day + timedelta(days=2), time(1)), "following day"),
    ]:
        result = client.post("/changes/mine/punch-correction", headers=headers(2),
                             json={**values, "punch_out": finish.isoformat()})
        assert result.status_code == 400 and message in result.json["message"], result.json


def test_new_single_session_requires_ordered_same_day_times(case):
    client, _, _ = case
    day = date.today() - timedelta(days=2)
    values = {"day": day.isoformat(), "reason": "Both punches are missing from my attendance record."}

    def send(out):
        return client.post("/changes/mine/punch-correction", headers=headers(2), json={
            **values, "sessions": [{"id": None, "punch_in": f"{day}T09:40", "punch_out": out}],
        })

    assert "after punch-in" in send(f"{day}T09:39").json["message"]
    assert "after punch-in" in send(f"{day}T09:40").json["message"]
    assert "affected date" in send(f"{day + timedelta(days=1)}T09:41").json["message"]
    response = send(f"{day}T17:12")
    assert response.status_code == 201, response.json
    assert response.json["request"]["proposed_times"]["work_hours"] == "7:32:00"
    assert Punch.query.count() == 0
    assert decide(client, response.json["request"]).status_code == 200
    assert Punch.query.one().today_work == "7:32:00"


def test_each_session_is_editable_but_applied_only_at_final_approval(case):
    from website.models.attendance import PunchSession
    from website.punch_aggregate import recompute_punch_aggregate

    client, _, _ = case
    day = date.today() - timedelta(days=2)

    def at(hour):
        return datetime.combine(day, time(hour))

    punch = Punch(admin_id=2, punch_date=day)
    db.session.add_all([punch, Admin(id=5, tenant_id=1, email="second@x.com", emp_id="M5",
                                    first_name="Second", emp_type="Manager", circle="NHQ", is_active=True)])
    db.session.flush()
    db.session.get(ManagerContact, 1).l2_admin_id = 5
    sessions = [PunchSession(punch_id=punch.id, clock_in=at(start), clock_out=at(end)) for start, end in (
        (8, 10), (11, 12), (14, 16),
    )]
    db.session.add_all(sessions)
    recompute_punch_aggregate(punch)
    db.session.commit()
    preview = client.get(f"/changes/mine/punch-preview?day={day}", headers=headers(2)).json["punch"]
    assert [row["id"] for row in preview["sessions"]] == [row.id for row in sessions]

    edits = [
        {"id": row.id, "punch_in": at(start).isoformat(), "punch_out": at(end).isoformat()}
        for row, (start, end) in zip(sessions, [(8, 10), (11, 13), (14, 17)])
    ]

    def send(rows):
        return client.post("/changes/mine/punch-correction", headers=headers(2), json={
            "day": day.isoformat(), "sessions": rows, "reason": "I worked longer during two attendance sessions.",
        })

    assert send([edits[1], edits[0], edits[2]]).status_code == 409
    for bad_start in (9, 10):
        invalid = send([edits[0], {**edits[1], "punch_in": at(bad_start).isoformat()}, edits[2]])
        assert invalid.status_code == 400
        assert "must start after" in invalid.json["message"]

    response = send(edits)
    assert response.status_code == 201, response.json
    assert response.json["request"]["proposed_times"]["work_hours"] == "7:00:00"
    item = response.json["request"]
    assert decide(client, item, actor=2).status_code == 403
    assert sessions[1].clock_out == at(12)
    final = decide(client, item, actor=5)
    assert final.status_code == 200, final.json
    assert final.json["request"]["status"] == "Approved"
    db.session.refresh(punch)
    assert punch.punch_out == at(17)
    assert punch.today_work == "7:00:00"
    assert sessions[1].clock_out == at(13)

def hr_reviewer(actor_id, tenant_id=1, role="HR"):
    db.session.add(Admin(id=actor_id, tenant_id=tenant_id, email=f"reviewer{actor_id}@example.test",
                         emp_id=f"HR{actor_id}", first_name="Riya Shah",
                         emp_type=role, circle="NHQ", is_active=True))
    db.session.flush()
    token = create_access_token(identity=str(actor_id), additional_claims={"tenant_id": tenant_id, "emp_type": role})
    return {"Authorization": f"Bearer {token}"}


def hr_approve(client, item, reviewer):
    return client.post(f"/changes/company/{item['id']}/approve", headers=reviewer,
                       json={"revision": item["revision"]})


def test_hr_can_apply_punch_correction_and_employee_can_see_actual_reviewer(case):
    client, _, _ = case
    reviewer = hr_reviewer(20)
    # HR can give the final decision even where the manager path has a second step.
    hr_reviewer(21, role="Manager")
    db.session.get(ManagerContact, 1).l2_admin_id = 21
    db.session.commit()

    day = date.today() - timedelta(days=2)
    response = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(), "sessions": [{"id": None, "punch_in": f"{day}T15:52", "punch_out": f"{day}T16:52"}],
        "reason": "The attendance punches were missing from my record.",
    })
    assert response.status_code == 201, response.json
    item = response.json["request"]
    assert Punch.query.filter_by(admin_id=2).count() == 0
    filters = {"year": day.year, "month": day.month}
    queue = client.get("/changes/company", headers=reviewer, query_string=filters).json
    assert queue["requests"][0]["can_company_approve"] is True

    result = hr_approve(client, item, reviewer)
    assert result.status_code == 200, result.json
    punch = Punch.query.filter_by(admin_id=2, punch_date=day).one()
    assert punch.today_work == "1:00:00"
    assert punch.sessions[0].closed_by == "hr"
    employee_history = client.get("/changes/mine/history", headers=headers(2), query_string=filters).json
    approved = employee_history["requests"][0]
    assert approved["status"] == "Approved"
    assert approved["history"][-1]["actor"] == 20
    assert approved["history"][-1]["actor_role"] == "HR"
    assert approved["history"][-1]["name"] == "Riya Shah"
    assert approved["history"][-1]["at"]
    assert hr_approve(client, item, reviewer).status_code == 409
    assert decide(client, item).status_code == 409


def test_hr_approval_enforces_access_tenant_payroll_and_self_review(case, monkeypatch):
    from website.models.company_setting import EmployeeModuleAccess

    client, source_id, day = case
    reviewer = hr_reviewer(20)
    read_only = hr_reviewer(21)
    cross_tenant = hr_reviewer(22, tenant_id=2)
    delegated = hr_reviewer(23, role="Employee")
    db.session.add_all([
        EmployeeModuleAccess(tenant_id=1, admin_id=21, overrides={"hr": {"mode": "view"}}),
        EmployeeModuleAccess(tenant_id=1, admin_id=23, overrides={"hr": {"mode": "manage"}}),
    ])
    db.session.commit()
    item = submit(client, source_id, day)
    for actor_headers in (headers(2), read_only, delegated):
        assert hr_approve(client, item, actor_headers).status_code == 403
    assert hr_approve(client, item, cross_tenant).status_code == 404
    filters = {"year": day.year, "month": day.month}
    queue = client.get("/changes/company", headers=read_only, query_string=filters).json
    assert not queue["requests"][0].get("can_company_approve")

    own = AttendanceChangeRequest(admin_id=20, kind="correction", source_id=0, day=day,
                                  original={}, leave_type="Correct punch times", reason="My record is missing.")
    db.session.add(own)
    db.session.commit()
    assert hr_approve(client, {"id": own.id, "revision": own.revision}, reviewer).status_code == 403

    with monkeypatch.context() as patch:
        patch.setattr("website.Human_resource._payroll_lock_error_for_leave_range", lambda *_: "Payroll is locked.")
        result = hr_approve(client, item, reviewer)
        assert result.status_code == 409, result.json
        assert "locked" in result.json["message"]
        assert db.session.get(AttendanceChangeRequest, item["id"]).status == "Pending"
        assert db.session.get(WorkFromHomeApplication, source_id).status == "Approved"

    result = hr_approve(client, item, reviewer)
    assert result.status_code == 200, result.json
    assert result.json["request"]["status"] == "Approved"
    assert db.session.get(WorkFromHomeApplication, source_id).status == "Cancelled"
    assert LeaveApplication.query.filter_by(admin_id=2, start_date=day, status="Approved").count() == 1

def test_hr_rejects_punch_correction_with_reason_and_cannot_change_final_decision(case):
    client, _, _ = case
    reviewer = hr_reviewer(20)
    read_only = hr_reviewer(21)
    from website.models.company_setting import EmployeeModuleAccess

    db.session.add(EmployeeModuleAccess(tenant_id=1, admin_id=21, overrides={"hr": {"mode": "view"}}))
    db.session.commit()

    day = date.today() - timedelta(days=2)
    created = client.post("/changes/mine/punch-correction", headers=headers(2), json={
        "day": day.isoformat(), "sessions": [{"id": None, "punch_in": f"{day}T15:52", "punch_out": f"{day}T16:52"}],
        "reason": "The work session was not captured by the clock.",
    })
    assert created.status_code == 201, created.json
    item = created.json["request"]
    url = f"/changes/company/{item['id']}/reject"
    filters = {"year": day.year, "month": day.month}

    row = client.get("/changes/company", headers=reviewer, query_string=filters).json["requests"][0]
    assert row["can_company_approve"] and row["can_company_reject"]
    assert row["company_decision_block"] is None
    row = client.get("/changes/company", headers=read_only, query_string=filters).json["requests"][0]
    assert not row["can_company_approve"] and not row["can_company_reject"]
    assert "view-only" in row["company_decision_block"]

    assert client.post(url, headers=read_only, json={"revision": item["revision"], "note": "Unverified."}).status_code == 403
    assert client.post(url, headers=reviewer, json={"revision": item["revision"]}).status_code == 400
    assert client.post(url, headers=reviewer, json={"revision": item["revision"] + 1, "note": "Unverified."}).status_code == 409
    reason = "Please verify these times against the shift record."
    result = client.post(url, headers=reviewer, json={"revision": item["revision"], "note": reason})
    assert result.status_code == 200, result.json
    assert result.json["request"]["status"] == "Rejected"
    assert Punch.query.filter_by(admin_id=2, punch_date=day).count() == 0
    assert hr_approve(client, item, reviewer).status_code == 409

    history = client.get("/changes/mine/history", headers=headers(2), query_string=filters).json["requests"][0]
    assert history["status"] == "Rejected"
    assert history["history"][-1]["actor_role"] == "HR"
    assert history["history"][-1]["name"] == "Riya Shah"
    assert history["history"][-1]["note"] == reason
    assert history["history"][-1]["at"]
