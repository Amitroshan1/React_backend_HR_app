"""Payroll TDS — monthly deduction from approved/submitted tax declarations + CTC."""
from __future__ import annotations

import calendar
from datetime import date
from types import SimpleNamespace
from .ctc_revision_service import resolve_ctc_snapshot_for_month
from .payroll_tax_basis import annual_basis, settled_rows, taxable_pay, withholding

from .datetime_utils import isoformat_api
from . import tax_declaration_service as tax_decl
from . import tds_settings as tds_cfg
from .commands.tds_logic import financial_year_for_date, fy_start_end, run_tds_projection
from .models.Admin_models import Admin
from .models.ctc_breakup import CTCBreakup
from .models.employee_accounts import EmployeeAccounts
from .models.monthly_payroll import MonthlyPayroll

def financial_year_for_calendar_month(year: int, month_num: int) -> str:
    return financial_year_for_date(date(int(year), int(month_num), 1))


def as_of_date_for_payroll_month(year: int, month_num: int) -> date:
    today = date.today()
    last_day = calendar.monthrange(int(year), int(month_num))[1]
    month_end = date(int(year), int(month_num), last_day)
    return max(date(int(year), int(month_num), 1), min(today, month_end))


def normalize_projection_mode(raw, *, allow_what_if: bool) -> str:
    mode = str(raw or "payroll_ready").strip().lower().replace("-", "_")
    if mode in ("what_if", "whatif", "draft"):
        return "what_if" if allow_what_if else "payroll_ready"
    return "payroll_ready"


def pending_ctc_summary(pending) -> dict | None:
    if pending is None:
        return None
    payload = pending.payload if isinstance(getattr(pending, "payload", None), dict) else {}
    return {
        "id": pending.id,
        "status": pending.status,
        "kind": pending.kind,
        "new_annual_ctc": payload.get("annual_ctc") or payload.get("annual_ctc_computed"),
    }


def employer_nps_annual_from_values(*, basic, da, include, pct) -> float:
    if not include:
        return 0.0
    from .commands.ctc_advanced_logic import nps_employer_yearly

    try:
        rate = float(pct if pct is not None else 10)
    except (TypeError, ValueError):
        rate = 10.0
    return float(
        nps_employer_yearly(
            basic_salary=float(basic or 0),
            dearness_allowance=float(da or 0),
            nps_employer_pct_of_basic=rate,
        )
    )


def employer_nps_annual_from_ctc(ctc) -> float:
    if not ctc:
        return 0.0
    return employer_nps_annual_from_values(
        basic=getattr(ctc, "basic_salary", 0),
        da=getattr(ctc, "dearness_allowance", 0),
        include=bool(getattr(ctc, "include_nps_in_ctc", False)),
        pct=getattr(ctc, "nps_employer_pct", None),
    )


def employee_dob(admin_id: int):
    from .models.emp_detail_models import Employee

    emp = Employee.query.filter_by(admin_id=admin_id).first()
    return getattr(emp, "dob", None) if emp else None


def statutory_projection_extras(tds_inputs: dict | None, amounts: dict, *, admin_id: int | None = None) -> dict:
    inputs = tds_inputs or {}
    dob = None
    if admin_id:
        dob = employee_dob(admin_id)
    return {
        "employer_nps_annual": float(amounts.get("employer_nps_annual") or 0),
        "monthly_da": float(amounts.get("monthly_da") or 0),
        "section_80d_self": float(inputs.get("section_80d_self") or 0),
        "section_80d_parents": float(inputs.get("section_80d_parents") or 0),
        "parents_senior": bool(inputs.get("parents_senior")),
        "section_80g_pct": float(inputs.get("section_80g_pct") or 50),
        "rent_periods": inputs.get("rent_periods"),
        "date_of_birth": dob,
    }


