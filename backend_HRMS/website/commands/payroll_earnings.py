"""Monthly earned amounts from date-specific CTC and attendance."""
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from .statutory_pack import list_statutory_packs


def money(amount):
    return float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class SplitPeriodError(ValueError):
    """A monthly override cannot be allocated between different rates."""


def earned_amounts(calendar, attendance, override=None):
    # Aggregate before rounding. Salary revisions apply only to their own days.
    count = len(calendar)
    paid = {r["date"]: r["payable"] for r in attendance}
    units = sum(paid.values())
    total = min(count, max(0, float(override))) if override is not None else units
    if override is not None and total != units:
        # An aggregate edit cannot identify the affected salary period.
        if any(c != next(iter(calendar.values())) for c in calendar.values()):
            raise SplitPeriodError("This month spans salary changes. Correct attendance by date and regenerate.")
        paid = dict.fromkeys(calendar, total / count)
    gross = reimbursement = uncapped = esi = contract = 0.0
    packs = list_statutory_packs()
    periods = Counter()
    bases = Counter()
    for day, terms in calendar.items():
        pack = next((p for p in reversed(packs) if p["effective_from"] <= day
                     and (not p["effective_to"] or day <= p["effective_to"])), None)
        if not pack:
            raise ValueError(f"No contribution rules available for {day}.")
        band = (pack["pf_wage_cap_monthly"], pack["pf_rate"])
        periods[band] += 1
        fraction = paid.get(day, 0) / count
        salary = float(terms.get("gross_salary") or 0)
        contract += salary / count
        gross += salary * fraction
        reimbursement += float(terms.get("reimbursement_monthly") or 0) * fraction
        wages = float(terms.get("basic_salary") or 0) + float(terms.get("dearness_allowance") or 0)
        mode = terms.get("epf_mode")
        if not mode and float(terms.get("epf") or 0) > 0 and not terms.get("epf_pct"):
            mode = "min"
        if wages and mode in ("min", "mandatory_12pct", "percent", "percentage"):
            if mode in ("percent", "percentage"):
                uncapped += wages * float(terms.get("epf_pct") or 12) / 100 * fraction
            else:
                bases[band] += wages * fraction
            uncapped += float(terms.get("vpf_monthly") or 0) * fraction
        else:
            # Legacy records without a contribution basis.
            uncapped += float(terms.get("epf") or 0) * fraction
        if terms.get("esic_covered"):
            esi += salary * fraction * pack["esic_employee_pct"] / 100
        else:
            esi += float(terms.get("esic") or 0) * fraction
    # A rate change splits the monthly ceiling. Unpaid days reduce wages only.
    capped = sum(min(bases[cap, rate], cap * span / count) * rate / 100
                 for (cap, rate), span in periods.items())
    return dict(contract=money(contract), gross=money(gross), days=total,
                epf=money(capped + uncapped),
                esic=money(esi), reimbursement=money(reimbursement))
