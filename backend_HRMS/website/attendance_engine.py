"""
Shared attendance rules for calendar, HR 360, Excel exports, and Accounts totals.

Single source of truth for:
  - Weekend rules from the effective department schedule
  - Effective full / half-day punch thresholds
  - Mandatory vs optional holidays
  - Approved leave / WFH / pending WFH display
  - Credited working days (employee calendar summary)
  - Expected working days + absent days (Accounts payroll)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import calendar

from .models.Admin_models import Admin
from .models.attendance import LeaveApplication, Punch, WorkFromHomeApplication
from .models.holiday_calendar import HolidayCalendar

from .tenant_context import tenant_id_for_admin
from .work_schedule import DEFAULT_RULES, is_weekly_off, rules_on


def is_weekend_non_working(d: date, emp_type: str, tenant_id=None) -> bool:
    return is_weekly_off(d, emp_type, tenant_id)


def punch_work_seconds(p) -> int:
    if getattr(p, "today_work", None) and str(p.today_work).strip():
        try:
            parts = str(p.today_work).strip().split(":")
            h = int(parts[0]) if len(parts) > 0 else 0
            m = int(parts[1]) if len(parts) > 1 else 0
            sec = int(parts[2]) if len(parts) > 2 else 0
            if len(parts) <= 3 and h >= 0 and 0 <= m < 60 and 0 <= sec < 60:
                return h * 3600 + m * 60 + sec
        except (ValueError, IndexError):
            pass
    if p.punch_in and p.punch_out:
        return max(0, int((p.punch_out - p.punch_in).total_seconds()))
    return 0


def _month_end_date(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _working_days_end(year: int, month: int, today: date, last_day: date, first_day: date) -> date:
    if year == today.year and month == today.month:
        return today
    if (year, month) < (today.year, today.month):
        return last_day
    return first_day - timedelta(days=1)


def status_display_label(status: str, details: Optional[dict] = None) -> str:
    """Human-readable label aligned with employee calendar."""
    details = details or {}
    mapping = {
        "PRESENT": "Present",
        "ABSENT": "Absent",
        "LEAVE": "On Leave",
        "LEAVE_PENDING": "Leave Pending",
        "HALF_DAY": "Half Day",
        "PENDING_PUNCH_OUT": "Pending Punch Out",
        "WFH_APPROVED": "Work From Home",
        "WFH_PENDING": "WFH Pending",
        "HOLIDAY": "Public Holiday",
        "HOLIDAY_OPTIONAL": "Optional Holiday",
        "WEEKEND": "Weekend",
        "OUTSIDE_EMPLOYMENT": "Outside employment",
    }
    if status == "PRESENT" and details.get("wfh"):
        return "Work From Home"
    return mapping.get(status or "", status or "—")


@dataclass
class AttendanceMonthContext:
    admin_id: int
    emp_type: str
    year: int
    month: int
    first_day: date
    last_day: date
    today: date
    working_days_end: date
    tenant_id: Optional[int] = None
    joined: Optional[date] = None
    exited: Optional[date] = None
    rules: dict = field(default_factory=lambda: DEFAULT_RULES.copy())
    punch_map: Dict[date, Punch] = field(default_factory=dict)
    holiday_map: Dict[date, HolidayCalendar] = field(default_factory=dict)
    leaves: list = field(default_factory=list)
    wfh_apps: list = field(default_factory=list)
    paid_leave_units: Dict[date, float] = field(default_factory=dict)
    unpaid_leave_units: Dict[date, float] = field(default_factory=dict)
    optional_leave_taken: Set[date] = field(default_factory=set)
    optional_leave_used_years: dict = field(default_factory=dict, repr=False)
    worked_full_dates: Set[date] = field(default_factory=set)
    worked_half_dates: Set[date] = field(default_factory=set)
    approved_wfh_dates: Set[date] = field(default_factory=set)
    preloaded: Optional[dict] = field(default=None, repr=False)

    def is_on_leave_approved(self, d: date) -> bool:
        from .leave_two_step import counts_as_paid_on_sheet

        return any(
            lv.start_date <= d <= lv.end_date
            for lv in self.leaves
            if counts_as_paid_on_sheet(lv, self.year, self.month)
            and str(lv.leave_type or "").strip().lower() != "half day leave"
        )

    def is_on_half_day_leave_approved(self, d: date) -> bool:
        from .leave_two_step import counts_as_paid_on_sheet

        return any(
            lv.start_date <= d <= lv.end_date
            for lv in self.leaves
            if counts_as_paid_on_sheet(lv, self.year, self.month)
            and str(lv.leave_type or "").strip().lower() == "half day leave"
        )

    def is_wfh_approved(self, d: date) -> bool:
        return d in self.approved_wfh_dates

    def is_wfh_pending(self, d: date) -> bool:
        return any(
            wfh.start_date <= d <= wfh.end_date
            for wfh in self.wfh_apps
            if str(wfh.status or "").strip().lower() == "pending"
        )

    def employed(self, d: date) -> bool:
        return (not self.joined or d >= self.joined) and (not self.exited or d <= self.exited)

    def is_calendar_working_day(self, d: date) -> bool:
        if not self.employed(d):
            return False
        holiday = self.holiday_map.get(d)
        is_mandatory = bool(holiday) and not bool(getattr(holiday, "is_optional", False))
        return (not is_weekend_non_working(d, self.emp_type, self.tenant_id)) and (not is_mandatory)

    def optional_leave_used_for_year(self, year: int) -> bool:
        if year not in self.optional_leave_used_years:
            from .leave_attendence import _has_optional_leave_for_year

            self.optional_leave_used_years[year] = _has_optional_leave_for_year(self.admin_id, year)
        return bool(self.optional_leave_used_years[year])

    def is_sandwich_non_working(self, d: date) -> bool:
        holiday = self.holiday_map.get(d)
        if holiday:
            if getattr(holiday, "is_optional", False) and self.optional_leave_used_for_year(d.year):
                return is_weekend_non_working(d, self.emp_type, self.tenant_id)
            return True
        return is_weekend_non_working(d, self.emp_type, self.tenant_id)

    @property
    def mandatory_holidays(self) -> Set[date]:
        return {
            h.holiday_date
            for h in self.holiday_map.values()
            if not getattr(h, "is_optional", False)
        }

    @property
    def optional_holidays(self) -> Set[date]:
        return {
            h.holiday_date
            for h in self.holiday_map.values()
            if getattr(h, "is_optional", False)
        }


def preload_attendance(ids, first, last, include_pending=False):
    """Batch scoped employees and include the edges of adjoining weekends."""
    from .circle_transfer_utils import preload_circle_history

    history = preload_circle_history(ids)
    grouped = {key: ([], [], [], history.get(key, [])) for key in ids}
    if not grouped:
        return grouped
    first = max(date.min + timedelta(days=3), first) - timedelta(days=3)
    last = min(date.max - timedelta(days=3), last) + timedelta(days=3)
    for punch in Punch.query.filter(Punch.admin_id.in_(ids), Punch.punch_date.between(first, last)):
        grouped[punch.admin_id][0].append(punch)
    statuses = ["Approved", "Pending", "L1 Approved", "Greyed Out"] if include_pending else ["Approved"]
    for index, model in enumerate((LeaveApplication, WorkFromHomeApplication), 1):
        for row in model.query.filter(model.admin_id.in_(ids), model.status.in_(statuses),
                                      model.start_date <= last, model.end_date >= first):
            grouped[row.admin_id][index].append(row)
    return grouped


def load_attendance_month_context(
    admin_id: int,
    year: int,
    month: int,
    emp_type: Optional[str] = None,
    *,
    include_pending: bool = True,
    today: Optional[date] = None,
    preloaded=None,
) -> AttendanceMonthContext:
    """Load punches, leaves, WFH, holidays and precompute month totals inputs."""
    admin = Admin.query.get(admin_id)
    if emp_type is None:
        emp_type = (admin.emp_type or "").strip() if admin else ""

    today = today or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    first_day = date(year, month, 1)
    last_day = _month_end_date(year, month)
    working_days_end = _working_days_end(year, month, today, last_day, first_day)

    grouped = preloaded if preloaded is not None else preload_attendance([admin_id], first_day, last_day, include_pending)
    punches, leaves, wfh_apps, history = grouped[admin_id]
    punch_map = {p.punch_date: p for p in punches if first_day <= p.punch_date <= last_day}
    leaves = [lv for lv in leaves if lv.start_date <= last_day and lv.end_date >= first_day]
    wfh_apps = [w for w in wfh_apps if w.start_date <= last_day and w.end_date >= first_day]
    from .holiday_resolver import holiday_map_for_admin_span

    # A leave spanning months consumes its paid quota across the original dates.
    span_start = min([first_day] + [lv.start_date for lv in leaves if lv.status == "Approved"])
    span_end = max([last_day] + [lv.end_date for lv in leaves if lv.status == "Approved"])
    holiday_map = holiday_map_for_admin_span(admin, span_start, span_end, history=history) if admin else {}

    ctx = AttendanceMonthContext(
        admin_id=admin_id,
        preloaded=grouped,
        emp_type=emp_type,
        year=year,
        month=month,
        first_day=first_day,
        last_day=last_day,
        today=today,
        working_days_end=working_days_end,
        tenant_id=tenant_id_for_admin(admin) if admin else None,
        joined=admin.doj if admin else None,
        exited=admin.exit_date if admin else None,
        punch_map=punch_map,
        holiday_map=holiday_map,
        leaves=leaves,
        wfh_apps=wfh_apps,
    )

    ctx.rules = rules_on(first_day, ctx.tenant_id)
    _process_leave_units(ctx)
    ctx.holiday_map = {d: h for d, h in holiday_map.items() if first_day <= d <= last_day}
    _process_punch_dates(ctx)
    _process_wfh_dates(ctx)
    return ctx


def _add_unit(store: dict, day: date, unit: float) -> None:
    store[day] = min(1.0, float(store.get(day, 0.0) or 0.0) + float(unit))


def _leave_working_and_sandwich_days(ctx: AttendanceMonthContext, start_d: date, end_d: date):
    if not start_d or not end_d or end_d < start_d:
        return [], []
    all_days = []
    cur = start_d
    while cur <= end_d:
        all_days.append(cur)
        cur += timedelta(days=1)
    working = [d for d in all_days if not ctx.is_sandwich_non_working(d)]
    if not working:
        return [], []
    working_set = set(working)
    sandwich = [d for d in all_days if working[0] < d < working[-1] and d not in working_set]
    return working, sandwich


def _process_leave_units(ctx: AttendanceMonthContext) -> None:
    """Paid/unpaid leave units for credited-days summary (calendar card)."""
    from .leave_two_step import counts_as_paid_on_sheet

    approved_leaves = [
        lv for lv in ctx.leaves if counts_as_paid_on_sheet(lv, ctx.year, ctx.month)
    ]

    def _consume_days(days, paid_quota, unpaid_quota, unit_default=1.0, is_half_day=False):
        paid_left = float(paid_quota)
        unpaid_left = float(unpaid_quota)
        for day in days:
            unit = 0.5 if is_half_day else unit_default
            use_paid = 0.0
            use_unpaid = 0.0

            if paid_left + 1e-9 >= unit:
                use_paid = unit
                paid_left -= unit
            elif unpaid_left + 1e-9 >= unit:
                use_unpaid = unit
                unpaid_left -= unit
            else:
                use_paid = max(0.0, paid_left)
                use_unpaid = max(0.0, min(unpaid_left, unit - use_paid))
                paid_left = 0.0
                unpaid_left = max(0.0, unpaid_left - use_unpaid)

            if use_paid > 0:
                _add_unit(ctx.paid_leave_units, day, use_paid)
            if use_unpaid > 0:
                _add_unit(ctx.unpaid_leave_units, day, use_unpaid)

            if is_half_day:
                break
        return paid_left, unpaid_left

    for lv in approved_leaves:
        if not lv.start_date or not lv.end_date:
            continue
        if lv.end_date < ctx.first_day or lv.start_date > ctx.working_days_end:
            continue

        leave_type = str(lv.leave_type or "").strip()
        is_half_day = leave_type.lower() == "half day leave"
        leave_working, leave_sandwich = _leave_working_and_sandwich_days(
            ctx, lv.start_date, lv.end_date
        )

        requested_paid = float(getattr(lv, "requested_deducted_days", None) or 0.0)
        deducted_total = float(lv.deducted_days or 0.0)
        sandwich_pl = float(getattr(lv, "sandwich_pl_days", None) or 0.0)
        extra = float(lv.extra_days or 0.0)

        if leave_type == "Optional Leave":
            d = max(lv.start_date, ctx.first_day)
            d_end = min(lv.end_date, ctx.working_days_end)
            while d <= d_end:
                holiday = ctx.holiday_map.get(d)
                if holiday and bool(getattr(holiday, "is_optional", False)):
                    ctx.optional_leave_taken.add(d)
                d += timedelta(days=1)
            continue

        if is_half_day:
            paid = 0.0 if extra >= 0.5 else 0.5
            unpaid = 0.5 if extra >= 0.5 else 0.0
            days = [lv.start_date] if lv.start_date else []
            _consume_days(days, paid, unpaid, unit_default=0.5, is_half_day=True)
            continue

        if leave_type == "Privilege Leave":
            paid = deducted_total if deducted_total > 0 else requested_paid
            unpaid = extra
            ordered = sorted(set(leave_working + leave_sandwich))
            if paid <= 0 and unpaid <= 0 and ordered:
                paid = float(len(ordered))
            _consume_days(ordered, paid, unpaid)
            continue

        working_paid = requested_paid if requested_paid > 0 else max(0.0, deducted_total - sandwich_pl)
        if working_paid <= 0 and leave_working and extra <= 0 and sandwich_pl <= 0:
            working_paid = float(len(leave_working))

        _, unpaid_after_working = _consume_days(leave_working, working_paid, extra)
        _consume_days(leave_sandwich, sandwich_pl, unpaid_after_working)


def _process_punch_dates(ctx: AttendanceMonthContext) -> None:
    for p in ctx.punch_map.values():
        if not p.punch_in or not p.punch_out:
            continue
        if p.punch_date < ctx.first_day or p.punch_date > ctx.working_days_end:
            continue
        secs = punch_work_seconds(p)
        if secs >= ctx.rules["full_hours"] * 3600:
            ctx.worked_full_dates.add(p.punch_date)
        elif secs >= ctx.rules["half_hours"] * 3600:
            ctx.worked_half_dates.add(p.punch_date)


def _process_wfh_dates(ctx: AttendanceMonthContext) -> None:
    for wfh in ctx.wfh_apps:
        if str(wfh.status or "").strip().lower() != "approved":
            continue
        d = max(wfh.start_date, ctx.first_day)
        d_end = min(wfh.end_date, ctx.working_days_end)
        while d <= d_end:
            ctx.approved_wfh_dates.add(d)
            d += timedelta(days=1)


def resolve_day_status(ctx: AttendanceMonthContext, current_day: date) -> dict:
    """Return calendar-compatible {status, details} for one day."""
    day_status = {"status": None, "details": {}}
    punch = ctx.punch_map.get(current_day)
    holiday = ctx.holiday_map.get(current_day)
    is_future = current_day > ctx.today

    if not ctx.employed(current_day):
        return {"status": "OUTSIDE_EMPLOYMENT", "details": {}}
    if punch:
        if not punch.punch_in or not punch.punch_out:
            day_status["status"] = "PENDING_PUNCH_OUT"
        else:
            work_seconds = punch_work_seconds(punch)
            day_status["status"] = (
                "PRESENT" if work_seconds >= ctx.rules["full_hours"] * 3600 else
                "HALF_DAY" if work_seconds >= ctx.rules["half_hours"] * 3600 else "ABSENT"
            )

        if getattr(punch, "is_wfh", False) or ctx.is_wfh_approved(current_day):
            day_status["details"]["wfh"] = True
            if ctx.is_wfh_approved(current_day) and day_status["status"] == "ABSENT":
                day_status["status"] = "WFH_APPROVED"
        if not is_future and ctx.is_wfh_pending(current_day):
            day_status["details"]["wfh_pending"] = True

        def _fmt_time(t):
            if t is None:
                return None
            return t.strftime("%H:%M:%S") if hasattr(t, "strftime") else str(t)

        day_status["details"].update({
            "punch_in": _fmt_time(punch.punch_in),
            "punch_out": _fmt_time(punch.punch_out),
            "work_hours": str(punch.today_work) if punch.today_work else None,
        })
        if holiday:
            day_status["details"]["holiday_name"] = holiday.holiday_name
            day_status["details"]["worked_on_holiday"] = True
        if ctx.is_on_leave_approved(current_day):
            day_status["details"]["worked_on_leave"] = True
        if ctx.is_on_half_day_leave_approved(current_day):
            day_status["details"]["half_day_leave"] = True

    elif holiday:
        optional = bool(holiday.is_optional)
        paid_leave = ctx.is_on_leave_approved(current_day) or ctx.is_on_half_day_leave_approved(current_day)
        if optional and paid_leave and current_day not in ctx.optional_leave_taken:
            day_status["status"] = "LEAVE"
            day_status["details"]["holiday_name"] = holiday.holiday_name
            day_status["details"]["is_optional"] = True
            if ctx.is_on_half_day_leave_approved(current_day):
                day_status["details"]["half_day_leave"] = True
        else:
            day_status["status"] = "HOLIDAY_OPTIONAL" if optional else "HOLIDAY"
            day_status["details"]["holiday_name"] = holiday.holiday_name
            day_status["details"]["is_optional"] = optional

    elif is_weekend_non_working(current_day, ctx.emp_type, ctx.tenant_id):
        day_status["status"] = "WEEKEND"

    elif is_future:
        if ctx.is_wfh_approved(current_day):
            day_status["status"] = "WFH_APPROVED"
            day_status["details"]["wfh"] = True
        elif ctx.is_on_leave_approved(current_day):
            day_status["status"] = "LEAVE"
        else:
            day_status["status"] = "ABSENT"
    else:
        if ctx.is_wfh_approved(current_day):
            day_status["status"] = "WFH_APPROVED"
            day_status["details"]["wfh"] = True
        elif ctx.is_wfh_pending(current_day):
            day_status["status"] = "WFH_PENDING"
            day_status["details"]["wfh_pending"] = True
        elif ctx.is_on_leave_approved(current_day):
            day_status["status"] = "LEAVE"
        elif ctx.is_on_half_day_leave_approved(current_day):
            day_status["status"] = "LEAVE"
            day_status["details"]["half_day_leave"] = True
        else:
            day_status["status"] = "ABSENT"

    if day_status["details"].get("wfh") and ctx.is_on_half_day_leave_approved(current_day):
        day_status["details"]["half_day_leave"] = True

    return day_status


def build_month_calendar(ctx: AttendanceMonthContext) -> list:
    calendar_data = []
    current_day = ctx.first_day
    while current_day <= ctx.last_day:
        resolved = resolve_day_status(ctx, current_day)
        calendar_data.append({
            "date": current_day.isoformat(),
            "day": current_day.day,
            "weekday": current_day.strftime("%A"),
            "status": resolved["status"],
            "details": resolved.get("details") or {},
        })
        current_day += timedelta(days=1)
    return calendar_data


def _sandwiched(ctx, day, adjacent):
    """Only deduct weekly offs surrounded by completed absence dates."""
    if not ctx.rules["sandwich"]:
        return False
    friday = day - timedelta(days=day.weekday() - 4)
    monday = friday + timedelta(days=3)
    if monday > ctx.today or not ctx.employed(friday) or not ctx.employed(monday):
        return False
    for offset in range(4):
        d = friday + timedelta(days=offset)
        month = ctx
        if not ctx.first_day <= d <= ctx.last_day:
            if d.month not in adjacent:
                adjacent[d.month] = load_attendance_month_context(
                    ctx.admin_id, d.year, d.month, emp_type=ctx.emp_type, today=ctx.today,
                    include_pending=False, preloaded=ctx.preloaded
                )
            month = adjacent[d.month]
        if d in month.worked_full_dates or d in month.worked_half_dates or d in month.approved_wfh_dates:
            return False
        if d in month.mandatory_holidays or d in month.optional_leave_taken:
            return False
        if not ctx.rules["sandwich_paid_leave"] and month.paid_leave_units.get(d, 0) > 0:
            return False
        if d == ctx.today and month.unpaid_leave_units.get(d, 0) < 1:
            return False
    return True


def attendance_breakdown(ctx):
    """One row per elapsed employment date. Credits are mutually exclusive and capped at one."""
    from .work_schedule import dates_in_span

    rows, adjacent = [], {}
    rules = ctx.rules
    for d in dates_in_span(ctx.first_day, min(ctx.working_days_end, ctx.last_day)):
        if not ctx.employed(d):
            continue
        punch = ctx.punch_map.get(d)
        closed = bool(punch and punch.punch_in and punch.punch_out)
        # today_work retains completed sessions even when the next session is open.
        seconds = max(0, punch_work_seconds(punch)) if punch and punch.punch_in else 0
        off = is_weekly_off(d, ctx.emp_type, ctx.tenant_id)
        holiday = d in ctx.mandatory_holidays
        optional = d in ctx.optional_leave_taken
        unpaid = min(1.0, ctx.unpaid_leave_units.get(d, 0.0))
        paid = min(1.0 - unpaid, ctx.paid_leave_units.get(d, 0.0))
        pending = bool(punch and not closed)
        worked = leave = weekly = holiday_pay = penalty = provisional = 0.0
        scheduled = not off and not holiday
        if off or holiday or optional:
            if off and (rules["paid_weekly_off"] or not (holiday or optional)):
                label = "Weekly off" if rules["paid_weekly_off"] else "Unpaid weekly off"
                weekly = (1 - unpaid) if rules["paid_weekly_off"] else 0
                if weekly and _sandwiched(ctx, d, adjacent):
                    penalty, weekly = weekly, 0
                    label = "Weekend deduction"
            else:
                label = "Optional leave" if optional else "Public holiday"
                if not optional and not rules["paid_holiday"]:
                    label = "Unpaid public holiday"
                holiday_pay = (1 - unpaid) if optional or rules["paid_holiday"] else 0
        else:
            wfh = d in ctx.approved_wfh_dates
            credit = 1 if wfh or d in ctx.worked_full_dates else 0.5 if d in ctx.worked_half_dates else 0
            leave = paid
            worked = min(credit, 1 - unpaid - leave)
            if worked:
                label = "WFH" if wfh else "Present" if worked == 1 else "Half day"
                if leave:
                    label += " + paid leave"
            elif leave:
                label = "Paid leave" if leave == 1 else "Half-day leave"
            elif unpaid:
                label = "Unpaid leave"
            elif pending:
                label = "Pending punch out"
            elif closed:
                label = "Below minimum hours"
            elif d == ctx.today:
                label = "In progress"
            else:
                label = "Absent"
            if d == ctx.today and not closed:
                provisional = max(0, 1 - worked - leave - unpaid)
        payable = worked + leave + weekly + holiday_pay
        if unpaid and (off or holiday):
            label += " · Unpaid leave"
        rows.append(dict(date=d.isoformat(), status=label, scheduled=scheduled, seconds=seconds,
                         worked=worked, leave=leave, weekly_off=weekly, holiday=holiday_pay,
                         sandwich=penalty, unpaid=unpaid, pending=pending, provisional=provisional,
                         payable=payable, lop=max(0, 1 - payable - provisional)))
    totals = {key: round(sum(row[key] for row in rows), 2) for key in (
        "scheduled", "worked", "leave", "weekly_off", "holiday", "sandwich", "unpaid",
        "pending", "provisional", "payable", "lop", "seconds"
    )}
    totals["scheduled_seconds"] = sum(row["seconds"] for row in rows if row["scheduled"])
    totals["target_seconds"] = int(totals["scheduled"] * rules["target_hours"] * 3600)
    # A lack of punches must never shrink the employee's monthly schedule.
    totals["month_scheduled_days"] = sum(
        ctx.is_calendar_working_day(day) for day in dates_in_span(ctx.first_day, ctx.last_day)
    )
    totals["month_target_seconds"] = int(totals["month_scheduled_days"] * rules["target_hours"] * 3600)
    return dict(totals=totals, days=rows, rules=rules, as_of=min(ctx.today, ctx.last_day).isoformat())


def calculate_credited_working_days(ctx: AttendanceMonthContext) -> Tuple[float, float]:
    totals = attendance_breakdown(ctx)["totals"]
    return totals["worked"] + totals["leave"], totals["unpaid"]


def calculate_accounts_totals(ctx: AttendanceMonthContext) -> Tuple[float, float]:
    rows = [row for row in attendance_breakdown(ctx)["days"]
            if row["scheduled"] and row["status"] != "Optional leave"]
    return float(len(rows)), sum(row["lop"] for row in rows)


def load_context_for_month(admin_id: int, year: int, month: int, emp_type: Optional[str] = None):
    """Convenience alias used by utility/HR modules."""
    return load_attendance_month_context(admin_id, year, month, emp_type=emp_type)
