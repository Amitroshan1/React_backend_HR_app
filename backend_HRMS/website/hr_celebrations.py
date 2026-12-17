"""HR dashboard celebrations, grouped by employee and occurrence date."""
from datetime import datetime, timedelta

from sqlalchemy import case, func, or_, select, union_all

from . import db
from .datetime_utils import IST
from .models.Admin_models import Admin
from .models.emp_detail_models import Employee
from .secure_file_service import secure_public_url_for_upload


def today_ist():
    return datetime.now(IST).date()


def _events(today, enabled, upcoming=False):
    dates = [today + timedelta(days=i) for i in (range(1, 8) if upcoming else [0])]

    def matches(column, day):
        return (db.extract("month", column) == day.month) & (db.extract("day", column) == day.day)

    # Each day yields one row per employee, even when both events coincide.
    parts = []
    for day in dates:
        birthday = matches(Employee.dob, day)
        anniversary = matches(Admin.doj, day) & (db.extract("year", Admin.doj) < day.year)
        parts.append(select(
            Admin.id.label("id"), db.literal(day.isoformat()).label("date"),
            case((birthday, 1), else_=0).label("birthday"),
            case((anniversary, day.year - db.extract("year", Admin.doj)), else_=0).label("years"),
        ).select_from(Admin).outerjoin(Employee, Employee.admin_id == Admin.id)
          .where(*enabled, or_(birthday, anniversary)))
    return (union_all(*parts) if upcoming else parts[0]).subquery()


def celebrations(today, enabled, *, summary=False, upcoming=False, kind="all", search="", page=1):
    events = _events(today, enabled, upcoming)
    c = events.c
    name = func.coalesce(func.nullif(Employee.name, ""), Admin.first_name, Admin.emp_id)
    query = db.session.query(c.id, c.date, c.birthday, c.years, name.label("name"), Admin.emp_id,
                             Admin.circle, Admin.emp_type, Admin.email, Employee.designation,
                             Employee.photo_filename).select_from(events).join(
        Admin, Admin.id == c.id).outerjoin(Employee, Employee.admin_id == c.id)
    if search:
        query = query.filter(or_(*(func.lower(field).contains(search.lower(), autoescape=True)
                                   for field in (name, Admin.emp_id, Admin.circle, Admin.emp_type, Employee.designation))))
    total, birthdays, anniversaries = query.with_entities(
        func.count(c.id), func.count(case((c.birthday == 1, 1))), func.count(case((c.years > 0, 1)))
    ).one()
    counts = dict(all=total, birthday=birthdays, anniversary=anniversaries)
    filters = {"birthday": c.birthday == 1, "anniversary": c.years > 0}
    ordered = query.order_by(c.date, name, c.id)

    def person(row):
        return dict(id=row.id, name=row.name, date=row.date, birthday=bool(row.birthday),
                    years=row.years, email=row.email, designation=row.designation, emp_id=row.emp_id,
                    department=row.emp_type, circle=row.circle,
                    photo=secure_public_url_for_upload(row.photo_filename) if row.photo_filename else "")

    result = dict(date=today.isoformat(), counts=counts)
    if summary:
        if total == 1:
            result["person"] = person(ordered.one())
        elif total:
            for key, condition in filters.items():
                if counts[key]:
                    result[key] = [dict(id=r.id, name=r.name, photo=secure_public_url_for_upload(r.photo_filename)
                                        if r.photo_filename else "") for r in ordered.filter(condition).limit(3)]
    else:
        if kind in filters:
            ordered = ordered.filter(filters[kind])
        result.update(items=[person(row) for row in ordered.offset((page - 1) * 10).limit(10)],
                      page=page, per_page=10, total=counts[kind])
    return result
