"""Employee Leave and WFH history is bounded and details are owner-scoped."""
from datetime import date, datetime, timedelta

import pytest

from website.datetime_utils import IST

from test_attendance_changes import case, decide, headers, submit  # noqa: F401
from test_shared_db_multitenancy_manager_module import app  # noqa: F401
from website import db
from website.leave_attendence import leave
from website.leave_two_step import record_request_decision
from website.models.attendance import LeaveApplication, WorkFromHomeApplication


def test_employee_histories_limit_rows_and_keep_older_month_filter(app, case):
    client, _, day = case
    app.register_blueprint(leave, url_prefix="/leave")
    older = date(day.year - 1, 1, 10)
    records = {LeaveApplication: [], WorkFromHomeApplication: []}
    db.session.query(WorkFromHomeApplication).delete()
    for index in range(9):
        for model in (LeaveApplication, WorkFromHomeApplication):
            period = older if index == 0 else day
            row = model(admin_id=2, start_date=period, end_date=period, reason="Test",
                        status="Pending", created_at=datetime(2025, 1, 1) + timedelta(days=index))
            if model is LeaveApplication:
                row.leave_type = "Casual Leave"
            records[model].append(row)
            db.session.add(row)
    current_month = datetime.now(IST).date().replace(day=1)
    db.session.add(LeaveApplication(
        admin_id=2, leave_type="Compensatory Leave", start_date=current_month, end_date=current_month,
        reason="Older request that still counts toward the limit", status="Approved", created_at=datetime(2024, 1, 1),
    ))
    db.session.commit()

    for endpoint, model in (("/leave/LeaveDetails", LeaveApplication), ("/leave/wfh", WorkFromHomeApplication)):
        response = client.get(endpoint, headers=headers(2))
        assert response.status_code == 200, response.json
        rows = response.json["applications"]
        assert len(rows) == 7
        assert [row["id"] for row in rows] == [row.id for row in records[model][:1:-1]]

    response = client.get("/leave/LeaveDetails", query_string={"year": older.year, "month": 1}, headers=headers(2))
    assert [row["id"] for row in response.json["applications"]] == [records[LeaveApplication][0].id]
    assert response.json["usage"]["comp_off"] == 1
    assert client.get("/leave/LeaveDetails?year=2025&month=13", headers=headers(2)).status_code == 400


@pytest.mark.parametrize(("path", "model"), [
    ("/leave/LeaveDetails", LeaveApplication),
    ("/leave/wfh", WorkFromHomeApplication),
])
def test_history_cursor_pages_preserve_order_and_employee_scope(app, case, path, model):
    client, _, day = case
    app.register_blueprint(leave, url_prefix="/leave")
    db.session.query(model).delete()
    stamp = datetime(2026, 6, 2, 10, 0, 0, 123456)
    options = {"leave_type": "Casual Leave"} if model is LeaveApplication else {}
    rows = [model(admin_id=2, start_date=day, end_date=day, reason="History", created_at=stamp, **options)
            for _ in range(16)]
    db.session.add_all(rows)
    db.session.add(model(admin_id=4, start_date=day, end_date=day, reason="Another employee",
                         created_at=stamp, **options))
    filters = {}
    if model is LeaveApplication:
        filters = {"year": day.year, "month": day.month}
        outside = day.replace(day=1) - timedelta(days=1)
        db.session.add(model(admin_id=2, start_date=outside, end_date=outside, reason="Other month",
                             created_at=stamp, **options))
    db.session.commit()
    expected = [row.id for row in reversed(rows)]

    def page(cursor=None):
        params = {**filters, **({"before": cursor} if cursor else {})}
        response = client.get(path, query_string=params, headers=headers(2))
        assert response.status_code == 200, response.json
        return [row["id"] for row in response.json["applications"]], response.json["next_cursor"]

    first, cursor = page()
    assert first == expected[:7]
    assert cursor
    db.session.add(model(admin_id=2, start_date=day, end_date=day, reason="New submission",
                         created_at=stamp + timedelta(minutes=1), **options))
    db.session.commit()
    second, cursor = page(cursor)
    assert second == expected[7:14]
    assert cursor
    third, cursor = page(cursor)
    assert third == expected[14:]
    assert cursor is None
    assert client.get(path, query_string={"before": "invalid"}, headers=headers(2)).status_code == 400


def test_request_details_keep_their_own_approval_history_after_conversion(app, case):
    client, source_id, day = case
    app.register_blueprint(leave, url_prefix="/leave")
    change = submit(client, source_id, day)
    decision = decide(client, change)
    assert decision.status_code == 200, decision.json
    assert decision.json["request"]["status"] == "Approved"
    conversion = LeaveApplication.query.filter_by(admin_id=2, start_date=day, status="Approved").one()

    url = f"/leave/request-details/wfh/{source_id}"
    assert client.get(url).status_code == 401
    for actor, tenant in ((1, 1), (4, 2), (2, 2)):
        assert client.get(url, headers=headers(actor, tenant)).status_code == 404
    request = client.get(url, headers=headers(2)).json["request"]
    assert request["status"] == "Cancelled"
    assert request["decisions"] == []
    assert "changes" not in request

    result = client.get(f"/leave/request-details/leave/{conversion.id}", headers=headers(2)).json["request"]
    assert result["status"] == "Approved"
    approval, = result["decisions"]
    assert approval["name"] == decision.json["request"]["history"][-1]["name"]
    assert approval["at"] == result["approved_at"]
    assert "changes" not in result


def test_request_details_scope_history_to_kind_and_request_id(app, case):
    client, _, day = case
    app.register_blueprint(leave, url_prefix="/leave")
    stamp = datetime(2026, 6, 2, 10)
    shared = dict(admin_id=2, start_date=day, end_date=day, reason="Original request", status="Approved")
    leave_row = LeaveApplication(id=20, leave_type="Casual Leave", **shared)
    wfh_row = WorkFromHomeApplication(id=20, **shared)
    legacy_wfh = WorkFromHomeApplication(id=21, **shared)
    for row, reviewer in ((leave_row, "Leave reviewer"), (wfh_row, "WFH reviewer")):
        row.final_approved_at = stamp
        record_request_decision(row, reviewer, "approve", "L1", stamp=stamp)
    db.session.add_all([leave_row, wfh_row, legacy_wfh])
    db.session.commit()

    for kind, reviewer in (("leave", "Leave reviewer"), ("wfh", "WFH reviewer")):
        response = client.get(f"/leave/request-details/{kind}/20", headers=headers(2))
        assert response.status_code == 200, response.json
        detail = response.json["request"]
        approval, = detail["decisions"]
        assert approval["name"] == reviewer
        assert approval["at"] == detail["approved_at"]
        assert detail["start_date"] == day.isoformat()

    legacy = client.get("/leave/request-details/wfh/21", headers=headers(2)).json["request"]
    assert legacy["status"] == "Approved"
    assert legacy["decisions"] == []
    assert legacy["approved_at"] is None
