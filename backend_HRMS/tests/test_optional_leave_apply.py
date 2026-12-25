"""Employee Optional Leave: holiday picker list, apply, and history reload."""
import importlib
import pkgutil
from datetime import date, timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin  # noqa: E402
from website.models.attendance import LeaveApplication, LeaveBalance  # noqa: E402
from website.models.holiday_calendar import HolidayCalendar  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402

TODAY = date.today()
YEAR = TODAY.year
NEXT_DAY = TODAY + timedelta(days=1)
UPCOMING = NEXT_DAY if NEXT_DAY.year == YEAR else TODAY
PAST_OPTIONAL = TODAY - timedelta(days=10)
if PAST_OPTIONAL.year != YEAR or PAST_OPTIONAL >= TODAY:
    PAST_OPTIONAL = None


def _next_weekday_in_year(start):
    day = start
    while day.year == YEAR and day.weekday() >= 5:
        day += timedelta(days=1)
    return day if day.year == YEAR else None


SECOND_OPTIONAL = _next_weekday_in_year(UPCOMING + timedelta(days=1))


@pytest.fixture()
def app():
    from website.leave_attendence import leave

    app = Flask("optional_leave_apply")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-optional-leave-apply-secret-32b",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(leave, url_prefix="/api/leave")

    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        db.session.add(
            Admin(
                id=2,
                tenant_id=1,
                email="emp@x.com",
                emp_id="E1",
                first_name="Alpha",
                emp_type="Engineering",
                circle="NHQ",
                is_active=True,
                is_exited=False,
                doj=date.today() - timedelta(days=400),
            )
        )
        db.session.add(
            LeaveBalance(
                admin_id=2,
                privilege_leave_balance=8,
                casual_leave_balance=6,
                compensatory_leave_balance=0,
            )
        )
        holidays = [
            HolidayCalendar(
                tenant_id=1,
                year=YEAR,
                holiday_name="UPCOMING OPTIONAL",
                holiday_date=UPCOMING,
                circle="",
                is_optional=True,
                is_active=True,
            ),
        ]
        if SECOND_OPTIONAL is not None and SECOND_OPTIONAL != UPCOMING:
            holidays.append(
                HolidayCalendar(
                    tenant_id=1,
                    year=YEAR,
                    holiday_name="SECOND OPTIONAL",
                    holiday_date=SECOND_OPTIONAL,
                    circle="",
                    is_optional=True,
                    is_active=True,
                )
            )
        if PAST_OPTIONAL is not None and PAST_OPTIONAL < TODAY:
            holidays.insert(
                0,
                HolidayCalendar(
                    tenant_id=1,
                    year=YEAR,
                    holiday_name="PAST OPTIONAL",
                    holiday_date=PAST_OPTIONAL,
                    circle="",
                    is_optional=True,
                    is_active=True,
                ),
            )
        db.session.add_all(holidays)
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _headers(app):
    with app.app_context():
        token = create_access_token(
            identity="2",
            additional_claims={"email": "emp@x.com", "emp_type": "Engineering", "tenant_id": 1},
        )
    return {"Authorization": f"Bearer {token}"}


def test_optional_holiday_picker_lists_upcoming_and_apply_succeeds(app):
    c = app.test_client()
    headers = _headers(app)

    listed = c.get(f"/api/leave/optional-holidays?year={YEAR}", headers=headers)
    assert listed.status_code == 200, listed.get_data(as_text=True)
    body = listed.get_json()
    assert body["success"] is True
    assert body["optional_leave_used"] is False
    names = [row["holiday_name"] for row in body["holidays"]]
    assert "UPCOMING OPTIONAL" in names
    assert all(row["year"] == YEAR for row in body["holidays"])
    selectable = [row["holiday_name"] for row in body["selectable_holidays"]]
    assert "UPCOMING OPTIONAL" in selectable
    if PAST_OPTIONAL is not None and PAST_OPTIONAL < TODAY:
        assert "PAST OPTIONAL" in names
        assert "PAST OPTIONAL" not in selectable

    day = UPCOMING.isoformat()
    applied = c.post(
        "/api/leave/apply",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "leave_type": "Optional Leave",
            "start_date": day,
            "end_date": day,
            "reason": f"Optional leave requested for UPCOMING OPTIONAL on {day}.",
        },
    )
    assert applied.status_code == 201, applied.get_data(as_text=True)
    assert applied.get_json()["success"] is True

    history = c.get("/api/leave/LeaveDetails", headers=headers).get_json()
    assert history["success"] is True
    assert history["usage"]["optional_used"] is True
    assert any(
        row["leave_type"] == "Optional Leave"
        and row["start_date"] == day
        and row["status"] == "Pending"
        for row in history["applications"]
    )

    after = c.get(f"/api/leave/optional-holidays?year={YEAR}", headers=headers).get_json()
    assert after["optional_leave_used"] is True
    assert after["selectable_holidays"] == []

    with app.app_context():
        saved = LeaveApplication.query.filter_by(admin_id=2, leave_type="Optional Leave").one()
        assert saved.start_date == UPCOMING
        assert saved.status == "Pending"


def test_pl_or_cl_allowed_on_later_optional_holiday_after_optional_leave_used(app):
    if SECOND_OPTIONAL is None:
        pytest.skip("Need a second optional holiday in the current year")

    c = app.test_client()
    headers = {**_headers(app), "Content-Type": "application/json"}
    later = SECOND_OPTIONAL.isoformat()

    blocked = c.post(
        "/api/leave/apply",
        headers=headers,
        json={
            "leave_type": "Casual Leave",
            "start_date": later,
            "end_date": later,
            "reason": "Need the later optional holiday off.",
        },
    )
    assert blocked.status_code == 400, blocked.get_data(as_text=True)
    assert "Optional Leave" in (blocked.get_json() or {}).get("message", "")

    first = UPCOMING.isoformat()
    applied_optional = c.post(
        "/api/leave/apply",
        headers=headers,
        json={
            "leave_type": "Optional Leave",
            "start_date": first,
            "end_date": first,
            "reason": f"Optional leave requested for UPCOMING OPTIONAL on {first}.",
        },
    )
    assert applied_optional.status_code == 201, applied_optional.get_data(as_text=True)

    allowed = c.post(
        "/api/leave/apply",
        headers=headers,
        json={
            "leave_type": "Privilege Leave",
            "start_date": later,
            "end_date": later,
            "reason": "Need the later optional holiday off.",
        },
    )
    assert allowed.status_code == 201, allowed.get_data(as_text=True)
    body = allowed.get_json()
    assert body["success"] is True
    assert float(body["deducted_days"]) == 1.0

    with app.app_context():
        saved = LeaveApplication.query.filter_by(
            admin_id=2, leave_type="Privilege Leave", start_date=SECOND_OPTIONAL
        ).one()
        assert saved.status == "Pending"
        assert float(saved.deducted_days or 0) == 1.0
        saved.status = "Approved"
        db.session.commit()

        from website.attendance_engine import load_attendance_month_context, resolve_day_status

        ctx = load_attendance_month_context(
            2, SECOND_OPTIONAL.year, SECOND_OPTIONAL.month, today=SECOND_OPTIONAL
        )
        assert ctx.paid_leave_units.get(SECOND_OPTIONAL) == 1
        assert resolve_day_status(ctx, SECOND_OPTIONAL)["status"] == "LEAVE"
