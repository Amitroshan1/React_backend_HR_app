"""Employee Leave and WFH history is bounded and details are owner-scoped."""
from datetime import date, datetime, timedelta

from website.datetime_utils import IST

from test_attendance_changes import case, decide, headers, submit  # noqa: F401
from test_shared_db_multitenancy_manager_module import app  # noqa: F401
from website import db
from website.leave_attendence import leave
from website.models.attendance import AttendanceChangeRequest, LeaveApplication, WorkFromHomeApplication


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


def test_details_include_applied_conversion_without_exposing_other_requests(app, case):
    client, source_id, day = case
    app.register_blueprint(leave, url_prefix="/leave")
    change = submit(client, source_id, day)
    decision = decide(client, change)
    assert decision.status_code == 200, decision.json
    assert decision.json["request"]["status"] == "Approved"
    conversion = LeaveApplication.query.filter_by(admin_id=2, start_date=day, status="Approved").one()

    db.session.add(AttendanceChangeRequest(
        admin_id=2, kind="correction", source_id=source_id, day=day, original={},
        leave_type="Punch correction", reason="Separate request", status="Rejected",
    ))
    db.session.commit()

    url = f"/leave/request-details/wfh/{source_id}"
    assert client.get(url).status_code == 401
    for actor, tenant in ((1, 1), (4, 2), (2, 2)):
        assert client.get(url, headers=headers(actor, tenant)).status_code == 404
    request = client.get(url, headers=headers(2)).json["request"]
    assert request["status"] == "Cancelled"
    assert request["decisions"] == []
    assert len(request["changes"]) == 1
    actual = request["changes"][0]
    assert actual["start_date"] == actual["end_date"] == day.isoformat()
    assert actual["outcome"] == "Casual Leave"
    assert actual["status"] == "Approved"
    assert actual["decisions"][-1]["name"]
    assert actual["decisions"][-1]["at"]

    result = client.get(f"/leave/request-details/leave/{conversion.id}", headers=headers(2)).json["request"]
    assert result["status"] == "Approved"
    assert result["decisions"][0]["name"] == actual["decisions"][-1]["name"]
    assert result["changes"][0]["id"] == actual["id"]