def ctc_amounts_for_projection(live, pending, mode: str) -> dict:
    """Live approved CTC unless Accounts what-if can read a pending employee_ctc payload."""
    live_da = float(getattr(live, "dearness_allowance", 0) or 0) if live else 0.0
    live_amounts = {
        "monthly_gross": float(getattr(live, "gross_salary", 0) or 0) if live else 0.0,
        "monthly_basic": float(getattr(live, "basic_salary", 0) or 0) if live else 0.0,
        "monthly_hra": float(getattr(live, "hra", 0) or 0) if live else 0.0,
        "monthly_epf": float(getattr(live, "epf", 0) or 0) if live else 0.0,
        "monthly_ptax": float(getattr(live, "ptax", 0) or 0) if live else 0.0,
        "monthly_da": live_da,
        "employer_nps_annual": employer_nps_annual_from_ctc(live),
        "ctc_basis": "approved",
    }
    if mode != "what_if" or pending is None or getattr(pending, "kind", None) != "employee_ctc":
        return live_amounts
    payload = pending.payload if isinstance(pending.payload, dict) else {}
    gross = float(payload.get("gross_salary") or 0)
    basic = float(payload.get("basic_salary") or 0)
    if gross <= 0 and basic <= 0:
        return live_amounts
    da = float(payload.get("dearness_allowance") or live_da or 0)
    include_nps = payload.get("include_nps_in_ctc")
    if include_nps is None:
        include_nps = bool(getattr(live, "include_nps_in_ctc", False)) if live else False
    return {
        "monthly_gross": gross or live_amounts["monthly_gross"],
        "monthly_basic": basic or live_amounts["monthly_basic"],
        "monthly_hra": float(payload.get("hra") or live_amounts["monthly_hra"] or 0),
        "monthly_epf": float(payload.get("epf") or live_amounts["monthly_epf"] or 0),
        "monthly_ptax": float(payload.get("ptax") or live_amounts["monthly_ptax"] or 0),
        "monthly_da": da,
        "employer_nps_annual": employer_nps_annual_from_values(
            basic=basic or live_amounts["monthly_basic"],
            da=da,
            include=bool(include_nps),
            pct=payload.get("nps_employer_pct", getattr(live, "nps_employer_pct", None) if live else None),
        ),
        "ctc_basis": "pending_what_if",
    }


def build_tds_basis(
    *,
    projection_mode: str,
    ctc_basis: str,
    declaration_source: dict | None,
    rules_version: str | None,
    pending=None,
) -> dict:
    source = declaration_source or {}
    decl_status = source.get("status")
    payroll_statuses = sorted(tds_cfg.payroll_declaration_statuses())
    return {
        "projection_mode": projection_mode,
        "ctc_basis": ctc_basis,
        "declaration_status": decl_status,
        "rules_version": rules_version,
        "payroll_would_use": {
            "ctc": "approved",
            "declaration_statuses": payroll_statuses,
            "uses_this_ctc": ctc_basis == "approved",
            "uses_this_declaration": (decl_status or "") in payroll_statuses,
        },
        "pending_ctc": pending_ctc_summary(pending),
    }


def payroll_ytd_before_month(
    admin_id: int,
    financial_year: str,
    year: int,
    month_num: int,
    *,
    exclude_payroll_id: int | None = None,
) -> tuple[float, float]:
    """Sum gross and TDS from payroll rows in FY strictly before the given month."""
    rows = [r for r in settled_rows(admin_id, financial_year)
            if (int(r.year), int(r.month_num)) < (int(year), int(month_num))
            and r.id != exclude_payroll_id]
    return sum(map(taxable_pay, rows)), sum(map(withholding, rows))


def payroll_ytd_in_financial_year(admin_id, financial_year, *, exclude_payroll_id=None):
    rows = [r for r in settled_rows(admin_id, financial_year) if r.id != exclude_payroll_id]
    return sum(map(taxable_pay, rows)), sum(map(withholding, rows))


