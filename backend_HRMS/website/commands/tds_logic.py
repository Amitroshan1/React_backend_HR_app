"""
Indian salary TDS projection (s.392 / erstwhile s.192) — pure functions, no Flask.

Rules are loaded from JSON per financial year + regime so Accounts can update
when government slabs change without rewriting core logic.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any

_RULES_DIR = Path(__file__).resolve().parent.parent / "data" / "tax_rules"

FY_MONTH_ORDER = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]


def _round0(x: float) -> float:
    return float(round(x))


def _round2(x: float) -> float:
    return float(round(x, 2))


def normalize_regime(tax_regime: str | None) -> str:
    s = (tax_regime or "").strip().lower()
    if "old" in s:
        return "old"
    if "new" in s:
        return "new"
    return "new"


def financial_year_for_date(d: date | None = None) -> str:
    d = d or date.today()
    if d.month >= 4:
        return f"{d.year}-{str(d.year + 1)[-2:]}"
    return f"{d.year - 1}-{str(d.year)[-2:]}"


def fy_start_end(financial_year: str) -> tuple[date, date]:
    parts = str(financial_year).strip().split("-")
    if len(parts) != 2 or not parts[0].isdigit():
        y = date.today().year
        start_year = y if date.today().month >= 4 else y - 1
    else:
        start_year = int(parts[0])
    start = date(start_year, 4, 1)
    end = date(start_year + 1, 3, 31)
    return start, end


def months_remaining_in_fy(
    financial_year: str,
    as_of: date | None = None,
) -> int:
    as_of = as_of or date.today()
    fy_start, fy_end = fy_start_end(financial_year)
    if as_of < fy_start:
        return 12
    if as_of > fy_end:
        return 0
    as_of_month = date(as_of.year, as_of.month, 1)
    count = 0
    for m in FY_MONTH_ORDER:
        y = fy_start.year if m >= 4 else fy_start.year + 1
        month_start = date(y, m, 1)
        if fy_start <= month_start <= fy_end and month_start >= as_of_month:
            count += 1
    return max(count, 1)


def load_tax_rules(financial_year: str, regime: str) -> dict[str, Any]:
    regime_key = normalize_regime(regime)
    fy_compact = str(financial_year).strip()
    # Try exact file e.g. 2025-26_new.json
    candidates = [
        _RULES_DIR / f"{fy_compact}_{regime_key}.json",
    ]
    # Also try 4-digit start only
    if "-" in fy_compact:
        start = fy_compact.split("-")[0]
        candidates.append(_RULES_DIR / f"{start}-{str(int(start) + 1)[-2:]}_{regime_key}.json")

    for path in candidates:
        if path.is_file():
            with open(path, encoding="utf-8") as f:
                return json.load(f)

    # Fallback to latest bundled rules for regime
    fallback = sorted(_RULES_DIR.glob(f"*_{regime_key}.json"))
    if fallback:
        with open(fallback[-1], encoding="utf-8") as f:
            data = json.load(f)
            data["_fallback"] = True
            return data

    raise ValueError(f"No tax rules found for FY {financial_year} regime {regime_key}")


def list_available_tax_rules() -> list[dict[str, str]]:
    out = []
    for path in sorted(_RULES_DIR.glob("*.json")):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out.append({
            "financial_year": data.get("financial_year"),
            "regime": data.get("regime"),
            "label": data.get("label"),
            "file": path.name,
        })
    return out


def compute_hra_exemption(
    *,
    basic_annual: float,
    hra_annual: float,
    rent_paid_annual: float = 0,
    is_metro: bool = False,
    rules: dict | None = None,
) -> float:
    if hra_annual <= 0:
        return 0.0
    metro_pct = float((rules or {}).get("hra_metro_pct", 50))
    non_metro_pct = float((rules or {}).get("hra_non_metro_pct", 40))
    pct = metro_pct if is_metro else non_metro_pct
    actual_hra = max(0.0, hra_annual)
    rent_minus_10pct_basic = max(0.0, rent_paid_annual - 0.10 * basic_annual)
    pct_of_basic = basic_annual * (pct / 100.0)
    return _round2(min(actual_hra, rent_minus_10pct_basic, pct_of_basic))


def compute_tax_on_slabs(taxable: float, slabs: list[dict]) -> tuple[float, list[dict]]:
    taxable = max(0.0, float(taxable))
    tax = 0.0
    prev = 0.0
    breakdown = []
    for slab in slabs:
        limit = slab.get("upto")
        rate = float(slab.get("rate", 0))
        if limit is None:
            band = max(0.0, taxable - prev)
            slab_tax = band * (rate / 100.0)
            if band > 0:
                breakdown.append({
                    "from": _round2(prev),
                    "to": None,
                    "rate_pct": rate,
                    "taxable_in_band": _round2(band),
                    "tax": _round2(slab_tax),
                })
            tax += slab_tax
            break
        limit_f = float(limit)
        if taxable <= prev:
            break
        upper = min(taxable, limit_f)
        band = max(0.0, upper - prev)
        slab_tax = band * (rate / 100.0)
        if band > 0:
            breakdown.append({
                "from": _round2(prev),
                "to": _round2(limit_f),
                "rate_pct": rate,
                "taxable_in_band": _round2(band),
                "tax": _round2(slab_tax),
            })
        tax += slab_tax
        prev = limit_f
    return _round2(tax), breakdown


def age_years(date_of_birth: date | None, as_of: date | None = None) -> int | None:
    if not date_of_birth:
        return None
    as_of = as_of or date.today()
    years = as_of.year - date_of_birth.year
    if (as_of.month, as_of.day) < (date_of_birth.month, date_of_birth.day):
        years -= 1
    return max(years, 0)


def resolve_slabs(rules: dict, age: int | None = None) -> list[dict]:
    if age is not None and age >= 80 and rules.get("slabs_super_senior"):
        return rules["slabs_super_senior"]
    if age is not None and age >= 60 and rules.get("slabs_senior"):
        return rules["slabs_senior"]
    return rules.get("slabs") or []


def _tax_after_rebate_only(taxable: float, rules: dict, slabs: list[dict]) -> tuple[float, float, float, list[dict]]:
    base_tax, slab_breakdown = compute_tax_on_slabs(taxable, slabs)
    rebate_cfg = rules.get("rebate_87a") or {}
    income_limit = float(rebate_cfg.get("income_limit", 0))
    max_rebate = float(rebate_cfg.get("max_rebate", 0))
    rebate = min(base_tax, max_rebate) if taxable <= income_limit else 0.0
    tax_after = max(0.0, base_tax - rebate)
    marginal = 0.0
    if (
        taxable > income_limit
        and income_limit > 0
        and rebate_cfg.get("marginal_relief", True)
    ):
        tax_at_limit, _ = compute_tax_on_slabs(income_limit, slabs)
        tax_at_limit = max(0.0, tax_at_limit - min(tax_at_limit, max_rebate))
        capped = tax_at_limit + (taxable - income_limit)
        if tax_after > capped:
            marginal = _round2(tax_after - capped)
            tax_after = capped
            rebate = _round2(rebate + marginal)
    return _round2(base_tax), _round2(rebate), _round2(tax_after), slab_breakdown


def compute_surcharge(taxable: float, tax_after_rebate: float, rules: dict, slabs: list[dict]) -> tuple[float, float]:
    bands = rules.get("surcharge") or []
    if not bands or tax_after_rebate <= 0:
        return 0.0, 0.0
    ordered = sorted(bands, key=lambda b: float(b.get("above", 0)))
    rate = 0.0
    threshold = 0.0
    for band in ordered:
        above = float(band.get("above", 0))
        if taxable > above:
            rate = float(band.get("rate", 0))
            threshold = above
    if rate <= 0:
        return 0.0, 0.0
    surcharge = _round2(tax_after_rebate * rate / 100.0)
    _, _, tax_at_threshold, _ = _tax_after_rebate_only(threshold, rules, slabs)
    prev_rate = 0.0
    for band in ordered:
        above = float(band.get("above", 0))
        if above < threshold:
            prev_rate = float(band.get("rate", 0))
    surcharge_at_threshold = _round2(tax_at_threshold * prev_rate / 100.0)
    max_allowed = tax_at_threshold + surcharge_at_threshold + (taxable - threshold)
    if tax_after_rebate + surcharge > max_allowed:
        surcharge = max(0.0, _round2(max_allowed - tax_after_rebate))
    return surcharge, rate


def compute_annual_tax(taxable_income: float, rules: dict, age: int | None = None) -> dict[str, Any]:
    taxable = max(0.0, float(taxable_income))
    slabs = resolve_slabs(rules, age)
    base_tax, rebate, tax_after_rebate, slab_breakdown = _tax_after_rebate_only(taxable, rules, slabs)
    surcharge, surcharge_rate = compute_surcharge(taxable, tax_after_rebate, rules, slabs)
    cess_pct = float(rules.get("cess_pct", 4))
    cess_base = tax_after_rebate + surcharge
    cess = _round2(cess_base * (cess_pct / 100.0))
    annual_tax = _round2(cess_base + cess)

    return {
        "taxable_income": _round2(taxable),
        "tax_before_rebate": _round2(base_tax),
        "rebate_87a": rebate,
        "tax_after_rebate": _round2(tax_after_rebate),
        "surcharge": surcharge,
        "surcharge_rate_pct": surcharge_rate,
        "cess_pct": cess_pct,
        "cess": cess,
        "annual_tax": annual_tax,
        "slab_breakdown": slab_breakdown,
        "age_years": age,
    }


def project_annual_gross(
    *,
    monthly_gross: float,
    financial_year: str,
    date_of_joining: date | None = None,
    ytd_gross: float = 0,
    as_of: date | None = None,
) -> dict[str, float]:
    as_of = as_of or date.today()
    fy_start, fy_end = fy_start_end(financial_year)
    monthly = max(0.0, float(monthly_gross))

    if ytd_gross > 0:
        remaining = months_remaining_in_fy(financial_year, as_of)
        projected = ytd_gross + monthly * remaining
        return {
            "monthly_gross": _round2(monthly),
            "ytd_gross": _round2(ytd_gross),
            "months_remaining": remaining,
            "projected_annual_gross": _round2(projected),
        }

    months_in_fy = 12
    if date_of_joining:
        doj = date_of_joining
        if doj > fy_end:
            months_in_fy = 0
        elif doj > fy_start:
            count = 0
            for m in FY_MONTH_ORDER:
                y = fy_start.year if m >= 4 else fy_start.year + 1
                month_start = date(y, m, 1)
                if month_start >= date(doj.year, doj.month, 1) and month_start <= fy_end:
                    count += 1
            months_in_fy = max(count, 0)

    projected = monthly * months_in_fy
    return {
        "monthly_gross": _round2(monthly),
        "ytd_gross": _round2(ytd_gross),
        "months_in_fy": months_in_fy,
        "projected_annual_gross": _round2(projected),
    }


def run_tds_projection(
    *,
    monthly_gross: float,
    monthly_basic: float,
    monthly_hra: float,
    monthly_epf: float,
    tax_regime: str | None,
    financial_year: str | None = None,
    pan: str | None = None,
    date_of_joining: date | None = None,
    ytd_gross: float = 0,
    ytd_tds: float = 0,
    previous_employer_taxable: float = 0,
    previous_employer_tds: float = 0,
    rent_paid_annual: float = 0,
    is_metro: bool = False,
    section_80c_extra: float = 0,
    section_80d: float = 0,
    section_80ccd1b: float = 0,
    section_24_interest: float = 0,
    lta_exemption: float = 0,
    section_80e: float = 0,
    section_80g: float = 0,
    other_deductions: float = 0,
    other_income: float = 0,
    new_regime_deductions: float = 0,
    employer_nps_annual: float = 0,
    section_80d_self: float = 0,
    section_80d_parents: float = 0,
    parents_senior: bool = False,
    section_80g_pct: float = 50,
    monthly_da: float = 0,
    date_of_birth: date | None = None,
    ptax_annual: float = 0,
    as_of: date | None = None,
    rules_override: dict | None = None,
    payroll_basis: dict | None = None,
    rent_periods: dict | None = None,
) -> dict[str, Any]:
    as_of = as_of or date.today()
    fy = financial_year or financial_year_for_date(as_of)
    regime = normalize_regime(tax_regime)
    rules = rules_override or load_tax_rules(fy, regime)

    gross_proj = project_annual_gross(
        monthly_gross=monthly_gross,
        financial_year=fy,
        date_of_joining=date_of_joining,
        ytd_gross=ytd_gross,
        as_of=as_of,
    )
    if payroll_basis is not None:
        gross_proj.update(projected_annual_gross=payroll_basis["gross"], ytd_gross=payroll_basis["ytd"],
                          months_remaining=len(payroll_basis["remaining"]))
        ytd_tds = payroll_basis["deducted"]
        ptax_annual = payroll_basis["pt"]
    projected_gross = gross_proj["projected_annual_gross"]
    prev_taxable = max(0.0, float(previous_employer_taxable or 0))
    basic_annual = monthly_basic * 12
    da_annual = max(0.0, float(monthly_da or 0)) * 12
    salary_for_nps = basic_annual + da_annual
    hra_annual = monthly_hra * 12
    epf_annual = monthly_epf * 12
    if payroll_basis is not None:
        basic_annual = payroll_basis["basic"]
        hra_annual = payroll_basis["hra"]
        epf_annual = payroll_basis["epf"]
        salary_for_nps = basic_annual + payroll_basis["da"]
        employer_nps_annual = payroll_basis.get("employer_nps", employer_nps_annual)
    age = age_years(date_of_birth, as_of)

    standard_deduction = float(rules.get("standard_deduction", 0))
    hra_exemption = 0.0
    section_80c = 0.0
    section_80d_allowed = 0.0
    section_80ccd1b_allowed = 0.0
    section_80ccd2_allowed = 0.0
    section_24_allowed = 0.0
    lta_allowed = 0.0
    section_80e_allowed = 0.0
    section_80g_allowed = 0.0
    other_ded_allowed = 0.0
    new_regime_allowed = 0.0

    ccd2_pct = float(rules.get("section_80ccd2_pct_of_salary") or (14 if regime == "new" else 10))
    nps_cap = salary_for_nps * ccd2_pct / 100.0 if salary_for_nps > 0 else 0.0
    # Employer contributions come exclusively from the approved salary ledger.
    section_80ccd2_allowed = min(nps_cap, max(0.0, float(employer_nps_annual or 0)))
    if regime == "new":
        new_regime_allowed = _round2(section_80ccd2_allowed)

    if regime == "old":
        hra_exemption = compute_hra_exemption(
            basic_annual=basic_annual,
            hra_annual=hra_annual,
            rent_paid_annual=rent_paid_annual,
            is_metro=is_metro,
            rules=rules,
        )
        if rent_periods and payroll_basis and "hra_months" in payroll_basis:
            hra_exemption = _round2(sum(
                compute_hra_exemption(basic_annual=salary["basic"], hra_annual=salary["hra"],
                                      rent_paid_annual=rent_periods[month]["amount"],
                                      is_metro=rent_periods[month]["metro"], rules=rules)
                for month, salary in payroll_basis["hra_months"].items() if month in rent_periods
            ))
        cap_80c = float(rules.get("section_80c_cap", 150000))
        section_80c = min(cap_80c, epf_annual + max(0.0, section_80c_extra))
        self_cap = float(rules.get("section_80d_self_cap", 25000))
        parents_cap = float(rules.get("section_80d_parents_cap", 25000))
        if age is not None and age >= 60:
            self_cap = float(rules.get("section_80d_self_senior_cap", 50000))
        if parents_senior:
            parents_cap = float(rules.get("section_80d_parents_senior_cap", 50000))
        self_amt = max(0.0, float(section_80d_self or 0))
        parents_amt = max(0.0, float(section_80d_parents or 0))
        if self_amt or parents_amt:
            section_80d_allowed = min(self_cap, self_amt) + min(parents_cap, parents_amt)
        else:
            section_80d_allowed = min(self_cap + parents_cap, max(0.0, float(section_80d or 0)))
        section_80ccd1b_allowed = min(
            float(rules.get("section_80ccd1b_cap", 50000)),
            max(0.0, section_80ccd1b),
        )
        section_24_allowed = min(
            float(rules.get("section_24_cap", 200000)),
            max(0.0, section_24_interest),
        )
        lta_allowed = max(0.0, lta_exemption)
        lta_cap = float(rules.get("section_lta_cap", 0) or 0)
        if lta_cap > 0:
            lta_allowed = min(lta_allowed, lta_cap)
        section_80e_allowed = max(0.0, section_80e)
        g_pct = float(section_80g_pct or 50)
        if g_pct not in (50.0, 100.0):
            g_pct = 50.0 if g_pct < 75 else 100.0
        section_80g_allowed = max(0.0, section_80g) * (g_pct / 100.0)
        other_ded_allowed = max(0.0, other_deductions)

    chapter_via_a = (
        section_80ccd1b_allowed
        + section_24_allowed
        + lta_allowed
        + section_80e_allowed
        + section_80g_allowed
        + other_ded_allowed
    )
    total_exemptions = (
        standard_deduction
        + hra_exemption
        + section_80c
        + section_80d_allowed
        + chapter_via_a
        + new_regime_allowed
        + (section_80ccd2_allowed if regime == "old" else 0.0)
    )
    if regime == "old" and ptax_annual > 0:
        total_exemptions += ptax_annual

    gross_with_other = projected_gross + max(0.0, other_income) + prev_taxable
    taxable_income = max(0.0, gross_with_other - total_exemptions)
    tax_result = compute_annual_tax(taxable_income, rules, age=age)

    annual_tax = tax_result["annual_tax"]
    remaining_tax = max(
        0.0,
        annual_tax - float(previous_employer_tds or 0) - float(ytd_tds or 0),
    )
    remaining_months = months_remaining_in_fy(fy, as_of)
    if payroll_basis is not None:
        remaining_months = len(payroll_basis["remaining"])
    monthly_tds = _round0(remaining_tax / remaining_months) if remaining_months > 0 else 0.0

    schedule = []
    fy_start, _ = fy_start_end(fy)
    for m in FY_MONTH_ORDER:
        y = fy_start.year if m >= 4 else fy_start.year + 1
        month_date = date(y, m, 1)
        if (month_date < date(as_of.year, as_of.month, 1) or
                (payroll_basis is not None and month_date.strftime("%Y-%m") not in payroll_basis["remaining"])):
            schedule.append({
                "month": month_date.strftime("%Y-%m"),
                "month_label": month_date.strftime("%b %Y"),
                "tds": 0.0,
                "status": "past",
            })
        else:
            schedule.append({
                "month": month_date.strftime("%Y-%m"),
                "month_label": month_date.strftime("%b %Y"),
                "tds": monthly_tds,
                "status": "projected",
            })

    warnings = []
    excess = max(0.0, float(previous_employer_tds or 0) + float(ytd_tds or 0) - annual_tax)
    if excess > 0.5:
        warnings.append(f"Withholding exceeds projected tax by INR {excess:,.2f}. Review before year-end.")
    if not remaining_months and remaining_tax > 0.5:
        warnings.append(f"INR {remaining_tax:,.2f} remains due with no salary months left. Finance review required.")
    if payroll_basis and payroll_basis["missing"]:
        warnings.append("Check missing salary history for " + ", ".join(payroll_basis["missing"]))
    if not (pan or "").strip():
        warnings.append("PAN is missing — TDS may be deducted at higher rate under IT rules.")
    if not tax_regime:
        warnings.append("Tax regime not set in Employee Accounts — using New Tax Regime.")
    if rules.get("_fallback"):
        warnings.append(f"Tax rules for FY {fy} not found — using latest bundled rules.")

    return {
        "financial_year": fy,
        "regime": regime,
        "regime_label": rules.get("label", regime),
        "rules_version": rules.get("financial_year"),
        "pan": (pan or "").strip() or None,
        "as_of": as_of.isoformat(),
        "income": {
            **gross_proj,
            "basic_annual": _round2(basic_annual),
            "hra_annual": _round2(hra_annual),
            "epf_annual": _round2(epf_annual),
            "previous_employer_taxable": _round2(prev_taxable),
        },
        "deductions": {
            "standard_deduction": _round2(standard_deduction),
            "hra_exemption": _round2(hra_exemption),
            "section_80c": _round2(section_80c),
            "section_80d": _round2(section_80d_allowed),
            "section_80ccd1b": _round2(section_80ccd1b_allowed),
            "section_80ccd2": _round2(section_80ccd2_allowed),
            "section_24_interest": _round2(section_24_allowed),
            "lta_exemption": _round2(lta_allowed),
            "section_80e": _round2(section_80e_allowed),
            "section_80g": _round2(section_80g_allowed),
            "other_deductions": _round2(other_ded_allowed),
            "new_regime_deductions": _round2(new_regime_allowed),
            "other_income": _round2(max(0.0, other_income)),
            "professional_tax_annual": _round2(ptax_annual if regime == "old" else 0),
            "total_exemptions": _round2(total_exemptions),
        },
        "taxable_income": _round2(taxable_income),
        "tax": tax_result,
        "tds": {
            "annual_tax": annual_tax,
            "previous_employer_taxable": _round2(prev_taxable),
            "previous_employer_tds": _round2(float(previous_employer_tds or 0)),
            "ytd_tds": _round2(float(ytd_tds or 0)),
            "excess_withheld": _round2(excess),
            "remaining_tax": _round2(remaining_tax),
            "remaining_months": remaining_months,
            "monthly_tds": monthly_tds,
            "schedule": schedule,
        },
        "warnings": warnings,
    }
