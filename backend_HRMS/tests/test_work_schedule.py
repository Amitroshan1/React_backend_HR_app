from datetime import date, datetime
from io import BytesIO

import pytest
from flask_jwt_extended import create_access_token
from openpyxl import load_workbook
from pypdf import PdfReader

from test_shared_db_multitenancy_manager_module import app  # noqa: F401
from website import db, work_schedule
from website.attendance_engine import load_attendance_month_context, resolve_day_status
from website.leave_attendence import _compute_working_and_sandwich_days
from website.models.Admin_models import Admin
from website.models.attendance import LeaveApplication, Punch, WorkFromHomeApplication
from website.models.holiday_calendar import HolidayCalendar
from website.models.master_data import MasterData
from website.models.monthly_payroll import MonthlyPayroll
from website.models.payroll_batch import PayrollBatch, PayrollBatchMember
from website.utility import calculate_actual_working_days_Accounts, calculate_month_summary


API = "/api/admin/work-schedule"


def headers(admin_id, tenant_id=1, emp_type="Engineering"):
    return {"Authorization": "Bearer " + create_access_token(
        identity=str(admin_id), additional_claims={"tenant_id": tenant_id, "emp_type": emp_type},
    )}


@pytest.fixture()
def schedule_client(app, monkeypatch):
    from website.Admin import admin_bp
    from website.Accounts import Accounts
    from website.leave_attendence import leave

    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    app.register_blueprint(leave, url_prefix="/api/leave")
    monkeypatch.setattr(work_schedule, "_next_month", lambda: date(2025, 2, 1))
    db.session.get(Admin, 1).emp_type = "Admin"
    db.session.get(Admin, 3).emp_type = "Admin"
    db.session.add(MasterData(tenant_id=1, master_type="department", name="Research"))
    db.session.commit()
    return app.test_client()


def proposed(client, actor, **departments):
    data = client.get(API, headers=actor).get_json()
    return {"version": data["version"], "effective_month": data["effective_month"],
            "departments": {row["key"]: departments.get(row["key"], row["working"]) for row in data["departments"]}}


@pytest.mark.parametrize("working,offs", [(False, 4), (True, 2)])
def test_employee_day_credits_through_today(schedule_client, monkeypatch, working, offs):
    from website import leave_attendence

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 14, 12, tzinfo=tz)

    monkeypatch.setattr(leave_attendence, "datetime", Clock)
    c = schedule_client
    owner = headers(1, emp_type="Admin")
    draft = proposed(c, owner, engineering=working)
    draft["effective_month"] = "2026-12"
    assert c.put(API, headers=owner, json=draft).status_code == 200
    employee = db.session.get(Admin, 2)
    employee.doj = date(2026, 12, 1)
    # Sunday work contributes hours once. Monday is still pending.
    for day in (1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 14):
        db.session.add(Punch(admin_id=2, punch_date=date(2026, 12, day),
                             punch_in=datetime(2026, 12, day, 9),
                             punch_out=datetime(2026, 12, day, 18) if day != 14 else None))
    db.session.commit()

    def summary(month):
        response = c.get(f"/api/leave/attendance/summary?month={month}&year=2026", headers=headers(2))
        assert response.status_code == 200
        return response.get_json()

    data = summary(12)
    assert data == summary(12)
    assert data["as_of"] == "2026-12-14"
    assert data["total_working_days"] == 9
    assert data["credited_weekly_off_days"] == offs
    assert data["total_credited_days"] == 9 + offs
    assert data["scheduled_working_days"] == (27 if working else 23)
    assert data["expected_work_hours"] == ("243:00:00" if working else "207:00:00")
    assert data["actual_work_hours"] == "90:00:00"
    assert summary(11)["total_credited_days"] == 0
    assert data["calendar"][13]["status"] == "PENDING_PUNCH_OUT"


def test_preview_and_save_are_company_scoped_and_effective_dated(schedule_client):
    c = schedule_client
    owner = headers(1, emp_type="Admin")
    other = headers(3, tenant_id=2, emp_type="Admin")
    assert c.get(API, headers=headers(2)).status_code == 403
    draft = proposed(c, owner, engineering=True)
    assert "research" in draft["departments"]
    assert "research" not in proposed(c, other)["departments"]
    db.session.add(LeaveApplication(admin_id=2, leave_type="Casual Leave", reason="Existing application",
                                    start_date=date(2025, 2, 7), end_date=date(2025, 2, 10), status="Approved"))
    db.session.commit()
    review = c.put(API, headers=owner, json={**draft, "preview": True})
    preview = review.get_json()["preview"]
    assert preview["saturdays"] == 4
    assert preview["changed"] == ["Engineering"]
    assert preview["approved_leave_count"] == 1
    assert preview["approved_leave"][0]["emp_id"] == "E1"
    assert c.get(API, headers=owner).get_json()["version"] == 0
    saved = c.put(API, headers=owner, json=draft)
    assert saved.status_code == 200, saved.get_json()
    assert c.put(API, headers=owner, json=draft).status_code == 400
    assert not work_schedule.saturday_working(date(2025, 1, 25), "Engineering", 1)
    assert work_schedule.saturday_working(date(2025, 2, 8), " Engineering ", 1)
    assert not work_schedule.saturday_working(date(2025, 2, 8), "Engineering", 2)
    assert LeaveApplication.query.filter_by(reason="Existing application").one().status == "Approved"


