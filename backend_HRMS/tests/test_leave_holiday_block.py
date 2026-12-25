from datetime import date

from website.leave_attendence import calendar_block_for_leave_type


def test_optional_leave_not_blocked_by_calendar_helper():
    msg = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        leave_type="Optional Leave",
        tenant_id=1,
    )
    assert msg is None


def test_pl_on_mandatory_holiday_is_blocked(monkeypatch):
    d = date(2026, 8, 15)
    monkeypatch.setattr(
        "website.leave_attendence._holiday_entries",
        lambda *a, **k: {d: {"name": "INDEPENDENCE DAY", "is_optional": False}},
    )
    monkeypatch.setattr(
        "website.leave_attendence._compute_working_and_sandwich_days",
        lambda **k: (0.0, 0.0),
    )
    msg = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=d,
        end_date=d,
        leave_type="Privilege Leave",
        tenant_id=1,
    )
    assert msg is not None
    assert "public holiday" in msg.lower()
    assert "INDEPENDENCE DAY" in msg


def test_pl_on_optional_holiday_points_to_optional_leave(monkeypatch):
    d = date(2026, 3, 19)
    monkeypatch.setattr(
        "website.leave_attendence._holiday_entries",
        lambda *a, **k: {d: {"name": "GUDI PADWA", "is_optional": True}},
    )
    monkeypatch.setattr(
        "website.leave_attendence._compute_working_and_sandwich_days",
        lambda **k: (0.0, 0.0),
    )
    msg = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=d,
        end_date=d,
        leave_type="Casual Leave",
        tenant_id=1,
    )
    assert msg is not None
    assert "Optional Leave" in msg


def test_pl_on_optional_holiday_allowed_after_optional_leave_used(monkeypatch):
    d = date(2026, 3, 19)
    monkeypatch.setattr(
        "website.leave_attendence._holiday_entries",
        lambda *a, **k: {d: {"name": "GUDI PADWA", "is_optional": True}},
    )
    monkeypatch.setattr(
        "website.leave_attendence._has_optional_leave_for_year",
        lambda admin_id, year: admin_id == 2 and year == 2026,
    )
    monkeypatch.setattr(
        "website.leave_attendence._compute_working_and_sandwich_days",
        lambda **k: (1.0, 0.0),
    )
    blocked = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=d,
        end_date=d,
        leave_type="Privilege Leave",
        tenant_id=1,
        admin_id=9,
    )
    allowed = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=d,
        end_date=d,
        leave_type="Casual Leave",
        tenant_id=1,
        admin_id=2,
    )
    half_day = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=d,
        end_date=d,
        leave_type="Half Day Leave",
        tenant_id=1,
        admin_id=2,
    )
    assert blocked is not None and "Optional Leave" in blocked
    assert allowed is None
    assert half_day is None


def test_optional_holiday_counts_as_working_day_after_optional_leave(monkeypatch):
    from website.leave_attendence import _compute_working_and_sandwich_days

    d = date(2026, 3, 19)
    monkeypatch.setattr(
        "website.leave_attendence._load_holiday_sets",
        lambda *a, **k: (set(), {d}),
    )
    monkeypatch.setattr(
        "website.leave_attendence._is_weekend_non_working_for_emp",
        lambda *a, **k: False,
    )
    monkeypatch.setattr(
        "website.leave_attendence._has_optional_leave_for_year",
        lambda admin_id, year: admin_id == 2 and year == 2026,
    )
    span = dict(emp_type="Software Developer", start_date=d, end_date=d, tenant_id=1)
    assert _compute_working_and_sandwich_days(**span) == (0.0, 0.0)
    assert _compute_working_and_sandwich_days(**span, admin_id=9) == (0.0, 0.0)
    assert _compute_working_and_sandwich_days(**span, admin_id=2) == (1.0, 0.0)


def test_range_with_working_days_not_blocked(monkeypatch):
    h = date(2026, 8, 15)
    monkeypatch.setattr(
        "website.leave_attendence._holiday_entries",
        lambda *a, **k: {h: {"name": "INDEPENDENCE DAY", "is_optional": False}},
    )
    monkeypatch.setattr(
        "website.leave_attendence._compute_working_and_sandwich_days",
        lambda **k: (2.0, 1.0),
    )
    msg = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=date(2026, 8, 14),
        end_date=date(2026, 8, 17),
        leave_type="Privilege Leave",
        tenant_id=1,
    )
    assert msg is None


def test_weekend_only_range_blocked(monkeypatch):
    monkeypatch.setattr(
        "website.leave_attendence._holiday_entries",
        lambda *a, **k: {},
    )
    monkeypatch.setattr(
        "website.leave_attendence._compute_working_and_sandwich_days",
        lambda **k: (0.0, 0.0),
    )
    msg = calendar_block_for_leave_type(
        emp_type="Software Developer",
        start_date=date(2026, 8, 15),  # Saturday in 2026? helper doesn't care
        end_date=date(2026, 8, 16),
        leave_type="Privilege Leave",
        tenant_id=1,
    )
    assert msg is not None
    assert "no working days" in msg.lower()