def resolved_tds_inputs_for_payroll(
    admin_id: int,
    financial_year: str,
    profile: dict | None = None,
) -> dict:
    """
    Payroll uses approved declarations only.
    Draft/submitted/unlocked/rejected/missing → profile regime, zero investment deductions.
    """
    profile = profile or {}
    inputs = {
        "tax_regime": profile.get("tax_regime"),
        "rent_paid_annual": 0.0,
        "is_metro": False,
        "section_80c_extra": 0.0,
        "section_80d": 0.0,
        "previous_employer_taxable": 0.0,
        "previous_employer_tds": 0.0,
        "section_80ccd1b": 0.0,
        "section_24_interest": 0.0,
        "lta_exemption": 0.0,
        "section_80e": 0.0,
        "section_80g": 0.0,
        "other_deductions": 0.0,
        "other_income": 0.0,
        "new_regime_deductions": 0.0,
    }
    declaration_source = {
        "found": False,
        "status": None,
        "declaration_id": None,
        "label": "No approved tax declaration for payroll TDS.",
        "payroll_ready": False,
        "tds_basis": None,
        "submitted_at": None,
        "financial_year": tax_decl.normalize_financial_year(financial_year),
    }

    payroll_statuses = tds_cfg.payroll_declaration_statuses()
    row = tax_decl.tax_declaration_for_admin(admin_id, financial_year)
    prior = tax_decl.prior_approval(row)
    if prior:
        inputs.update(prior["inputs"])
        inputs["tax_regime"] = prior["tax_regime"]
        declaration_source.update(
            found=True, status="approved", declaration_id=row.id,
            label="Previous approval retained during amendment", payroll_ready=True,
            tds_basis=prior["basis"], amendment_status=row.status,
        )
    elif row and (row.status or "").lower() in payroll_statuses:
        ctc = CTCBreakup.query.filter_by(admin_id=admin_id).first()
        monthly_epf = float(ctc.epf or 0) if ctc else 0.0
        regime_for_rules = tax_decl.normalize_regime(row.tax_regime or inputs.get("tax_regime"))
        try:
            from .commands.tds_logic import load_tax_rules
            rules = load_tax_rules(financial_year, regime_for_rules)
        except ValueError:
            rules = {}
        decl_inputs = tax_decl.declaration_tds_inputs_for_row(
            row, monthly_epf=monthly_epf, rules=rules
        )
        inputs.update(decl_inputs)
        inputs["tax_regime"] = row.tax_regime or inputs["tax_regime"]
        status = (row.status or "").lower()
        declaration_source = {
            "found": True,
            "status": status,
            "declaration_id": row.id,
            "label": tax_decl._declaration_status_label(status),
            "payroll_ready": status == "approved",
            "tds_basis": tax_decl._tds_basis_from_row(row),
            "declaration_phase": getattr(row, "declaration_phase", None) or "provisional",
            "final_proof_status": getattr(row, "final_proof_status", None),
            "submitted_at": isoformat_api(row.submitted_at),
            "financial_year": row.financial_year,
        }

    from .commands.tds_logic import normalize_regime
    from .commands.ctc_advanced_logic import resolve_is_metro_hra

    inputs["tax_regime_source"] = "declaration" if declaration_source["found"] else "profile"
    if not declaration_source.get("found"):
        from .tax_regime_service import override_for_year
        override = override_for_year(profile, financial_year)
        if override:
            inputs["tax_regime"] = override
            inputs["tax_regime_source"] = "hr_override"
        ctc_row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
        explicit_metro = None
        if ctc_row and getattr(ctc_row, "is_metro_hra", None) is not None:
            explicit_metro = bool(ctc_row.is_metro_hra)
        inputs["is_metro"] = resolve_is_metro_hra(
            location=profile.get("location"),
            explicit=explicit_metro,
        )

    return {
        **inputs,
        "declaration_source": declaration_source,
        "regime_norm": normalize_regime(inputs.get("tax_regime")),
    }


