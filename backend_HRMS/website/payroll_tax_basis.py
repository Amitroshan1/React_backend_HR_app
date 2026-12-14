"""One tax-year ledger for withholding, previews and certificate reconciliation."""
import calendar
from datetime import date

from .commands.tds_logic import fy_start_end
from .ctc_revision_service import approved_terms, salary_calendar
from .models.monthly_payroll import MonthlyPayroll
from .models.payroll_batch import PayrollBatch, PayrollBatchMember


def settled_rows(admin_id, fy):
    start, end = fy_start_end(fy)
    rows = (MonthlyPayroll.query
            .outerjoin(PayrollBatchMember, PayrollBatchMember.payroll_id == MonthlyPayroll.id)
            .outerjoin(PayrollBatch, PayrollBatch.id == PayrollBatchMember.batch_id)
            .filter(MonthlyPayroll.admin_id == admin_id,
                    MonthlyPayroll.year.in_([str(start.year), str(end.year)]))
            .filter(((PayrollBatchMember.id.is_(None)) & MonthlyPayroll.status.in_(("paid", "locked"))) |
                    (PayrollBatchMember.included.is_(True) & PayrollBatch.salary_credited_confirmed.is_(True))))
    actual = [r for r in rows if start <= date(int(r.year), int(r.month_num), 1) <= end]
    from .models.payroll_opening import PayrollOpening
    from types import SimpleNamespace
    periods = {(int(r.year), r.month_num) for r in actual}
    for opening in PayrollOpening.query.filter_by(admin_id=admin_id, status="approved").filter(
            PayrollOpening.period.between(start, end)).all():
        period = opening.period
        if (period.year, period.month) in periods:
            raise ValueError("Duplicate opening and paid payroll for " + str(period)[:7])
        values = opening.amounts()
        actual.append(SimpleNamespace(
            id=-opening.id, admin_id=admin_id, year=str(period.year), month_num=period.month,
            gross_salary_for_month=values["gross"], epf_final=values["pf"], ptax_final=values["pt"],
            tds_final=values["tds"], tds_computed=values["tds"], status="paid", opening=True))
    return actual


def taxable_pay(row):
    # Reimbursements are separate expense repayments. Ordinary in-service
    # encashment, taxable arrears and bonus are included exactly once.
    return round(sum(float(getattr(row, field, 0) or 0) for field in (
        "gross_salary_for_month", "arrears_gross_final", "leave_encashment_final",
        "statutory_bonus_final")), 2)


def withholding(row):
    return float(row.tds_final if row.tds_final is not None else row.tds_computed or 0)


def annual_basis(admin_id, fy, as_of, *, current=None, joining=None, scenario=None):
    from .models.Admin_models import Admin
    from . import db
    from .commands.ctc_advanced_logic import nps_employer_monthly
    employee = db.session.get(Admin, admin_id)
    exit_day = getattr(employee, "exit_date", None)
    start, end = fy_start_end(fy)
    cutoff = as_of.replace(day=1)
    settled = {date(int(r.year), int(r.month_num), 1): r for r in settled_rows(admin_id, fy)}
    terms = approved_terms(admin_id, end)
    gross = pt = epf = basic = hra = da = ytd = deducted = 0.0
    epf_paid = employer_nps = 0.0
    hra_months = {}
    remaining = []
    missing = []
    for i in range(12):
        month = date(start.year + (i + 3) // 12, (i + 3) % 12 + 1, 1)
        days = calendar.monthrange(month.year, month.month)[1]
        if month not in settled and ((joining and month.replace(day=days) < joining) or (exit_day and month > exit_day)):
            continue
        row = settled.get(month)
        if row is not None:
            epf_paid += float(row.epf_final or 0)
            ytd += taxable_pay(row)
            deducted += withholding(row)
        elif month >= cutoff:
            if current is not None and month == cutoff:
                row = current
        elif cutoff > end:
            missing.append(month.isoformat()[:7])
            continue
        period = salary_calendar(admin_id, month.year, month.month, terms=terms)
        if scenario and month >= cutoff:
            period = dict.fromkeys(period, scenario)
        if joining:
            period = {k: v for k, v in period.items() if k >= joining.isoformat()[:10]}
        if exit_day:
            period = {k: v for k, v in period.items() if k <= exit_day.isoformat()[:10]}

        def average(key):
            return sum(float(v.get(key) or 0) for v in period.values()) / days
        salary = average("gross_salary")
        if month < cutoff and row is None and (salary or joining):
            missing.append(month.isoformat()[:7])
            # Keep the same forecast before and after the first credit. Release requires actual history.
        if month >= cutoff and month not in settled and (salary or row is not None):
            remaining.append(month.isoformat()[:7])
        if row is not None:
            gross += taxable_pay(row)
            pt += float(row.ptax_final or 0)
            epf += float(row.epf_final or 0)
            factor = float(row.gross_salary_for_month or 0) / salary if salary else 0
        else:
            gross += salary
            epf += average("epf")
            last = period[max(period)] if period else {}
            tax = float(last.get("ptax") or 0)
            if last.get("ptax_state") == "MH" and tax in (200, 300):
                tax = 300 if month.month == 2 else 200
            pt += tax
            factor = 1
        employer_nps += factor * sum(
            float(v.get("employer_nps_monthly") or 0) if "employer_nps_monthly" in v else
            nps_employer_monthly(basic_salary=v.get("basic_salary") or 0,
                                 dearness_allowance=v.get("dearness_allowance") or 0,
                                 nps_employer_pct_of_basic=v.get("nps_employer_pct") if v.get("nps_employer_pct") is not None else 10)
            for v in period.values() if v.get("include_nps_in_ctc") or "employer_nps_monthly" in v
        ) / days
        hra_months[month.isoformat()[:7]] = {
            "basic": average("basic_salary") * factor, "hra": average("hra") * factor,
        }
        basic += average("basic_salary") * factor
        hra += average("hra") * factor
        da += average("dearness_allowance") * factor
    return dict(hra_months=hra_months, epf_paid=round(epf_paid, 2), employer_nps=round(employer_nps, 2),
                gross=round(gross, 2), ytd=round(ytd, 2), deducted=round(deducted, 2),
                pt=round(pt, 2), epf=round(epf, 2), basic=round(basic, 2), hra=round(hra, 2),
                da=round(da, 2), remaining=remaining, missing=missing)
