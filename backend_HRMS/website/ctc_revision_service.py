"""CTC revision snapshots and payroll-month resolution."""
from __future__ import annotations

import calendar
import json
from datetime import date, datetime

from . import db
from .models.ctc_breakup import CTCBreakup
from .models.ctc_breakup_revision import CTCBreakupRevision


def snapshot_from_row(row: CTCBreakup) -> dict:
    data = row.to_dict()
    data["effective_from"] = (
        row.effective_from.isoformat() if getattr(row, "effective_from", None) else None
    )
    return data


def save_ctc_revision(
    *,
    admin_id: int,
    effective_from: date,
    snapshot: dict,
    note: str | None = None,
    created_by_admin_id: int | None = None,
) -> CTCBreakupRevision:
    rev = CTCBreakupRevision(
        admin_id=admin_id,
        effective_from=effective_from,
        snapshot=snapshot,
        note=(note or "").strip() or None,
        created_by_admin_id=created_by_admin_id,
    )
    db.session.add(rev)
    return rev


def list_ctc_revisions(admin_id: int) -> list[dict]:
    rows = (
        CTCBreakupRevision.query.filter_by(admin_id=admin_id)
        .order_by(CTCBreakupRevision.effective_from.desc(), CTCBreakupRevision.id.desc())
        .all()
    )
    return [r.to_dict() for r in rows]


def resolve_ctc_snapshot_for_month(admin_id: int, year: int, month_num: int) -> dict | None:
    """CTC snapshot effective on the last day of the given payroll month."""
    last_day = calendar.monthrange(int(year), int(month_num))[1]
    target = date(int(year), int(month_num), last_day)

    rev = (
        CTCBreakupRevision.query.filter_by(admin_id=admin_id)
        .filter(CTCBreakupRevision.effective_from <= target)
        .order_by(CTCBreakupRevision.effective_from.desc(), CTCBreakupRevision.id.desc())
        .first()
    )
    if rev and rev.snapshot:
        return dict(rev.snapshot)

    row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    if not row:
        return None
    eff = getattr(row, "effective_from", None)
    if eff is None or eff <= target:
        return snapshot_from_row(row)
    return None


def salary_calendar(admin_id, year, month_num, *, terms=None):
    """Approved daily terms. Same-date corrections supersede earlier revisions."""
    end = date(year, month_num, calendar.monthrange(year, month_num)[1])
    return calendar_from_terms(end, terms if terms is not None else approved_terms(admin_id, end))


def approved_terms(admin_id, end):
    revisions = (CTCBreakupRevision.query.filter_by(admin_id=admin_id)
                 .filter(CTCBreakupRevision.effective_from <= end)
                 .order_by(CTCBreakupRevision.effective_from, CTCBreakupRevision.id).all())
    terms = {r.effective_from: dict(r.snapshot) for r in revisions if r.snapshot}
    live = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    if live and (live.effective_from or date.min) <= end:
        terms.setdefault(live.effective_from or date.min, snapshot_from_row(live))
    return terms


def calendar_from_terms(end, terms):
    ordered = sorted(terms)
    active = {}
    days = {}
    for day in range(1, end.day + 1):
        current = end.replace(day=day)
        while ordered and ordered[0] <= current:
            active = terms[ordered.pop(0)]
        days[current.isoformat()] = active
    return days


def previous_revision_before(admin_id: int, effective_from: date) -> dict | None:
    rev = (
        CTCBreakupRevision.query.filter_by(admin_id=admin_id)
        .filter(CTCBreakupRevision.effective_from < effective_from)
        .order_by(CTCBreakupRevision.effective_from.desc(), CTCBreakupRevision.id.desc())
        .first()
    )
    if rev and rev.snapshot:
        return dict(rev.snapshot)
    row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    if row and float(row.gross_salary or 0) > 0:
        return snapshot_from_row(row)
    return None


def parse_effective_from(val, *, strict=False) -> date:
    if val is None:
        return date.today()
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not strict:
        s = s[:10]
    try:
        if strict and (len(s) != 10 or s[4] != "-" or s[7] != "-"):
            raise ValueError
        return date.fromisoformat(s)
    except ValueError:
        if strict:
            raise ValueError("Enter a valid CTC effective date (YYYY-MM-DD).") from None
        return date.today()