def compute_monthly_tds_for_payroll(
    admin_id: int,
    year: int,
    month_num: int,
    *,
    exclude_payroll_id: int | None = None,
    current=None,
) -> dict:
    """Return monthly TDS amount and metadata for a payroll month."""
    snapshot = resolve_ctc_snapshot_for_month(admin_id, year, month_num)
    ctc = SimpleNamespace(**snapshot) if snapshot else None
    if not ctc or not float(ctc.gross_salary or 0):
        return {
            "monthly_tds": 0.0,
            "skipped": True,
            "reason": "no_ctc",
            "declaration_source": {"found": False, "label": "CTC not configured"},
        }

    profile_row = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    profile = profile_row.to_dict() if profile_row else {}
    admin = Admin.query.get(admin_id)

    fy = financial_year_for_calendar_month(year, month_num)
    as_of = as_of_date_for_payroll_month(year, month_num)
    tds_inputs = resolved_tds_inputs_for_payroll(admin_id, fy, profile)
    doj = None
    if profile.get("date_of_joining"):
        try:
            doj = date.fromisoformat(str(profile["date_of_joining"])[:10])
        except ValueError:
            doj = None
    if not doj and admin:
        doj = getattr(admin, "doj", None)

    basis = annual_basis(admin_id, fy, as_of, current=current, joining=doj)
    ytd_gross, ytd_tds = basis["ytd"], basis["deducted"]
    ptax_annual = basis["pt"]

    projection = run_tds_projection(
        payroll_basis=basis,
        monthly_gross=float(ctc.gross_salary or 0),
        monthly_basic=float(ctc.basic_salary or 0),
        monthly_hra=float(ctc.hra or 0),
        monthly_epf=float(ctc.epf or 0),
        tax_regime=tds_inputs.get("tax_regime"),
        financial_year=fy,
        pan=profile.get("pan"),
        date_of_joining=doj,
        ytd_gross=ytd_gross,
        ytd_tds=ytd_tds,
        previous_employer_taxable=tds_inputs.get("previous_employer_taxable") or 0,
        previous_employer_tds=tds_inputs.get("previous_employer_tds") or 0,
        rent_paid_annual=tds_inputs.get("rent_paid_annual") or 0,
        is_metro=bool(tds_inputs.get("is_metro")),
        section_80c_extra=tds_inputs.get("section_80c_extra") or 0,
        section_80d=tds_inputs.get("section_80d") or 0,
        section_80ccd1b=tds_inputs.get("section_80ccd1b") or 0,
        section_24_interest=tds_inputs.get("section_24_interest") or 0,
        lta_exemption=tds_inputs.get("lta_exemption") or 0,
        section_80e=tds_inputs.get("section_80e") or 0,
        section_80g=tds_inputs.get("section_80g") or 0,
        other_deductions=tds_inputs.get("other_deductions") or 0,
        other_income=tds_inputs.get("other_income") or 0,
        new_regime_deductions=tds_inputs.get("new_regime_deductions") or 0,
        ptax_annual=ptax_annual,
        as_of=as_of,
        **statutory_projection_extras(
            tds_inputs,
            {
                "employer_nps_annual": employer_nps_annual_from_ctc(ctc),
                "monthly_da": float(ctc.dearness_allowance or 0),
            },
            admin_id=admin_id,
        ),
    )

    monthly_tds = float(projection.get("tds", {}).get("monthly_tds") or 0)
    return {
        "monthly_tds": monthly_tds,
        "skipped": False,
        "financial_year": fy,
        "declaration_source": tds_inputs.get("declaration_source"),
        "inputs_used": {
            "tax_regime": tds_inputs.get("tax_regime"),
            "rent_paid_annual": tds_inputs.get("rent_paid_annual"),
            "is_metro": tds_inputs.get("is_metro"),
            "section_80c_extra": tds_inputs.get("section_80c_extra"),
            "section_80d": tds_inputs.get("section_80d"),
            "section_80ccd1b": tds_inputs.get("section_80ccd1b"),
            "section_24_interest": tds_inputs.get("section_24_interest"),
            "lta_exemption": tds_inputs.get("lta_exemption"),
            "section_80e": tds_inputs.get("section_80e"),
            "section_80g": tds_inputs.get("section_80g"),
            "other_deductions": tds_inputs.get("other_deductions"),
            "other_income": tds_inputs.get("other_income"),
            "new_regime_deductions": tds_inputs.get("new_regime_deductions"),
            "previous_employer_taxable": tds_inputs.get("previous_employer_taxable"),
            "previous_employer_tds": tds_inputs.get("previous_employer_tds"),
            "from_declaration": bool(tds_inputs.get("declaration_source", {}).get("found")),
            "tds_basis": tds_inputs.get("declaration_source", {}).get("tds_basis"),
        },
        "missing_months": basis.get("missing", []),
        "taxable_income": projection.get("taxable_income"),
        "deductions": projection.get("deductions", {}).get("total_exemptions"),
        "ytd_tds": projection.get("tds", {}).get("ytd_tds"),
        "excess_withheld": projection.get("tds", {}).get("excess_withheld"),
        "annual_tax": projection.get("tax", {}).get("annual_tax"),
        "remaining_tax": projection.get("tds", {}).get("remaining_tax"),
        "tds_basis": build_tds_basis(
            projection_mode="payroll_ready",
            ctc_basis="approved",
            declaration_source=tds_inputs.get("declaration_source"),
            rules_version=projection.get("rules_version"),
        ),
    }


