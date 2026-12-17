"""Payroll lifecycle service — loans, FnF, encashment, bank file."""
from __future__ import annotations

import calendar
from datetime import date, datetime

from .commands.payroll_lifecycle_logic import (
    bank_neft_csv_rows,
    compute_fnf_settlement,
    digits_only_account,
    leave_encashment_amount,
    loan_emi_for_month,
    parse_bank_details_text,
    years_of_service,
)
from .models.Admin_models import Admin
from .models.attendance import LeaveBalance
from .models.ctc_breakup import CTCBreakup
from .models.education import UploadDoc
from .models.employee_accounts import EmployeeAccounts
from .models.employee_salary_loan import EmployeeSalaryLoan
from .models.fnf_settlement import FnfSettlement
from .models.monthly_payroll import MonthlyPayroll
from .models.seperation import Resignation
from . import db


def active_loans_for_admin(admin_id: int) -> list[EmployeeSalaryLoan]:
    return (
        EmployeeSalaryLoan.query.filter_by(admin_id=admin_id, status="active")
        .order_by(EmployeeSalaryLoan.id.asc())
        .all()
    )


def total_loan_emi_for_month(admin_id: int) -> float:
    total = 0.0
    for loan in active_loans_for_admin(admin_id):
        total += loan_emi_for_month(
            emi_monthly=float(loan.emi_monthly or 0),
            balance_remaining=float(loan.balance_remaining or 0),
        )
    return round(total, 2)


def apply_loan_recovery_after_payroll(admin_id: int, amount: float) -> None:
    """Reduce loan balances after payroll loan recovery is finalized."""
    remaining = round(max(0.0, float(amount or 0)), 2)
    if remaining <= 0:
        return
    loans = (EmployeeSalaryLoan.query.filter_by(admin_id=admin_id, status="active")
             .order_by(EmployeeSalaryLoan.id.asc()).with_for_update().all())
    for loan in loans:
        if remaining <= 0:
            break
        bal = float(loan.balance_remaining or 0)
        if bal <= 0:
            loan.status = "closed"
            continue
        deduct = min(remaining, bal)
        loan.balance_remaining = round(bal - deduct, 2)
        remaining = round(remaining - deduct, 2)
        if loan.balance_remaining <= 0:
            loan.status = "closed"
        loan.updated_at = datetime.now()


def preview_leave_encashment(admin_id: int, *, include_cl: bool = False) -> dict:
    ctc = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    gross = float(ctc.gross_salary or 0) if ctc else 0.0
    cal_days = calendar.monthrange(date.today().year, date.today().month)[1]
    one_day = gross / float(cal_days) if cal_days > 0 else 0.0

    lb = LeaveBalance.query.filter_by(admin_id=admin_id).first()
    pl = float(lb.privilege_leave_balance or 0) if lb else 0.0
    cl = float(lb.casual_leave_balance or 0) if lb else 0.0

    enc = leave_encashment_amount(
        pl_days=pl,
        cl_days=cl,
        one_day_salary=one_day,
        include_cl=include_cl,
    )
    return {"admin_id": admin_id, **enc}