def test_frozen_payroll_moves_the_first_available_month(schedule_client):
    c = schedule_client
    owner = headers(1, emp_type="Admin")
    draft = proposed(c, owner)
    db.session.add(PayrollBatch(tenant_id=1, circle="NHQ", emp_type="Engineering", month="February",
                               month_num=2, year="2025", status="approved"))
    db.session.add(MonthlyPayroll(admin_id=2, month="Legacy", month_num=0, year="2099", status="locked"))
    db.session.add(MonthlyPayroll(admin_id=2, month="Legacy", month_num=2, year="20XX", status="locked"))
    db.session.commit()
    assert c.put(API, headers=owner, json=draft).status_code == 400
    assert c.get(API, headers=owner).get_json()["effective_month"] == "2025-03"
    assert c.get(API, headers=headers(3, tenant_id=2, emp_type="Admin")).get_json()["effective_month"] == "2025-02"


def test_attendance_leave_excel_and_payroll_share_the_schedule(schedule_client, monkeypatch):
    c = schedule_client
    owner = headers(1, emp_type="Admin")
    other = headers(3, tenant_id=2, emp_type="Admin")
    assert c.put(API, headers=owner, json=proposed(c, owner, engineering=True)).status_code == 200
    assert c.put(API, headers=other, json=proposed(c, other, engineering=False)).status_code == 200
    start, end = date(2025, 2, 1), date(2025, 2, 28)
    saturday = date(2025, 2, 8)
    for tenant_id, expected in ((1, 24), (2, 20)):
        assert sum(not work_schedule.is_weekly_off(d, "Engineering", tenant_id)
                   for d in work_schedule.dates_in_span(start, end)) == expected
    for tenant_id in (1, 2):
        db.session.add(HolidayCalendar(tenant_id=tenant_id, year=2025, holiday_name="Public Holiday",
                                       holiday_date=date(2025, 2, 1)))
    db.session.commit()
    for employee_id, expected_days in ((2, 23), (4, 20)):
        context = load_attendance_month_context(employee_id, 2025, 2, today=end)
        assert sum(context.is_calendar_working_day(d) for d in work_schedule.dates_in_span(start, end)) == expected_days
        assert resolve_day_status(context, saturday)["status"] == ("ABSENT" if employee_id == 2 else "WEEKEND")
        assert resolve_day_status(context, start)["status"] == "HOLIDAY"
        summary = calculate_month_summary(employee_id, 2025, 2)
        assert summary["scheduled_days"] == expected_days
        assert summary["expected_scheduled_hours"] == expected_days * 9
        db.session.add(WorkFromHomeApplication(admin_id=employee_id, start_date=start, end_date=end,
                                              reason="Approved attendance for scheduled days", status="Approved"))
    db.session.commit()
    assert calculate_actual_working_days_Accounts(2, "Engineering", 2025, 2) == 28
    assert calculate_actual_working_days_Accounts(4, "Engineering", 2025, 2) == 28
    for employee_id, tenant_id in ((2, 1), (4, 2)):
        result = c.get("/api/leave/attendance/summary?month=2&year=2025", headers=headers(employee_id, tenant_id))
        assert result.status_code == 200, result.get_json()
        assert result.get_json()["scheduled_working_days"] == (23 if tenant_id == 1 else 20)
        export = c.get("/api/leave/attendance/download?month=2025-02", headers=headers(employee_id, tenant_id))
        assert export.status_code == 200, export.get_json()
        assert "spreadsheet" in export.content_type
        sheet = load_workbook(BytesIO(export.data), read_only=True).worksheets[0]
        assert any(
            str(row[0]).startswith("Scheduled Working Days") and row[1] == (23 if tenant_id == 1 else 20)
            for row in sheet.values
        )

    friday, monday = date(2025, 2, 7), date(2025, 2, 10)
    assert _compute_working_and_sandwich_days(emp_type="Engineering", start_date=friday, end_date=monday, tenant_id=1) == (3, 1)
    assert _compute_working_and_sandwich_days(emp_type="Engineering", start_date=friday, end_date=monday, tenant_id=2) == (2, 2)
    blocked = c.post("/api/leave/wfh", headers=headers(4, 2), json={
        "start_date": saturday.isoformat(), "end_date": saturday.isoformat(), "reason": "Weekend request",
    })
    assert blocked.status_code == 400
    assert "scheduled workday" in blocked.get_json()["message"]

    # One missed working Saturday reduces payable days. The same Saturday off does not.
    for employee_id in (2, 4):
        original = WorkFromHomeApplication.query.filter_by(admin_id=employee_id, start_date=start).one()
        original.end_date = date(2025, 2, 7)
        db.session.add(WorkFromHomeApplication(admin_id=employee_id, start_date=date(2025, 2, 9), end_date=end,
                                              reason="Remaining scheduled days", status="Approved"))
    db.session.commit()
    assert calculate_actual_working_days_Accounts(2, "Engineering", 2025, 2) == 27
    assert calculate_actual_working_days_Accounts(4, "Engineering", 2025, 2) == 28

    # The payslip uses the issued batch department even if the employee later moves.
    payroll = MonthlyPayroll(admin_id=2, month="February", month_num=2, year="2025",
                             calendar_days=28, actual_working_days=27, status="locked")
    batch = PayrollBatch(tenant_id=1, circle="NHQ", emp_type="Engineering", month="February",
                         month_num=2, year="2025", status="payslips_issued")
    db.session.add(PayrollBatchMember(batch=batch, payroll=payroll, admin_id=2))
    db.session.get(Admin, 2).emp_type = "Research"
    db.session.commit()
    from website import Accounts as accounts_module
    monkeypatch.setattr(accounts_module, "require_sensitive_for_employee", lambda *_: None)
    slip = c.get(f"/api/accounts/payroll/{payroll.id}/download", headers=owner)
    assert slip.status_code == 200, slip.get_json()
    content = PdfReader(BytesIO(slip.data)).pages[0].extract_text()
    assert "Weekly Off\n4 Days" in content