def validate_payment(row):
    """Never release an unbalanced draft or silently pay under another year's rules."""
    from .commands.tds_logic import load_tax_rules
    fy = financial_year_for_calendar_month(int(row.year), int(row.month_num))
    if any(load_tax_rules(fy, regime).get("_fallback") for regime in ("old", "new")):
        raise ValueError(f"Install verified tax rules for {fy} before releasing payroll.")
    from .payroll_lifecycle_service import assert_no_settled_salary
    assert_no_settled_salary(row)
    from .models.payroll_opening import PayrollOpening
    if PayrollOpening.query.filter_by(admin_id=row.admin_id, period=date(int(row.year), row.month_num, 1)).filter(
            PayrollOpening.status != "rejected").first():
        raise ValueError("This month is already covered by an opening balance or awaiting review.")
    # Recheck the calculated baseline even if Accounts entered an explicit override.
    from .ctc_revision_service import salary_calendar
    terms = salary_calendar(row.admin_id, int(row.year), int(row.month_num))
    contract = sum(float(v.get("gross_salary") or 0) for v in terms.values()) / len(terms)
    if row.ctc_gross_salary is None:
        raise ValueError("Salary changed within the month. Verify daily attendance and regenerate payroll.")
    if abs(float(row.ctc_gross_salary or 0) - contract) > 0.011:
        raise ValueError("Salary changed. Regenerate payroll before approval.")
    result = compute_monthly_tds_for_payroll(row.admin_id, int(row.year), int(row.month_num), current=row)
    if result.get("missing_months"):
        raise ValueError(f"Employee {row.admin_id}: reconcile missing payroll or approve opening balances for "
                         + ", ".join(result["missing_months"]))
    expected = min(round(float(result["monthly_tds"]), 2), available_for_tds(row))
    if result.get("skipped") or abs(expected - float(row.tds_computed or 0)) > 0.009:
        raise ValueError("The payroll tax calculation has changed. Recalculate before approval.")
    due = other_deductions(row) + withholding(row)
    if due > row.total_gross_amount() + 0.005:
        raise ValueError(f"Employee {row.admin_id}: deductions exceed earnings.")
    if row.net_salary_final is None or abs(float(row.net_salary_final) - (row.total_gross_amount() - due)) > 0.005:
        raise ValueError(f"Employee {row.admin_id}: recalculate payroll before approval.")
    if withholding(row) > 0 or float(row.tds_computed or 0) > 0:
        profile = EmployeeAccounts.query.filter_by(admin_id=row.admin_id).first()
        if not profile or not (profile.to_dict().get("pan") or "").strip():
            raise ValueError(f"Employee {row.admin_id}: missing PAN. Resolve withholding before submission.")


