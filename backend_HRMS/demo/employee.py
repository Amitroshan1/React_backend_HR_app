"""Synthetic employee state. There is no production fallback."""
import calendar
import re
from datetime import date, datetime, timedelta
from io import BytesIO

import pytz
from flask import Response, request
from reportlab.pdfgen.canvas import Canvas

ACCESS = dict(module_access=dict.fromkeys(("admin", "hr", "account", "it", "inventory", "finance"), False),
              admin_view_only=False, company_admin_manage=False, is_platform_super_admin=False)
DENIED = (dict(success=False, message="Unavailable for this employee"), 403)
TYPES = {"Privilege Leave": "PL", "Casual Leave": "CL"}


def ok(**fields):
    return dict(success=True, **fields)


class Employee:
    probation = {"applicable": False, "show_on_dashboard": False}
    plan = dict(plan="basic", plan_label="Demo", features=["dashboard_payslip"],
                is_platform_super_admin=False)
    grant = None
    grant_until = 0

    mutable = ("balance", "rows", "history", "punch", "notes", "expires", "grant", "grant_until")

    def snapshot(self):
        return dict(today=self.day(0), **{name: getattr(self, name) for name in self.mutable})

    def __init__(self, seed, email, snapshot=None):
        self.company = seed["company"]
        self.zone = pytz.timezone(self.company["timezone"])
        self.today = date.fromisoformat(snapshot["today"]) if snapshot else datetime.now(self.zone).date()
        self.schedule = seed["schedule"]
        emp = seed["employee"]
        self.employee_seed = emp
        self.user = dict(id=emp["id"], tenant_id=self.company["id"], emp_id=emp["employee_id"],
                         name=emp["name"], first_name=emp["name"].split()[0], user_name=emp["name"],
                         email=email, emp_type="Employee", designation=emp["designation"],
                         department=emp["department"], circle=emp["location"],
                         mobile=emp.get("mobile", "0000000000"),
                         reporting_manager=emp["manager"], has_manager_access=False, photo_url=None,
                         doj=self.day(-emp["joined_days_ago"]), **ACCESS)
        self.opening = dict(PL=seed["leave_balances"]["annual"], CL=seed["leave_balances"]["sick"],
                            COMPOFF=0)
        self.balance = self.opening.copy()
        self.rows = {"leave": [], "wfh": []}
        for kind in self.rows:
            for row in seed[kind + "_requests"]:
                start = self.day(row["day_offset"])
                label = "Work From Home" if kind == "wfh" else {"annual": "Privilege Leave",
                                                               "sick": "Casual Leave"}[row["type"]]
                self.rows[kind].append(dict(id=row["id"], start_date=start,
                    end_date=self.day(row["day_offset"] + row["days"] - 1),
                    leave_type=label, status=row["status"].title(), reason=row["reason"],
                    created_at=start + "T09:00:00", deducted_days=row["days"], extra_days=0))
        self.history = {self.day(r["day_offset"]): dict(punch_in=r["in"], punch_out=r["out"])
                        for r in seed["attendance"]}
        self.punch = dict(punch_in=None, punch_out=None, has_open_session=False,
                          requires_repeat_punch_reason=False, requires_work_override_reason=False,
                          working_hours="00:00:00", sessions=[], session_attendance_date=self.day(0))
        self.holidays = [dict(id=i, holiday_date=self.day(h["day_offset"]), holiday_name=h["name"])
                         for i, h in enumerate(seed["holidays"], 1)]
        self.notes = [dict(**n, is_read=n["read"], created_at=self.day(0) + "T09:00:00")
                      for n in seed["notifications"]]
        self.news = [dict(**n, content=n["body"], created_at=self.day(0)) for n in seed["news"]]
        self.slips = []
        self.amounts = {}
        for slip in seed["payslips"]:
            year, month = divmod(self.today.year * 12 + self.today.month - 1 + slip["month_offset"], 12)
            path = f"payslips/review-{slip['id']}.pdf"
            self.slips.append(dict(id=slip["id"], month=calendar.month_name[month+1],
                                   year=year, file_path=path))
            self.amounts[path] = slip
        if snapshot:
            for name in self.mutable:
                setattr(self, name, snapshot[name])

    def day(self, offset):
        return (self.today + timedelta(days=offset)).isoformat()

    def profile(self):
        """Mirror auth.employee_profile without loading any live employee records."""
        seed = self.employee_seed
        admin = {key: self.user[key] for key in (
            "id", "first_name", "user_name", "email", "mobile", "emp_id", "doj",
            "emp_type", "circle", "reporting_manager",
        )}
        employee = {key: self.user[key] for key in (
            "name", "email", "emp_id", "mobile", "designation", "photo_url",
        )}
        # Existing installations only have the original short DEMO_EMPLOYEE record.
        defaults = dict(father_name="Kiran Patel", mother_name="Mira Patel", dob="1995-04-16",
                        marital_status="Single", gender="Prefer Not To Say",
                        emergency_mobile="0000000001", nationality="Indian", blood_group="O+")
        employee.update({key: seed.get(key, value) for key, value in defaults.items()})
        address = dict(address_line1="12 Sample Orchard Lane", city=seed["location"],
                       district=seed["location"], state="Maharashtra", pincode="411001")
        for prefix in ("present", "permanent"):
            for field, default in address.items():
                key = f"{prefix}_{field}"
                employee[key] = seed.get(key, default)
        board = seed.get("university", "Sample University")
        education = dict(id=1, qualification=seed.get("qualification", "Bachelor of Design"),
                         institution=seed.get("institution", "Sample Design College"),
                         board=board, university=board, start=seed.get("study_start", "2013-07-01"),
                         end=seed.get("study_end", "2017-05-31"), marks=seed.get("marks", "82"), doc_file=None)
        previous = dict(id=1, companyName=seed.get("previous_company", "Sample Design Studio"),
                        designation=seed.get("previous_designation", "Junior Designer"),
                        doj=self.day(-seed["joined_days_ago"]-760),
                        dateOfLeaving=self.day(-seed["joined_days_ago"]-30),
                        experienceYears="2.0", reason="Career development")
        return ok(profile=dict(admin=admin, employee=employee, education=[education],
                               previous_employment=[previous], documents=None, probation=self.probation))

    def homepage(self):
        balances = {}
        for key, name in (("PL", "pl"), ("CL", "cl"), ("COMPOFF", "comp")):
            balances[name] = self.balance[key]
            balances["total_" + name] = self.opening[key]
            balances["used_" + name] = self.opening[key] - self.balance[key]
        return ok(user=self.user, employee=self.user, punch=self.punch,
                  joining_info=dict(doj=self.user["doj"], is_joining_today=False,
                                    years_of_service=(self.today-date.fromisoformat(self.user["doj"])).days//365),
                  leave_balance=balances, managers=dict(l1=dict(name=self.user["reporting_manager"]),
                  l2=None, l3=None), last_leave=next(iter(self.rows["leave"]), None),
                  last_payslip=next(iter(self.slips), None), my_payroll_history=[],
                  profile_gaps=[], probation=self.probation, **self.plan)

    def handle(self, method, path, data, unlocked):
        if method == "POST":
            return self.update(path, data)
        if method != "GET":
            return DENIED
        if path == "api/auth/employee/homepage":
            return self.homepage()
        if path == "api/auth/employee/module-access":
            return ok(emp_type="Employee", **ACCESS)
        if path == "api/auth/workspace-subscription":
            return ok(read_only=False, **self.plan)
        if path == "api/auth/employee/profile":
            return self.profile()
        if path == "api/auth/news-feed":
            return ok(news_feed=self.news)
        if path == "api/auth/employee/geo/client-config":
            return ok(dashboard=dict(pollIntervalMs=75000), punch=dict(maxAttempts=5, timeoutMs=8000))
        if path == "api/auth/employee/location-check":
            return ok(in_range=self.schedule["remote_punch"], zone="Inside", geo_decision="INSIDE",
                      distance_meters=0, requires_reason=False, wfh_approved=True, message="Demo location")
        if path == "api/leave/attendance/summary":
            return self.attendance()
        if path == "api/HumanResource/holidays/user":
            year = request.args.get("year", self.today.year, type=int)
            return ok(year=year, circle=self.user["circle"],
                      holidays=[r for r in self.holidays if r["holiday_date"][:4] == str(year)])
        if path == "api/leave/LeaveDetails":
            return ok(summary=self.balance, applications=self.rows["leave"], next_cursor=None,
                      history_year_bounds=[self.today.year-1, self.today.year+1],
                      usage=dict(casual=self.opening["CL"]-self.balance["CL"], comp_off=0, optional_used=False))
        if path == "api/leave/wfh":
            return ok(applications=self.rows["wfh"], next_cursor=None)
        match = re.fullmatch(r"api/leave/request-details/(leave|wfh)/([0-9]+)", path)
        if match:
            for row in self.rows[match[1]]:
                if str(row["id"]) == match[2]:
                    return ok(request=dict(**row, type=row["leave_type"], decisions=[], approved_at=None,
                                           paid_days=row["deducted_days"], unpaid_days=0))
            return DENIED
        if path in ("api/notifications", "api/notifications/"):
            return ok(notifications=self.notes, next_cursor=None)
        if path == "api/notifications/unread-count":
            return ok(unread_count=sum(not n["is_read"] for n in self.notes), query_unread_count=0,
                      kyb_unread_count=0)
        history = path == f"api/accounts/payslip/history/{self.user['id']}"
        for prefix in ("api/accounts/file/", "api/files/content/"):
            if history or (path.startswith(prefix) and path[len(prefix):] in self.amounts):
                if not unlocked:
                    return dict(success=False, code="SENSITIVE_AUTH_REQUIRED",
                                message="OTP verification required"), 403
                return ok(history=self.slips) if history else self.pdf(path[len(prefix):])
        return DENIED

    def pdf(self, path):
        slip = self.amounts[path]
        period = next(s for s in self.slips if s["file_path"] == path)
        stream = BytesIO()
        page = Canvas(stream)
        page.drawString(60, 770, f"Sample payslip - {period['month']} {period['year']}")
        page.drawString(60, 730, self.company["name"] + " / " + self.user["name"])
        for i, key in enumerate(("gross", "deductions", "net")):
            page.drawString(60, 680-30*i, f"{key.title()}   {self.company['currency']} {slip[key]:,.2f}")
        page.save()
        return Response(stream.getvalue(), mimetype="application/pdf",
                        headers={"Content-Disposition": "attachment; filename=demo-payslip.pdf"})

    def attendance(self):
        month = request.args.get("month", self.today.month, type=int)
        year = request.args.get("year", self.today.year, type=int)
        if not 1 <= month <= 12 or not 1 <= year <= 9999:
            return dict(success=False, message="Invalid month"), 400
        rows = []
        for number in range(1, calendar.monthrange(year, month)[1] + 1):
            day = date(year, month, number)
            details = self.history.get(day.isoformat(), {})
            status = "Future" if day > self.today else "Absent"
            if day.isoweekday() not in self.schedule["workdays"]:
                status = "Weekly Off"
            if details:
                status = "Present"
            rows.append(dict(date=day.isoformat(), day=day.day, weekday=day.strftime("%A"),
                             status=status, details=details))
        present = sum(r["status"] == "Present" for r in rows)
        return ok(month=f"{calendar.month_name[month]} {year}", as_of=self.day(0), calendar=rows,
                  total_present_days=present, total_credited_days=present,
                  total_working_days=sum(r["status"] != "Weekly Off" for r in rows))

    def update(self, path, data):
        if path == "api/notifications/mark-read":
            ids = data.get("ids", [])
            if not isinstance(ids, list):
                return DENIED
            for note in self.notes:
                if data.get("all") or note["id"] in ids:
                    note["is_read"] = True
            return ok()
        if path in ("api/auth/employee/punch-in", "api/auth/employee/punch-out"):
            incoming = path.endswith("-in")
            key = "punch_in" if incoming else "punch_out"
            if self.punch[key] or incoming == self.punch["has_open_session"]:
                return dict(success=False, message="Invalid punch sequence"), 409
            now = datetime.now(self.zone).replace(microsecond=0)
            self.punch[key] = now.isoformat()
            self.punch["has_open_session"] = incoming
            if not incoming:
                self.punch["working_hours"] = str(now-datetime.fromisoformat(self.punch["punch_in"]))
            pair = {k: self.punch[k] for k in ("punch_in", "punch_out")}
            self.punch["sessions"] = [pair]
            self.history[self.day(0)] = pair
            return ok(message="Attendance updated", **self.punch)
        if path in ("api/leave/apply", "api/leave/wfh"):
            return self.apply("leave" if path.endswith("apply") else "wfh", data)
        match = re.fullmatch(r"api/leave/(requests|wfh)/([0-9]+)/cancel", path)
        if match:
            kind = "leave" if match[1] == "requests" else "wfh"
            for row in self.rows[kind]:
                if str(row["id"]) == match[2] and row["status"] == "Pending":
                    row["status"] = "Cancelled"
                    if kind == "leave":
                        self.balance[TYPES[row["leave_type"]]] += row["deducted_days"]
                    return ok(message="Cancelled")
        return DENIED

    def apply(self, kind, data):
        try:
            start = date.fromisoformat(data["start_date"])
            end = date.fromisoformat(data["end_date"])
        except (KeyError, TypeError, ValueError):
            return dict(success=False, message="Invalid dates"), 400
        days = (end-start).days + 1
        reason = data.get("reason")
        if (not 1 <= days <= 31 or not isinstance(reason, str) or not reason.strip()
                or len(reason) > 500 or len(self.rows[kind]) >= 100):
            return dict(success=False, message="Check dates and reason"), 400
        for rows in self.rows.values():
            if any(r["status"] != "Cancelled" and r["start_date"] <= end.isoformat()
                   and r["end_date"] >= start.isoformat() for r in rows):
                return dict(success=False, message="Overlapping request"), 409
        label = "Work From Home"
        if kind == "leave":
            label = data.get("leave_type")
            if not isinstance(label, str) or label not in TYPES or self.balance[TYPES[label]] < days:
                return dict(success=False, message="Check leave type and balance"), 400
            self.balance[TYPES[label]] -= days
        row_id = max((r["id"] for r in self.rows[kind]), default=0) + 1
        self.rows[kind].insert(0, dict(id=row_id, start_date=start.isoformat(), end_date=end.isoformat(),
            reason=reason, leave_type=label, status="Pending", deducted_days=days, extra_days=0,
            created_at=datetime.now(self.zone).isoformat()))
        return ok(id=row_id, message="Request submitted")