def assert_no_settled_salary(row):
    from .models.Admin_models import Admin
    db.session.query(Admin.id).filter_by(id=row.admin_id).with_for_update().first()
    first = date(int(row.year), row.month_num, 1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    for settlement in FnfSettlement.query.filter_by(admin_id=row.admin_id).filter(
            FnfSettlement.last_working_day.between(first, last), FnfSettlement.status.notin_(("draft", "superseded"))).with_for_update():
        if not (settlement.snapshot or {}).get("earnings"):
            raise ValueError("Reconcile missing settlement earnings before payroll.")
        if settlement.snapshot["earnings"].get("pending_salary", 0):
            raise ValueError("Exit salary is included in a finalized settlement. Reconcile before payroll.")


def exit_salary_state(admin_id, day):
    from .models.payroll_opening import PayrollOpening
    from .payroll_batch_service import batch_for_payroll_row, is_frozen_batch
    opening = PayrollOpening.query.filter_by(admin_id=admin_id, period=day.replace(day=1)).first()
    if opening and opening.status != "rejected":
        return "paid" if opening.status == "approved" else "pending"
    row = MonthlyPayroll.query.filter_by(admin_id=admin_id, year=str(day.year), month_num=day.month).first()
    if not row:
        return "unpaid"
    batch = batch_for_payroll_row(row)
    if row.status in ("paid", "locked"):
        return "paid"
    if batch and not any(m.payroll_id == row.id and m.included for m in batch.members):
        return "unpaid"
    if batch and batch.salary_credited_confirmed:
        return "paid"
    if is_frozen_batch(batch) or row.status == "reviewed":
        return "pending"
    return "unpaid"


def preview_fnf_settlement(
    admin_id: int,
    *,
    separation_date: date,
    last_working_day: date,
    pending_salary_days: float | None = None,
    include_cl_encashment: bool = False,
    notice_recovery_days: float = 0,
    other_deductions: float = 0,
    other_earnings: float = 0,
) -> dict:
    admin = Admin.query.get(admin_id)
    from .ctc_revision_service import salary_calendar
    ctc = salary_calendar(admin_id, last_working_day.year, last_working_day.month)[last_working_day.isoformat()]
    accounts = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    lb = LeaveBalance.query.filter_by(admin_id=admin_id).first()

    gross = float(ctc.get("gross_salary") or 0) if ctc else 0.0
    basic = float(ctc.get("basic_salary") or 0) if ctc else 0.0
    da = float(ctc.get("dearness_allowance") or 0) if ctc else 0.0
    y, m = last_working_day.year, last_working_day.month
    cal_days = calendar.monthrange(y, m)[1]
    one_day = gross / float(cal_days) if cal_days > 0 else 0.0

    salary_state = exit_salary_state(admin_id, last_working_day)
    if salary_state != "unpaid":
        pending_salary_days = 0


    doj = None
    if accounts and accounts.date_of_joining:
        doj = accounts.date_of_joining
    elif admin and admin.doj:
        doj = admin.doj

    if doj and last_working_day < doj:
        raise ValueError("The last working day cannot precede joining.")
    first_day = max(last_working_day.replace(day=1), doj) if doj else last_working_day.replace(day=1)
    maximum = (last_working_day - first_day).days + 1
    if pending_salary_days is None:
        pending_salary_days = float(maximum)
    if pending_salary_days > maximum:
        raise ValueError("Pending salary exceeds days employed in this month.")
    yrs = years_of_service(doj, last_working_day)
    loan_rec = round(
        sum(float(l.balance_remaining or 0) for l in active_loans_for_admin(admin_id)),
        2,
    )

    pl = float(lb.privilege_leave_balance or 0) if lb else 0.0
    cl = float(lb.casual_leave_balance or 0) if lb else 0.0

    settlement = compute_fnf_settlement(
        one_day_salary=one_day,
        pending_salary_days=pending_salary_days,
        pl_leave_balance=pl,
        cl_leave_balance=cl,
        include_cl_encashment=include_cl_encashment,
        basic=basic,
        dearness_allowance=da,
        years_of_service_val=yrs,
        loan_recovery=loan_rec,
        notice_recovery_days=notice_recovery_days,
        other_deductions=other_deductions,
        other_earnings=other_earnings,
    )

    settlement["salary_state"] = salary_state
    resignation = (
        Resignation.query.filter_by(admin_id=admin_id)
        .order_by(Resignation.id.desc())
        .first()
    )

    return {
        "admin_id": admin_id,
        "employee_name": (admin.first_name or admin.user_name or "") if admin else "",
        "emp_id": (admin.emp_id or "") if admin else "",
        "separation_date": separation_date.isoformat(),
        "last_working_day": last_working_day.isoformat(),
        "date_of_joining": doj.isoformat() if doj else None,
        "resignation_status": resignation.status if resignation else None,
        "settlement": settlement,
    }


def save_fnf_settlement(
    admin_id: int,
    *,
    separation_date: date,
    last_working_day: date,
    snapshot: dict,
    note: str | None,
    created_by_admin_id: int | None,
) -> FnfSettlement:
    net = float((snapshot or {}).get("net_payable") or 0)
    row = FnfSettlement(
        admin_id=admin_id,
        separation_date=separation_date,
        last_working_day=last_working_day,
        snapshot=snapshot,
        net_payable=net,
        status="draft",
        note=(note or "").strip() or None,
        created_by_admin_id=created_by_admin_id,
    )
    db.session.add(row)
    return row


def settlement_recovery(row):
    # Calculated payouts are floored at zero, including when the employee owes money.
    snapshot = row.snapshot or {}
    earnings = (snapshot.get("earnings") or {}).get("total")
    deductions = (snapshot.get("deductions") or {}).get("total")
    shortfall = float(deductions) - float(earnings) if None not in (earnings, deductions) else 0
    return round(max(0, shortfall, -float(row.net_payable or 0)), 2)


def settlement_page(page, *, drafts_only=False, queue="all", search="", year=""):
    from .tenant_context import admin_tenant_clause, get_current_tenant_id
    from .models.finance_event import FinanceEvent

    query = (db.session.query(FnfSettlement, Admin)
             .join(Admin, FnfSettlement.admin_id == Admin.id).filter(admin_tenant_clause()))
    query = query.filter(FnfSettlement.status != "superseded")
    if search:
        query = query.filter(db.or_(Admin.first_name.icontains(search, autoescape=True),
                                    Admin.emp_id.icontains(search, autoescape=True)))
    if year:
        start = int(year[:4])
        query = query.filter(FnfSettlement.last_working_day >= date(start, 4, 1),
                             FnfSettlement.last_working_day < date(start + 1, 4, 1))
    if drafts_only or queue == "drafts":
        query = query.filter(FnfSettlement.status == "draft")
    elif queue == "history":
        query = query.filter(FnfSettlement.status.in_(("paid", "settled", "completed")))
    elif queue in ("pending", "recovery"):
        query = query.filter(FnfSettlement.status == "finalized")
    query = query.order_by(FnfSettlement.id.desc())
    size = 10
    offset = (max(1, page) - 1) * size
    if queue in ("pending", "recovery") and not drafts_only:
        # Snapshots can be encrypted. Classify after ORM decryption in bounded batches.
        rows = []
        while len(rows) <= size:
            batch = query.limit(size + 1).all()
            for row, admin in batch:
                if bool(settlement_recovery(row)) != (queue == "recovery"):
                    continue
                if offset:
                    offset -= 1
                else:
                    rows.append((row, admin))
            if len(batch) <= size:
                break
            query = query.filter(FnfSettlement.id < batch[-1][0].id)
    else:
        rows = query.offset(offset).limit(size + 1).all()

    payments = {}
    closed = [row.id for row, _ in rows[:size] if row.status in ("paid", "settled", "completed")]
    if closed:
        history = FinanceEvent.query.filter_by(tenant_id=get_current_tenant_id(), kind="settlement").filter(
            FinanceEvent.record_id.in_(closed), FinanceEvent.action.in_(("paid", "closed_zero")))
        for event in history.order_by(FinanceEvent.id):
            payments[event.record_id] = dict(reference=event.reference, date=event.payment_date.isoformat()
                                              if event.payment_date else None, action=event.action)
    return dict(success=True, has_more=len(rows) > size, settlements=[
        dict(row.to_dict(), employee_name=admin.first_name, emp_id=admin.emp_id,
             recovery=settlement_recovery(row), payment=payments.get(row.id),
             open=row.status in ("draft", "finalized")) for row, admin in rows[:size]
    ])


def list_fnf_settlements(admin_id: int) -> list[dict]:
    rows = (
        FnfSettlement.query.filter_by(admin_id=admin_id)
        .order_by(FnfSettlement.id.desc())
        .all()
    )
    return [r.to_dict() for r in rows]


FNF_STATUSES = frozenset({"draft", "finalized", "paid", "settled", "completed"})


def update_fnf_settlement_status(settlement_id: int, status: str) -> FnfSettlement:
    row = FnfSettlement.query.get(settlement_id)
    if not row:
        raise ValueError("Settlement not found")
    st = (status or "").strip().lower()
    if ((row.status or "").lower(), st) not in {("draft", "finalized"), ("finalized", "paid")}:
        raise ValueError("Only drafts can be finalized. Only finalized settlements can be paid.")
    if st not in FNF_STATUSES:
        raise ValueError(f"Invalid status. Allowed: {', '.join(sorted(FNF_STATUSES))}")
    from .daily_checkout.cases import clearance, block_message
    loans = clearance(row.admin_id,lock=True)
    if loans:
        raise ValueError(block_message(loans))
    totals = row.snapshot or {}
    state = exit_salary_state(row.admin_id, row.last_working_day)
    if state == "pending":
        raise ValueError("Resolve pending exit-month payroll before settling.")
    if state == "paid" and (totals.get("earnings") or {}).get("pending_salary"):
        raise ValueError("Salary already credited. Create a new settlement preview.")
    if totals.get("salary_state", state) != state:
        raise ValueError("Payroll changed. Create a fresh settlement preview.")
    if totals.get("salary_state"):
        loan = sum(float(item.balance_remaining or 0) for item in active_loans_for_admin(row.admin_id))
        if abs(loan - float(totals["deductions"]["loan_recovery"])) > 0.005:
            raise ValueError("Loan balance changed. Recalculate the settlement.")
    if st == "paid":
        if any((totals.get(key) or {}).get("total") is None for key in ("earnings", "deductions")):
            raise ValueError("Reconcile missing settlement totals before closure.")
        earnings = float((totals.get("earnings") or {}).get("total") or 0)
        deductions = float((totals.get("deductions") or {}).get("total") or 0)
        if earnings < deductions or abs((earnings - deductions) - float(row.net_payable or 0)) > 0.005:
            raise ValueError("Reconcile the settlement totals and outstanding recoveries before payment.")
        apply_loan_recovery_after_payroll(row.admin_id, deductions and totals.get("deductions", {}).get("loan_recovery"))
    row.status = st
    return row


def get_fnf_settlement(settlement_id: int) -> FnfSettlement | None:
    return FnfSettlement.query.get(settlement_id)


def _bank_details_for_admin(admin_id: int) -> dict:
    from .pii_crypto import pii_get

    accounts = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    upload = UploadDoc.query.filter_by(admin_id=admin_id).first()
    parsed = parse_bank_details_text(
        pii_get(accounts, "bank_details") if accounts else None
    )
    acct = (
        (pii_get(upload, "bank_account_number") if upload else None)
        or parsed.get("bank_account_number")
    )
    ifsc = (
        (getattr(upload, "ifsc_code", None) if upload else None)
        or parsed.get("ifsc_code")
    )
    bank_name = parsed.get("bank_name") or ""
    return {
        "account_number": digits_only_account(acct),
        "ifsc": (ifsc or "").strip().upper(),
        "bank_name": bank_name,
    }


def build_bank_payment_file(
    *,
    year: int,
    month_num: int,
    tenant_id: int,
    circle: str | None = None,
    emp_type: str | None = None,
) -> dict:
    from .tenant_context import admin_tenant_clause

    q = (
        db.session.query(MonthlyPayroll, Admin)
        .join(Admin, Admin.id == MonthlyPayroll.admin_id)
        .filter(
            admin_tenant_clause(tenant_id),
            MonthlyPayroll.month_num == int(month_num),
            MonthlyPayroll.year == str(int(year)),
        )
    )
    if circle:
        q = q.filter(Admin.circle == circle)
    if emp_type:
        q = q.filter(Admin.emp_type == emp_type)

    from .payroll_batch_service import payroll_ready_for_compliance

    lines = []
    for payroll, admin in q.order_by(Admin.first_name.asc(), Admin.emp_id.asc()).all():
        if not payroll_ready_for_compliance(payroll):
            continue
        net = float(payroll.net_salary_final or 0)
        if net <= 0:
            continue
        bank = _bank_details_for_admin(admin.id)
        name = (admin.first_name or admin.user_name or "Employee").strip()
        lines.append({
            "beneficiary_name": name,
            "account_number": bank["account_number"],
            "ifsc": bank["ifsc"],
            "amount": round(net, 2),
            "payment_mode": "NEFT",
            "narration": f"Salary {payroll.month} {payroll.year}",
            "emp_id": (admin.emp_id or "").strip(),
            "bank_name": bank["bank_name"],
        })

    return {
        "year": year,
        "month_num": month_num,
        "month_name": calendar.month_name[month_num],
        "row_count": len(lines),
        "lines": lines,
        "csv": bank_neft_csv_rows(lines),
        "missing_bank_count": sum(1 for x in lines if not x["account_number"] or not x["ifsc"]),
    }