def other_deductions(row):
    return sum(float(value or 0) for value in (row.epf_final, row.esic_final, row.ptax_final,
                                               row.lwf_final, row.loan_recovery_final))


def available_for_tds(row):
    return max(0, round(row.total_gross_amount() - other_deductions(row), 2))


def recompute_payroll_deduction_totals(row: MonthlyPayroll) -> None:
    total_gross = row.total_gross_amount()
    row.deductions_total_final = round(
        other_deductions(row)
        + float(row.tds_final if row.tds_final is not None else row.tds_computed or 0),
        2,
    )
    row.net_salary_final = round(
        max(0.0, total_gross - float(row.deductions_total_final or 0)),
        2,
    )


def apply_tds_to_payroll_row(row: MonthlyPayroll, *, overwrite_final: bool = True) -> dict:
    """Compute TDS for a payroll row and update totals."""
    try:
        year = int(row.year)
        month_num = int(row.month_num)
    except (TypeError, ValueError):
        row.tds_computed = 0.0
        if overwrite_final:
            row.tds_final = 0.0
        recompute_payroll_deduction_totals(row)
        return {"monthly_tds": 0.0, "skipped": True, "reason": "invalid_month"}

    result = compute_monthly_tds_for_payroll(
        row.admin_id,
        year,
        month_num,
        exclude_payroll_id=row.id,
        current=row,
    )
    tds_amount = min(round(float(result.get("monthly_tds") or 0), 2), available_for_tds(row))
    row.tds_computed = tds_amount
    if overwrite_final:
        row.tds_final = tds_amount
    recompute_payroll_deduction_totals(row)
    return result


def refresh_payroll_tds_final(
    row: MonthlyPayroll,
    *,
    working_days_changed: bool = False,
    requested_tds_final: float | None = None,
) -> dict:
    """
    Recompute tds_computed and set tds_final.
    Manual TDS override is kept when requested value differs from computed;
    working-days changes always refresh TDS from declaration + projection.
    """
    try:
        year = int(row.year)
        month_num = int(row.month_num)
    except (TypeError, ValueError):
        row.tds_computed = 0.0
        row.tds_final = 0.0
        recompute_payroll_deduction_totals(row)
        return {"monthly_tds": 0.0, "skipped": True, "reason": "invalid_month"}

    result = compute_monthly_tds_for_payroll(
        row.admin_id,
        year,
        month_num,
        exclude_payroll_id=row.id,
        current=row,
    )
    computed = min(round(float(result.get("monthly_tds") or 0), 2), available_for_tds(row))
    row.tds_computed = computed

    if working_days_changed or requested_tds_final is None:
        row.tds_final = computed
    elif abs(float(requested_tds_final) - computed) > 0.009:
        row.tds_final = round(float(requested_tds_final), 2)
    else:
        row.tds_final = computed

    recompute_payroll_deduction_totals(row)
    return result


def recalculate_payroll_tds_for_financial_year(admin_id: int, financial_year: str) -> int:
    """Recalculate TDS on all payroll rows in a financial year (after declaration approval)."""
    fy = tax_decl.normalize_financial_year(financial_year)
    fy_start, fy_end = fy_start_end(fy)
    updated = 0
    rows = (MonthlyPayroll.query.filter_by(admin_id=admin_id, status="draft")
            .filter(MonthlyPayroll.year.in_([str(fy_start.year), str(fy_end.year)]))
            .with_for_update().all())
    for row in rows:
        d = date(int(row.year), int(row.month_num), 1)
        if not (fy_start <= d <= fy_end):
            continue
        from .payroll_batch_service import assert_row_not_batch_frozen
        if row.status != "draft":
            continue
        try:
            assert_row_not_batch_frozen(row)
        except ValueError:
            continue
        manual = row.tds_final is not None and row.tds_final != row.tds_computed
        apply_tds_to_payroll_row(row, overwrite_final=not manual)
        updated += 1
    return updated


def payroll_tds_by_month(admin_id: int, financial_year: str) -> dict[str, float]:
    """Map YYYY-MM → TDS deducted from payroll rows in the financial year."""
    fy = tax_decl.normalize_financial_year(financial_year)
    fy_start, fy_end = fy_start_end(fy)
    out: dict[str, float] = {}
    for row in settled_rows(admin_id, fy):
        try:
            y = int(row.year)
            m = int(row.month_num)
        except (TypeError, ValueError):
            continue
        d = date(y, m, 1)
        if not (fy_start <= d <= fy_end):
            continue
        key = f"{y}-{m:02d}"
        out[key] = float(
            row.tds_final if row.tds_final is not None else row.tds_computed or 0
        )
    return out


def merge_schedule_with_payroll_actuals(
    admin_id: int,
    financial_year: str,
    schedule: list[dict],
) -> list[dict]:
    """Overlay actual payroll TDS on projection schedule for past/processed months."""
    actual_by_month = payroll_tds_by_month(admin_id, financial_year)
    merged = []
    for entry in schedule or []:
        month_key = entry.get("month")
        actual = actual_by_month.get(month_key)
        if actual is not None:
            merged.append({
                **entry,
                "tds": round(actual, 2),
                "status": "actual",
                "source": "payroll",
            })
        else:
            merged.append({
                **entry,
                "source": entry.get("status") or "projected",
            })
    return merged


def build_tds_variance_report(
    admin_id: int,
    financial_year: str,
    projection: dict,
) -> dict:
    """Declared/projected tax vs payroll TDS deducted (YTD reconciliation)."""
    fy = tax_decl.normalize_financial_year(financial_year)
    ytd_gross, ytd_tds = payroll_ytd_in_financial_year(admin_id, fy)
    annual_tax = float(projection.get("tax", {}).get("annual_tax") or 0)
    prev_tds = float(projection.get("tds", {}).get("previous_employer_tds") or 0)
    remaining_tax = float(projection.get("tds", {}).get("remaining_tax") or 0)
    monthly_tds = float(projection.get("tds", {}).get("monthly_tds") or 0)
    remaining_months = int(projection.get("tds", {}).get("remaining_months") or 0)
    projected_future_tds = round(monthly_tds * remaining_months, 2)
    total_expected_tds = round(prev_tds + ytd_tds + projected_future_tds, 2)
    variance_vs_annual = round(annual_tax - total_expected_tds, 2)
    catch_up_needed = round(max(0.0, annual_tax - prev_tds - ytd_tds), 2)

    decl_source = projection.get("declaration_source") or {}
    schedule = merge_schedule_with_payroll_actuals(
        admin_id,
        fy,
        projection.get("tds", {}).get("schedule") or [],
    )

    return {
        "financial_year": fy,
        "declaration_basis": decl_source.get("tds_basis"),
        "declaration_status": decl_source.get("status"),
        "payroll_ready": bool(decl_source.get("payroll_ready")),
        "annual_tax_projected": annual_tax,
        "taxable_income": float(projection.get("taxable_income") or 0),
        "ytd_gross_payroll": round(ytd_gross, 2),
        "ytd_tds_deducted": round(ytd_tds, 2),
        "previous_employer_tds": round(prev_tds, 2),
        "remaining_tax_liability": round(remaining_tax, 2),
        "projected_monthly_tds": monthly_tds,
        "projected_future_tds": projected_future_tds,
        "total_expected_tds_fy": total_expected_tds,
        "variance_vs_annual_tax": variance_vs_annual,
        "catch_up_tds_needed": catch_up_needed,
        "schedule": schedule,
    }
