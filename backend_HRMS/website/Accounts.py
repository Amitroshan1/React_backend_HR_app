

# https://www.saffopeople.com/api/account
# https://solviotec.com/api/account



from flask import Blueprint, request, current_app, jsonify,json, send_from_directory, send_file
from flask_jwt_extended import jwt_required, get_jwt
from .email import (
    send_email_via_zeptomail,
    send_welcome_email,
    send_payslip_uploaded_email,
    send_form16_uploaded_email,
    send_claim_line_item_decision_email,
    send_payroll_batch_finance_request_email,
    send_payroll_batch_decision_email,
)
from . import payroll_batch_service as payroll_batch
from .models.Admin_models import Admin
from .money import MONEY_PRECISION, MONEY_SCALE, Money
from .tenant_context import (
    admin_id_in_tenant,
    admin_tenant_clause,
    current_admin,
    get_admin_in_tenant,
    get_current_tenant_id,
    tenant_admin_ids,
    tenant_admin_query,
    tenant_id_for_admin,
)
from .upload_tenancy import tenant_upload_path
from datetime import datetime,date,timedelta
from .datetime_utils import IST, utc_now, isoformat_api
from zoneinfo import ZoneInfo
import calendar
import math
import re
from .email import asset_email,update_asset_email
from .expense_utils import generate_expense_claim_excel
from .utility import (
    generate_attendance_excel_Accounts,
    generate_client_attendance_excel,
    send_excel_file,
    calculate_month_summary,
    calculate_monthly_payroll_from_ctc_and_attendance,
)
from .circle_transfer_utils import fetch_admins_for_attendance_export
from .models.emp_detail_models import Employee,Asset
from .models.family_models import FamilyDetails
from .models.prev_com import PreviousCompany
from .models.education import UploadDoc, Education
from .models.attendance import Punch, LeaveApplication,LeaveBalance
from .models.news_feed import NewsFeed, PaySlip, Form16
from werkzeug.security import generate_password_hash
import os
from functools import wraps
from io import BytesIO
from . import db
from .noc_department_service import download_noc_document, list_noc_requests, upload_noc_document
from werkzeug.utils import secure_filename
from sqlalchemy import func, or_
from .models.expense import ExpenseLineItem, ExpenseClaimHeader
from .expense_utils import claim_attach_storage_name
from .models.employee_accounts import EmployeeAccounts
from .models.ctc_breakup import CTCBreakup
from .models.monthly_payroll import MonthlyPayroll
from .compliance_export_service import (
    build_esic_statement,
    build_form_24q_export,
    build_pf_ecr_export,
    build_pt_summary,
    get_pt_remittance_calendar,
)
from .payroll_lifecycle_service import (
    active_loans_for_admin,
    apply_loan_recovery_after_payroll,
    build_bank_payment_file,
    list_fnf_settlements,
    preview_fnf_settlement,
    preview_leave_encashment,
    save_fnf_settlement,
    total_loan_emi_for_month,
    update_fnf_settlement_status,
)
from . import payroll_governance_service as payroll_gov
from .models.employee_salary_loan import EmployeeSalaryLoan
from .models.fnf_settlement import FnfSettlement
from .sensitive_data_auth import require_sensitive_for_employee
from .pdf_watermark import install_page_watermark
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas


Accounts = Blueprint('Accounts', __name__)


_ACCOUNTS_ROUTE_FEATURES = (
    ("account_payroll", ("/payroll", "/payroll-summary")),
    ("account_ctc_breakup", ("/ctc-breakup", "/ctc-policy", "/tds", "/tax-rules")),
)


@Accounts.before_request
def _accounts_plan_guard():
    from flask import request
    from flask_jwt_extended import get_jwt, verify_jwt_in_request
    from .plan_features import (
        can_access_accounts_panel,
        can_access_employee_accounts_module,
        can_access_finance_panel,
        can_access_hr_operations,
        can_access_for_client_export,
        has_feature,
        plan_forbidden_response,
    )

    if request.method == "OPTIONS":
        return None

    path = (request.path or "").lower()
    # Keep employee self-service salary/tax flows reachable from Payslip pages.
    # Handlers enforce own-vs-privileged access + sensitive OTP.
    if re.search(r"/payslip/history/\d+$", path):
        return None
    if re.search(r"/ctc-breakup/\d+(/pdf)?$", path):
        return None
    if re.search(r"/form16/history/\d+$", path):
        return None
    if "/file/" in path:
        return None

    # Tax declaration endpoints are guarded inside their own handlers.
    if any(path.endswith(suffix) for suffix in ("/tax-declaration/self", "/tax-declaration/self/final-proof", "/tax-declaration/financial-years")):
        return None

    # Employee payroll-slip download. Allowed when Account is in the plan
    # (essential and enterprise). Basic has no Account module. The handler
    # still restricts non-Accounts users to their own record.
    if re.search(r"/payroll/\d+/download$", path):
        if not has_feature("account_panel"):
            return plan_forbidden_response("account_panel")
        return None

    try:
        verify_jwt_in_request()
    except Exception:
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    claims = get_jwt() or {}
    from .module_access import is_protected_operation, module_denied, operation_allowed

    protected = is_protected_operation()
    if "/tax-declaration" in path:
        # Review decisions select their own Accounts or Finance authority.
        return None

    # HR + Accounts shared modules (only these two) — do not require full Accounts panel.
    if any(p in path for p in ("/employee-accounts-profile",)):
        if not can_access_employee_accounts_module(claims):
            return plan_forbidden_response("hr_employee_accounts")
        if not any(check(claims) and operation_allowed(module, protected=protected) for module, check in (
            ("account", can_access_accounts_panel), ("hr", can_access_hr_operations),
        )):
            return module_denied("account")
        return None
    if "/download-excel-client" in path:
        if not can_access_for_client_export(claims):
            return plan_forbidden_response("account_for_client")
        if not any(check(claims) and operation_allowed(module, protected=True) for module, check in (
            ("hr", can_access_hr_operations), ("account", can_access_accounts_panel), ("finance", can_access_finance_panel),
        )):
            return module_denied("account")
        return None
    if "/expense-claims" in path and not path.endswith("/verify"):
        if any(check(claims) and operation_allowed(module, protected=protected) for module, check in (
            ("account", can_access_accounts_panel), ("finance", can_access_finance_panel),
        )):
            return None
        return jsonify({"success": False, "message": "Finance access required"}), 403

    if not can_access_accounts_panel(claims):
        return plan_forbidden_response("account_panel")
    if not operation_allowed("account", protected=protected):
        return module_denied("account")

    from .kyb_gates import accounts_path_needs_kyb, kyb_forbidden_response, tenant_kyb_allows_statutory

    if accounts_path_needs_kyb(path) and not tenant_kyb_allows_statutory():
        return kyb_forbidden_response()

    for feature, prefixes in _ACCOUNTS_ROUTE_FEATURES:
        if any(p in path for p in prefixes) and not has_feature(feature):
            return plan_forbidden_response(feature)
    return None


def accounts_department_required(fn):
    """Accounts-only (not HR-only) for Accounts department NOC queue."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        from .plan_features import can_access_accounts_panel, is_accounts_role, jwt_is_module_staff
        from .module_access import is_protected_operation, module_denied, operation_allowed

        claims = get_jwt() or {}
        if not operation_allowed("account", protected=is_protected_operation()):
            return module_denied("account")
        if not (jwt_is_module_staff(is_accounts_role, claims) or can_access_accounts_panel(claims)):
            return jsonify({"success": False, "message": "Accounts access required"}), 403
        return fn(*args, **kwargs)

    return wrapper


def _accounts_can_access_any_profile(admin):
    from .plan_features import can_access_accounts_panel, is_platform_super_admin
    from .module_access import override_mode

    if is_platform_super_admin():
        return True
    if override_mode("account") == "blocked":
        return False
    if can_access_accounts_panel():
        return True
    t = (getattr(admin, "emp_type", None) or "").strip().lower()
    return t in ("account", "accounts", "accountant", "hr", "human resource", "admin")


def _is_hr(admin):
    """
    HR-only access helper for employee-accounts-profile.
    Notes:
    - Uses Admin.emp_type values (case-insensitive).
    - Treats only HR/Human Resource as HR.
    """
    t = (getattr(admin, "emp_type", None) or "").strip().lower()
    return t in ("hr", "human resource", "human resources")


def _tenant_admin_id_set(admin_ids):
    ids = {int(x) for x in admin_ids or []}
    if not ids:
        return set()
    rows = db.session.query(Admin.id).filter(Admin.id.in_(ids), admin_tenant_clause()).all()
    return {r[0] for r in rows}


def _find_admin_by_employee_number(emp_raw):
    if emp_raw is None:
        return None
    s = str(emp_raw).strip()
    if not s:
        return None
    return tenant_admin_query().filter(func.lower(func.trim(Admin.emp_id)) == s.lower()).first()


def _parse_doj(val):
    if val is None or val == "":
        return None
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    return datetime.strptime(s.split("T")[0], "%Y-%m-%d").date()


def _parse_amount(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    return float(s)


def _round2(x):
    try:
        return round(float(x or 0), 2)
    except Exception:
        return 0.0


def _fmt_money(v):
    try:
        return f"{float(v or 0.0):,.2f}"
    except Exception:
        return "0.00"


def _fit_text_pdf(text, font_name, font_size, max_w):
    """Truncate text so it fits within max_w points (ReportLab stringWidth)."""
    s = str(text if text is not None else "-").strip() or "-"
    if stringWidth(s, font_name, font_size) <= max_w:
        return s
    ell = "..."
    while s and stringWidth(s + ell, font_name, font_size) > max_w:
        s = s[:-1]
    return (s + ell) if s else ell


def _wrap_lines_pdf(text, font_name, font_size, max_w):
    """Word-wrap into lines that each fit within max_w (no truncation)."""
    words = str(text or "").split()
    if not words:
        return [""]
    lines = []
    cur = words[0]
    if stringWidth(cur, font_name, font_size) > max_w:
        return [_fit_text_pdf(cur, font_name, font_size, max_w)]
    for w in words[1:]:
        if stringWidth(w, font_name, font_size) > max_w:
            lines.append(cur)
            cur = _fit_text_pdf(w, font_name, font_size, max_w)
            continue
        test = f"{cur} {w}"
        if stringWidth(test, font_name, font_size) <= max_w:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


_ONES = (
    "Zero",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
)
_TENS = (
    "",
    "",
    "Twenty",
    "Thirty",
    "Forty",
    "Fifty",
    "Sixty",
    "Seventy",
    "Eighty",
    "Ninety",
)


def _words_under_100(n):
    n = int(n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        t = _TENS[n // 10]
        u = n % 10
        return f"{t} {_ONES[u]}".strip() if u else t
    return ""


def _words_under_1000(n):
    n = int(n)
    if n <= 0:
        return ""
    if n < 100:
        return _words_under_100(n)
    if n < 1000:
        h = n // 100
        r = n % 100
        base = f"{_ONES[h]} Hundred"
        if r:
            return f"{base} {_words_under_100(r)}"
        return base
    # 1000–99999 (e.g. large crore counts): split as N Thousand + remainder
    if n < 100000:
        th = n // 1000
        rem = n % 1000
        s = f"{_words_under_1000(th)} Thousand"
        if rem:
            s = f"{s} {_words_under_1000(rem)}"
        return s
    return str(n)


def _rupees_in_words(amount):
    """Indian numbering (lakhs/crores) for payslip footer."""
    n = int(round(float(amount or 0)))
    if n == 0:
        return "Zero"
    if n < 0:
        return f"Minus {_rupees_in_words(-n)}"
    parts = []
    crores = n // 10000000
    n %= 10000000
    lakhs = n // 100000
    n %= 100000
    thousands = n // 1000
    remainder = n % 1000
    if crores:
        parts.append(f"{_words_under_1000(crores)} Crore")
    if lakhs:
        parts.append(f"{_words_under_1000(lakhs)} Lakh")
    if thousands:
        parts.append(f"{_words_under_1000(thousands)} Thousand")
    if remainder:
        parts.append(_words_under_1000(remainder))
    return " ".join(parts)


def _prorate_earnings_to_gross(basic, hra, other, target_gross):
    """Scale CTC components so they sum to monthly gross (payroll)."""
    b = float(basic or 0.0)
    h = float(hra or 0.0)
    o = float(other or 0.0)
    s = b + h + o
    tg = float(target_gross or 0.0)
    if tg <= 0:
        return 0.0, 0.0, 0.0
    if s <= 0:
        return round(tg / 3.0, 2), round(tg / 3.0, 2), round(tg / 3.0, 2)
    r = tg / s
    b2 = round(b * r, 2)
    h2 = round(h * r, 2)
    o2 = round(o * r, 2)
    diff = round(tg - (b2 + h2 + o2), 2)
    o2 = round(o2 + diff, 2)
    return b2, h2, o2


def _prorate_earning_heads_to_gross(
    *,
    basic,
    da,
    hra,
    special=0,
    conveyance=0,
    medical=0,
    lta=0,
    other_fallback=0,
    target_gross,
):
    """Scale monthly earning heads so they sum to prorated payroll gross."""
    heads = {
        "basic": max(0.0, float(basic or 0)),
        "da": max(0.0, float(da or 0)),
        "hra": max(0.0, float(hra or 0)),
        "special": max(0.0, float(special or 0)),
        "conveyance": max(0.0, float(conveyance or 0)),
        "medical": max(0.0, float(medical or 0)),
        "lta": max(0.0, float(lta or 0)),
    }
    if sum(heads[k] for k in ("special", "conveyance", "medical", "lta")) <= 0:
        heads["special"] = max(0.0, float(other_fallback or 0))
    total = sum(heads.values())
    tg = float(target_gross or 0)
    if tg <= 0:
        return {k: 0.0 for k in heads}
    if total <= 0:
        share = round(tg / 4.0, 2)
        return {
            "basic": share,
            "da": share,
            "hra": share,
            "special": round(tg - 3 * share, 2),
            "conveyance": 0.0,
            "medical": 0.0,
            "lta": 0.0,
        }
    ratio = tg / total
    scaled = {k: round(v * ratio, 2) for k, v in heads.items()}
    diff = round(tg - sum(scaled.values()), 2)
    scaled["special"] = round(scaled["special"] + diff, 2)
    return scaled


from .commands.ctc_breakup_logic import (
    DEFAULT_HRA_PCT,
    annual_ctc_from_monthly,
    apply_allowance_caps,
    basic_pct_of_monthly_ctc,
    employee_esic_monthly,
    employer_costs_summary,
    employer_esic_monthly,
    monthly_components,
    normalize_allowance_heads,
    pf_wage_monthly,
    reverse_ctc_breakup,
    total_ctc_annual,
)
from .commands.professional_tax import (
    professional_tax,
    resolve_ptax_state_for_employee,
)
from .ctc_settings import ctc_policy_payload, load_ctc_settings, save_ctc_settings
from . import ctc_revision_service as ctc_rev
from .commands.arrears_logic import compute_salary_arrears, _month_range
from .commands.lwf import lwf_employee_monthly, lwf_employer_yearly_for_state
from .commands.ctc_advanced_logic import (
    employer_pf_eps_split,
    hra_exemption_hint_old_regime,
    resolve_is_metro_hra,
    vpf_monthly_amount,
)
from .commands.payroll_logic import sum_payroll_ytd
from .commands.payroll_logic import payroll_earnings_factor
from .commands.tds_logic import (
    financial_year_for_date,
    list_available_tax_rules,
    load_tax_rules,
    normalize_regime,
    run_tds_projection,
)
from . import tax_declaration_service as tax_decl
from . import payroll_tds_service as payroll_tds
from . import form16_service as form16_svc
from . import traces_import_service as traces_svc
from . import form16_variance_service as form16_variance_svc
from . import tax_savings_service as tax_savings

def _ctc_rules_for(as_of=None):
    from .commands.statutory_pack import epf_employee_rules, pack_for_date

    pack = pack_for_date(as_of)
    epf = epf_employee_rules(as_of)
    return {
        "hra": {"min_pct": 5.0, "max_pct": 50.0},
        "epf": {
            "mandatory_pct": epf["mandatory_pct"],
            "basic_threshold": epf["basic_threshold"],
            "min_amount_if_above_threshold": epf["min_amount_if_above_threshold"],
        },
        "statutory_pack": pack,
        "ptax": _CTC_RULES_PTAX,
        "esic": {
            "gross_threshold": pack["esic_gross_cap"],
            "employee_pct": pack["esic_employee_pct"],
            "employer_pct": pack["esic_employer_pct"],
        },
    }


_CTC_RULES_PTAX = {
    "basis": "monthly_gross",
    "state": "Maharashtra",
    "male": {
        "upto_7500": 0.0,
        "7501_to_10000": 175.0,
        "above_10000": 200.0,
        "february": 300.0,
    },
    "female": {
        "upto_25000": 0.0,
        "above_25000": 200.0,
        "february": 300.0,
    },
}

_CTC_RULES = _ctc_rules_for()


_CTC_ALLOWANCE_FIELDS = (
    "special_allowance",
    "conveyance_allowance",
    "medical_allowance",
    "lta_allowance",
)


def _is_unsigned_amount(value):
    if isinstance(value, bool) or (
        isinstance(value, str) and not re.fullmatch(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)", value)
    ):
        return False
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number) and math.copysign(1, number) >= 0


def _validate_ctc_amounts(data):
    for field in (
        "default_hra_pct", "conveyance_cap_monthly", "medical_cap_monthly",
        "require_admin_if_increment_pct_over", "annual_ctc", "variable_ctc_annual",
        "mediclaim_yearly", "vpf_monthly", "nps_employer_pct", "reimbursement_monthly",
        "basic_salary", "dearness_allowance", "hra_pct", "special_allowance",
        "conveyance_allowance", "medical_allowance", "lta_allowance", "epf_pct",
        "other_allowance",
    ):
        value = data.get(field)
        if value is not None and value != "" and not _is_unsigned_amount(value):
            label = field.replace("_", " ")
            raise ValueError(f"Enter zero or a positive number without a sign for {label}.")


def _parse_ctc_allowances(data):
    """Parse allowance heads from API payload; supports legacy other_allowance."""
    policy = load_ctc_settings()
    heads, total = normalize_allowance_heads(
        special_allowance=_parse_amount(data.get("special_allowance")) or 0,
        conveyance_allowance=_parse_amount(data.get("conveyance_allowance")) or 0,
        medical_allowance=_parse_amount(data.get("medical_allowance")) or 0,
        lta_allowance=_parse_amount(data.get("lta_allowance")) or 0,
        other_allowance=_parse_amount(data.get("other_allowance")),
    )
    heads, total = apply_allowance_caps(
        special_allowance=heads["special_allowance"],
        conveyance_allowance=heads["conveyance_allowance"],
        medical_allowance=heads["medical_allowance"],
        lta_allowance=heads["lta_allowance"],
        conveyance_cap_monthly=policy.get("conveyance_cap_monthly"),
        medical_cap_monthly=policy.get("medical_cap_monthly"),
        medical_cap_is_annual=policy.get("medical_cap_is_annual"),
    )
    return heads, total


def _allowances_from_ctc_row(row):
    heads, total = normalize_allowance_heads(
        special_allowance=getattr(row, "special_allowance", 0),
        conveyance_allowance=getattr(row, "conveyance_allowance", 0),
        medical_allowance=getattr(row, "medical_allowance", 0),
        lta_allowance=getattr(row, "lta_allowance", 0),
        other_allowance=getattr(row, "other_allowance", 0),
    )
    return heads, total


def _sync_ctc_allowance_heads(row):
    """Keep legacy other_allowance in sync with standard heads."""
    total = (
        float(row.special_allowance or 0)
        + float(row.conveyance_allowance or 0)
        + float(row.medical_allowance or 0)
        + float(row.lta_allowance or 0)
    )
    if total > 0:
        row.other_allowance = _round2(total)
    elif row.other_allowance and float(row.other_allowance or 0) > 0:
        if not float(row.special_allowance or 0):
            row.special_allowance = float(row.other_allowance or 0)


def _compensation_read_decision(admin, target_admin_id, *, export=False):
    from .compensation_visibility import access_flask_error, evaluate_compensation_access
    from .module_access import module_denied, operation_allowed

    if admin.id != target_admin_id and not operation_allowed("account", protected=export):
        return module_denied("account"), None
    decision = evaluate_compensation_access(admin, target_admin_id, export=export)
    err = access_flask_error(decision)
    return err, decision


def _can_edit_employee_ctc(admin) -> bool:
    from .module_access import override_mode

    mode = override_mode("account")
    if mode is not None:
        return mode == "manage"
    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    return emp_type_lower in (
        "account",
        "accounts",
        "accountant",
        "hr",
        "human resource",
        "admin",
    )


def _as_of_from_ctc(data=None, row=None):
    from .commands.statutory_pack import parse_as_of

    raw = None
    if data:
        raw = data.get("as_of") or data.get("effective_from") or data.get("month") or data.get("ptax_month")
    if not raw and row is not None:
        raw = getattr(row, "effective_from", None) or getattr(row, "ptax_month", None)
    return parse_as_of(raw)


def _ctc_stat_kwargs(data=None, row=None):
    policy = load_ctc_settings()
    as_of = _as_of_from_ctc(data, row)
    unrestricted = bool(policy.get("pf_unrestricted", False))
    once = bool(policy.get("esi_once_covered_default", False))
    if data and data.get("esic_covered") is not None:
        once = _parse_ctc_bool(data.get("esic_covered"), once)
    elif row is not None and getattr(row, "esic_covered", None) is not None:
        once = bool(row.esic_covered)
    return dict(
        as_of=as_of,
        unrestricted_pf=unrestricted,
        esic_once_covered=once,
        apply_bonus_eligibility=bool(policy.get("apply_bonus_eligibility", True)),
    )


def _parse_ctc_bool(val, default=True):
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("0", "false", "no", "off"):
        return False
    if s in ("1", "true", "yes", "on"):
        return True
    return default


def _ctc_include_flags_from_data(data):
    policy = load_ctc_settings()
    return (
        _parse_ctc_bool(
            data.get("include_pf_admin_in_ctc"),
            policy.get("include_pf_admin_in_ctc", True),
        ),
        _parse_ctc_bool(
            data.get("include_edli_in_ctc"),
            policy.get("include_edli_in_ctc", True),
        ),
    )


def _ctc_bonus_lwf_from_data(data):
    policy = load_ctc_settings()
    include_bonus = _parse_ctc_bool(
        data.get("include_statutory_bonus_in_ctc"),
        policy.get("include_statutory_bonus_in_ctc", False),
    )
    include_lwf = _parse_ctc_bool(
        data.get("include_lwf_in_ctc"),
        policy.get("include_lwf_in_ctc", False),
    )
    bonus_pct = float(policy.get("statutory_bonus_pct", 8.33))
    if data.get("statutory_bonus_pct") is not None:
        try:
            bonus_pct = float(data.get("statutory_bonus_pct"))
        except (TypeError, ValueError):
            pass
    lwf_y = float(policy.get("lwf_employer_yearly", 12.0))
    if data.get("lwf_employer_yearly") is not None:
        try:
            lwf_y = float(data.get("lwf_employer_yearly"))
        except (TypeError, ValueError):
            pass
    return include_bonus, include_lwf, bonus_pct, lwf_y


def _ctc_advanced_from_data(data):
    policy = load_ctc_settings()
    vpf = 0.0
    if data.get("vpf_monthly") is not None:
        try:
            vpf = float(data.get("vpf_monthly") or 0)
        except (TypeError, ValueError):
            vpf = 0.0
    include_nps = _parse_ctc_bool(
        data.get("include_nps_in_ctc"),
        policy.get("include_nps_in_ctc", False),
    )
    nps_pct = float(policy.get("nps_employer_pct", 10.0))
    if data.get("nps_employer_pct") is not None:
        try:
            nps_pct = float(data.get("nps_employer_pct"))
        except (TypeError, ValueError):
            pass
    reimbursement = 0.0
    if data.get("reimbursement_monthly") is not None:
        try:
            reimbursement = float(data.get("reimbursement_monthly") or 0)
        except (TypeError, ValueError):
            reimbursement = 0.0
    return vpf, include_nps, nps_pct, reimbursement


def _ctc_advanced_from_row(row):
    policy = load_ctc_settings()
    vpf = float(getattr(row, "vpf_monthly", None) or 0)
    include_nps = (
        policy.get("include_nps_in_ctc", False)
        if getattr(row, "include_nps_in_ctc", None) is None
        else bool(row.include_nps_in_ctc)
    )
    nps_pct = float(
        getattr(row, "nps_employer_pct", None)
        if getattr(row, "nps_employer_pct", None) is not None
        else policy.get("nps_employer_pct", 10.0)
    )
    reimbursement = float(getattr(row, "reimbursement_monthly", None) or 0)
    return vpf, include_nps, nps_pct, reimbursement


def _resolve_metro_hra(admin_id, data=None, row=None):
    explicit = None
    if data and "is_metro_hra" in data:
        val = data.get("is_metro_hra")
        if val is not None and str(val).strip() != "":
            explicit = _parse_ctc_bool(val, False)
    elif row is not None and getattr(row, "is_metro_hra", None) is not None:
        explicit = bool(row.is_metro_hra)
    profile = EmployeeAccounts.query.filter_by(admin_id=admin_id).first() if admin_id else None
    location = getattr(profile, "location", None) if profile else None
    return resolve_is_metro_hra(location=location, explicit=explicit)


def _ctc_dict_with_advanced(row: CTCBreakup) -> dict:
    data = row.to_dict()
    basic = float(row.basic_salary or 0)
    da = float(row.dearness_allowance or 0)
    if basic > 0 or da > 0:
        include_pf, include_edli = _ctc_include_flags_from_row(row)
        include_bonus, include_lwf, bonus_pct, lwf_y = _ctc_bonus_lwf_from_row(row)
        _vpf, include_nps, nps_pct, _reimb = _ctc_advanced_from_row(row)
        _, allowance_total = _allowances_from_ctc_row(row)
        hra_pct = float(row.hra_pct if row.hra_pct is not None else 40)
        mediclaim = float(row.mediclaim_yearly or 0)
        employer_kw = dict(
            include_pf_admin_in_ctc=include_pf,
            include_edli_in_ctc=include_edli,
            include_statutory_bonus_in_ctc=include_bonus,
            statutory_bonus_pct=bonus_pct,
            include_lwf_in_ctc=include_lwf,
            lwf_employer_yearly_amount=lwf_y,
            include_nps_in_ctc=include_nps,
            nps_employer_pct_of_basic=nps_pct,
        )
        _b, _da, _hra, _o, gross = monthly_components(
            basic, da, hra_pct, allowance_total, apply_floor=True, mediclaim_yearly=mediclaim,
            **{k: v for k, v in employer_kw.items() if not k.startswith("include_nps") and not k.startswith("nps_")},
        )
        costs = employer_costs_summary(basic, gross, mediclaim, da, **employer_kw)
        data.update(
            {
                "nps_employer_yearly": costs.get("nps_employer_yearly"),
                "nps_employer_monthly": costs.get("nps_employer_monthly"),
                "eps_contribution_yearly": costs.get("eps_contribution_yearly"),
                "eps_contribution_monthly": costs.get("eps_contribution_monthly"),
                "epf_er_contribution_yearly": costs.get("epf_er_contribution_yearly"),
                "epf_er_contribution_monthly": costs.get("epf_er_contribution_monthly"),
            }
        )
    data["is_metro_hra_resolved"] = _resolve_metro_hra(row.admin_id, row=row)
    return data


def _ctc_include_flags_from_row(row):
    policy = load_ctc_settings()
    return (
        True if getattr(row, "include_pf_admin_in_ctc", None) is None else bool(row.include_pf_admin_in_ctc),
        True if getattr(row, "include_edli_in_ctc", None) is None else bool(row.include_edli_in_ctc),
    )


def _ctc_bonus_lwf_from_row(row):
    policy = load_ctc_settings()
    include_bonus = (
        policy.get("include_statutory_bonus_in_ctc", False)
        if getattr(row, "include_statutory_bonus_in_ctc", None) is None
        else bool(row.include_statutory_bonus_in_ctc)
    )
    include_lwf = (
        policy.get("include_lwf_in_ctc", False)
        if getattr(row, "include_lwf_in_ctc", None) is None
        else bool(row.include_lwf_in_ctc)
    )
    return include_bonus, include_lwf, float(policy.get("statutory_bonus_pct", 8.33)), lwf_employer_yearly_for_state(
        getattr(row, "ptax_state", None) or policy.get("default_ptax_state", "MH"),
        policy_employer_yearly=policy.get("lwf_employer_yearly", 12.0),
    )


def _resolve_ptax_state(admin_id, data=None, row=None):
    policy = load_ctc_settings()
    profile = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    explicit = None
    if data and data.get("ptax_state"):
        explicit = data.get("ptax_state")
    elif row and getattr(row, "ptax_state", None):
        explicit = row.ptax_state
    return resolve_ptax_state_for_employee(
        explicit_state=explicit,
        saved_state=getattr(row, "ptax_state", None) if row else None,
        location=getattr(profile, "location", None) if profile else None,
        default_state=policy.get("default_ptax_state", "MH"),
    )


def _resolve_employee_gender(admin_id, data=None):
    if data:
        raw = data.get("gender")
        if raw is not None and str(raw).strip():
            return str(raw).strip()
    emp = Employee.query.filter_by(admin_id=admin_id).first()
    if emp and getattr(emp, "gender", None):
        g = str(emp.gender).strip()
        return g or None
    return None


def _hra_bounds():
    policy = load_ctc_settings()
    return (
        float(policy.get("hra_min_pct", _CTC_RULES["hra"]["min_pct"])),
        float(policy.get("hra_max_pct", _CTC_RULES["hra"]["max_pct"])),
    )


def _apply_employer_costs_to_row(row, costs):
    row.gratuity_yearly = costs.get("gratuity_yearly")
    row.gratuity_monthly = costs.get("gratuity_monthly")
    row.employer_pf_yearly = costs.get("employer_pf_yearly")
    row.employer_pf_monthly = costs.get("employer_pf_monthly")
    row.pf_admin_yearly = costs.get("pf_admin_yearly")
    row.pf_admin_monthly = costs.get("pf_admin_monthly")
    row.edli_yearly = costs.get("edli_yearly")
    row.edli_monthly = costs.get("edli_monthly")
    row.statutory_bonus_yearly = costs.get("statutory_bonus_yearly")
    row.statutory_bonus_monthly = costs.get("statutory_bonus_monthly")
    row.lwf_employer_yearly = costs.get("lwf_employer_yearly")
    row.employer_esic_yearly = costs.get("employer_esic_yearly")
    row.employer_esic_monthly = costs.get("employer_esic_monthly")


def _apply_payroll_computed_result(row, result, *, overwrite_finals=True):
    row.ctc_gross_salary = result["ctc_gross_salary"]
    row.calendar_days = result["calendar_days"]
    row.one_day_salary = result["one_day_salary"]
    row.actual_working_days = result["actual_working_days"]
    row.gross_salary_for_month = result["gross_salary_for_month"]
    row.epf_computed = result["epf_computed"]
    row.esic_computed = result["esic_computed"]
    row.ptax_computed = result["ptax_computed"]
    row.lwf_computed = result.get("lwf_computed", 0)
    loan_emi = total_loan_emi_for_month(row.admin_id)
    row.loan_recovery_computed = loan_emi
    reimb = float(result.get("reimbursement_computed") or 0)
    row.reimbursement_computed = reimb
    if overwrite_finals:
        row.epf_final = result["epf_computed"]
        row.esic_final = result["esic_computed"]
        row.ptax_final = result["ptax_computed"]
        row.lwf_final = result.get("lwf_computed", 0)
        row.loan_recovery_final = loan_emi
        row.reimbursement_final = reimb
    if row.arrears_gross_final is None:
        row.arrears_gross_final = 0.0
    if row.arrears_gross_computed is None:
        row.arrears_gross_computed = 0.0
    if row.leave_encashment_final is None:
        row.leave_encashment_final = 0.0
    if row.leave_encashment_computed is None:
        row.leave_encashment_computed = 0.0
    if row.reimbursement_final is None:
        row.reimbursement_final = 0.0
    if row.reimbursement_computed is None:
        row.reimbursement_computed = 0.0
    if row.statutory_bonus_final is None:
        row.statutory_bonus_final = 0.0
    if row.statutory_bonus_computed is None:
        row.statutory_bonus_computed = 0.0
    if not getattr(row, "status", None):
        row.status = "draft"


def _payroll_ytd_for_employee(admin_id, year, month_num):
    fy = payroll_tds.financial_year_for_calendar_month(year, month_num)
    rows = payroll_tds.settled_rows(admin_id, fy)
    return sum_payroll_ytd(rows, through_year=int(year), through_month=int(month_num))


def _ctc_arrears_preview(admin_id, effective_from, through_year, through_month, new_gross=None):
    old_snap = ctc_rev.previous_revision_before(admin_id, effective_from)
    ctc_row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    old_gross = float((old_snap or {}).get("gross_salary") or 0)
    if old_gross <= 0 and ctc_row:
        old_gross = float(ctc_row.gross_salary or 0)
    new_g = float(new_gross if new_gross is not None else (ctc_row.gross_salary if ctc_row else 0))

    payroll_days = {}
    cal_days = {}
    for y, m in _month_range(
        effective_from, through_year, through_month
    ):
        pr = MonthlyPayroll.query.filter_by(
            admin_id=admin_id, year=str(y), month_num=m
        ).first()
        if pr:
            payroll_days[(y, m)] = float(pr.actual_working_days or 0)
            cal_days[(y, m)] = int(pr.calendar_days or calendar.monthrange(y, m)[1])

    return compute_salary_arrears(
        effective_from=effective_from,
        through_year=through_year,
        through_month=through_month,
        old_gross_monthly=old_gross,
        new_gross_monthly=new_g,
        payroll_days_by_month=payroll_days,
        calendar_days_by_month=cal_days,
    )


def _ctc_calculate(
    *,
    basic_salary,
    dearness_allowance=0,
    other_allowance=0,
    special_allowance=0,
    conveyance_allowance=0,
    medical_allowance=0,
    lta_allowance=0,
    hra_pct,
    epf_mode,
    epf_pct,
    month,
    gender,
    mediclaim_yearly=0,
    variable_ctc_annual=0,
    include_pf_admin_in_ctc=True,
    include_edli_in_ctc=True,
    include_statutory_bonus_in_ctc=False,
    statutory_bonus_pct=8.33,
    include_lwf_in_ctc=False,
    lwf_employer_yearly_amount=12.0,
    include_nps_in_ctc=False,
    nps_employer_pct=10.0,
    vpf_monthly=0,
    reimbursement_monthly=0,
    is_metro_hra=False,
    ptax_state="MH",
    as_of=None,
    unrestricted_pf=False,
    esic_once_covered=False,
    apply_bonus_eligibility=True,
):
    """
    Indian CTC breakup:
    - HRA: 5–50% of (Basic + DA)
    - EPF: on Basic + DA wage (+ optional VPF)
    - Gross = Basic + DA + HRA + allowance heads
    - Fixed annual CTC from monthly gross + employer costs
    - Total annual CTC = fixed + variable pay
    """
    heads, allowance_total = normalize_allowance_heads(
        special_allowance=special_allowance,
        conveyance_allowance=conveyance_allowance,
        medical_allowance=medical_allowance,
        lta_allowance=lta_allowance,
        other_allowance=other_allowance,
    )

    hra_pct_val = None if hra_pct is None or str(hra_pct).strip() == "" else float(hra_pct)
    hra_min, hra_max = _hra_bounds()
    if hra_pct_val is None:
        hra_pct_val = hra_min
    if hra_pct_val < hra_min or hra_pct_val > hra_max:
        raise ValueError(f"HRA percentage must be between {hra_min} and {hra_max}")

    mediclaim = max(0.0, float(mediclaim_yearly or 0))
    da = max(0.0, float(dearness_allowance or 0))
    lwf_employer_yearly_amount = lwf_employer_yearly_for_state(
        ptax_state, policy_employer_yearly=lwf_employer_yearly_amount)
    employer_kw = dict(
        include_pf_admin_in_ctc=include_pf_admin_in_ctc,
        include_edli_in_ctc=include_edli_in_ctc,
        include_statutory_bonus_in_ctc=include_statutory_bonus_in_ctc,
        statutory_bonus_pct=statutory_bonus_pct,
        include_lwf_in_ctc=include_lwf_in_ctc,
        lwf_employer_yearly_amount=lwf_employer_yearly_amount,
        include_nps_in_ctc=include_nps_in_ctc,
        nps_employer_pct_of_basic=nps_employer_pct,
    )
    component_kw = {k: v for k, v in employer_kw.items() if not k.startswith("include_nps") and not k.startswith("nps_")}
    basic, da, hra_amount, allowance_total, gross = monthly_components(
        float(basic_salary or 0),
        da,
        hra_pct_val,
        allowance_total,
        apply_floor=True,
        mediclaim_yearly=mediclaim,
        **component_kw,
    )
    pf_wage = pf_wage_monthly(basic, da)
    calc_as_of = as_of or month
    rules = _ctc_rules_for(calc_as_of)
    stat_kw = dict(
        as_of=calc_as_of,
        unrestricted_pf=unrestricted_pf,
        esic_once_covered=esic_once_covered,
        apply_bonus_eligibility=apply_bonus_eligibility,
    )

    # EPF on Basic + DA (threshold = current statutory ceiling)
    epf_amount = 0.0
    if pf_wage < rules["epf"]["basic_threshold"]:
        epf_amount = pf_wage * (rules["epf"]["mandatory_pct"] / 100.0)
        epf_mode_effective = "mandatory_12pct"
        epf_pct_effective = rules["epf"]["mandatory_pct"]
    else:
        mode = (epf_mode or "min").strip().lower()
        if mode not in ("min", "percent", "percentage"):
            mode = "min"
        if mode in ("percent", "percentage"):
            pct = None if epf_pct is None or str(epf_pct).strip() == "" else float(epf_pct)
            if pct is None or pct <= 0:
                raise ValueError("EPF percentage is required when EPF mode is percentage")
            epf_amount = pf_wage * (pct / 100.0)
            epf_mode_effective = "percent"
            epf_pct_effective = pct
        else:
            epf_amount = float(rules["epf"]["min_amount_if_above_threshold"])
            epf_mode_effective = "min"
            epf_pct_effective = None

    epf_statutory = epf_amount
    vpf_amount = vpf_monthly_amount(
        basic_salary=basic,
        dearness_allowance=da,
        vpf_monthly=vpf_monthly,
    )
    epf_amount = epf_statutory + vpf_amount
    eps_split = employer_pf_eps_split(
        basic_salary=basic,
        dearness_allowance=da,
        as_of=calc_as_of,
        unrestricted=unrestricted_pf,
    )
    hra_hint = hra_exemption_hint_old_regime(
        is_metro=bool(is_metro_hra),
        basic_monthly=basic,
        hra_monthly=hra_amount,
    )

    ptax_amount = professional_tax(gross, gender, month, state_code=ptax_state)

    esic_employee_amount = 0.0
    esic_employer_amount = 0.0
    esic_threshold = float(rules["esic"]["gross_threshold"])
    esic_applicable = gross < esic_threshold or bool(esic_once_covered)
    if esic_applicable and gross > 0:
        esic_employee_amount = employee_esic_monthly(gross, once_covered=esic_once_covered)
        esic_employer_amount = employer_esic_monthly(gross, once_covered=esic_once_covered)

    deductions = epf_amount + ptax_amount + esic_employee_amount
    policy = load_ctc_settings()
    lwf_amount = lwf_employee_monthly(
        ptax_state,
        month,
        policy_employee_yearly=float(policy.get("lwf_employee_yearly") or 0),
    )
    deductions += lwf_amount
    net = gross - deductions
    employer_costs = employer_costs_summary(basic, gross, mediclaim, da, **employer_kw, **stat_kw)
    fixed_ctc = annual_ctc_from_monthly(
        basic,
        hra_pct_val,
        allowance_total,
        mediclaim,
        dearness_allowance=da,
        **employer_kw,
        **stat_kw,
    )
    variable = max(0.0, float(variable_ctc_annual or 0))

    return {
        "inputs": {
            "basic_salary": _round2(basic),
            "dearness_allowance": _round2(da),
            "basic_wage": _round2(pf_wage),
            "hra_pct": _round2(hra_pct_val),
            "special_allowance": _round2(heads["special_allowance"]),
            "conveyance_allowance": _round2(heads["conveyance_allowance"]),
            "medical_allowance": _round2(heads["medical_allowance"]),
            "lta_allowance": _round2(heads["lta_allowance"]),
            "other_allowance": _round2(allowance_total),
            "epf_mode": epf_mode_effective,
            "epf_pct": _round2(epf_pct_effective) if epf_pct_effective is not None else None,
            "month": month,
            "gender": gender,
            "mediclaim_yearly": _round2(mediclaim),
            "variable_ctc_annual": _round2(variable),
            "include_pf_admin_in_ctc": include_pf_admin_in_ctc,
            "include_edli_in_ctc": include_edli_in_ctc,
            "include_statutory_bonus_in_ctc": include_statutory_bonus_in_ctc,
            "include_lwf_in_ctc": include_lwf_in_ctc,
            "include_nps_in_ctc": include_nps_in_ctc,
            "nps_employer_pct": nps_employer_pct,
            "vpf_monthly": _round2(vpf_amount),
            "reimbursement_monthly": _round2(reimbursement_monthly),
            "is_metro_hra": bool(is_metro_hra),
            "ptax_state": ptax_state,
        },
        "computed": {
            "basic_pct_of_monthly_ctc": _round2(
                basic_pct_of_monthly_ctc(
                    basic, da, hra_pct_val, allowance_total, mediclaim,
                    **component_kw,
                )
            ),
            "hra_amount": _round2(hra_amount),
            "epf_amount": _round2(epf_amount),
            "epf_statutory_amount": _round2(epf_statutory),
            "vpf_amount": _round2(vpf_amount),
            "ptax_amount": _round2(ptax_amount),
            "lwf_amount": _round2(lwf_amount),
            "esic_applicable": esic_applicable,
            "esic_covered": bool(esic_once_covered or (gross > 0 and gross < esic_threshold)),
            "esic_wage_ceiling": esic_threshold,
            "pf_wage_cap_monthly": rules["epf"]["basic_threshold"],
            "statutory_pack_id": rules["statutory_pack"]["id"],
            "statutory_pack_label": rules["statutory_pack"]["label"],
            "ptax_gender_unknown": not bool(gender and str(gender).strip()),
            "esic_employee_amount": _round2(esic_employee_amount),
            "esic_employer_amount": _round2(esic_employer_amount),
            "gross_salary": _round2(gross),
            "net_salary": _round2(net),
            "deductions_total": _round2(deductions),
            "gratuity_yearly": employer_costs["gratuity_yearly"],
            "gratuity_monthly": employer_costs["gratuity_monthly"],
            "employer_pf_yearly": employer_costs["employer_pf_yearly"],
            "employer_pf_monthly": employer_costs["employer_pf_monthly"],
            "employer_esic_yearly": employer_costs["employer_esic_yearly"],
            "employer_esic_monthly": employer_costs["employer_esic_monthly"],
            "pf_admin_yearly": employer_costs["pf_admin_yearly"],
            "pf_admin_monthly": employer_costs["pf_admin_monthly"],
            "edli_yearly": employer_costs["edli_yearly"],
            "edli_monthly": employer_costs["edli_monthly"],
            "statutory_bonus_yearly": employer_costs["statutory_bonus_yearly"],
            "statutory_bonus_monthly": employer_costs["statutory_bonus_monthly"],
            "lwf_employer_yearly": employer_costs["lwf_employer_yearly"],
            "lwf_employer_monthly": employer_costs["lwf_employer_monthly"],
            "nps_employer_yearly": employer_costs.get("nps_employer_yearly", 0),
            "nps_employer_monthly": employer_costs.get("nps_employer_monthly", 0),
            "eps_contribution_monthly": employer_costs.get("eps_contribution_monthly", 0),
            "eps_contribution_yearly": employer_costs.get("eps_contribution_yearly", 0),
            "epf_er_contribution_monthly": employer_costs.get("epf_er_contribution_monthly", 0),
            "epf_er_contribution_yearly": employer_costs.get("epf_er_contribution_yearly", 0),
            "reimbursement_monthly": _round2(reimbursement_monthly),
            "hra_exemption_hint": hra_hint,
            "mediclaim_yearly": employer_costs["mediclaim_yearly"],
            "include_pf_admin_in_ctc": include_pf_admin_in_ctc,
            "include_edli_in_ctc": include_edli_in_ctc,
            "include_statutory_bonus_in_ctc": include_statutory_bonus_in_ctc,
            "include_lwf_in_ctc": include_lwf_in_ctc,
            "include_nps_in_ctc": include_nps_in_ctc,
            "is_metro_hra": bool(is_metro_hra),
            "ptax_state": ptax_state,
            "annual_ctc_total": _round2(fixed_ctc),
            "fixed_ctc_annual": _round2(fixed_ctc),
            "variable_ctc_annual": _round2(variable),
            "total_ctc_annual": _round2(total_ctc_annual(fixed_ctc, variable)),
        },
        "rules": rules,
    }


def _automatic_ctc(*, annual_ctc, **inputs):
    """Balance the special allowance against the same forward calculation used on save."""
    monthly = annual_ctc / 12
    inputs.pop("other_allowance", None)
    # Start at the centre of the basic wage band. Preserve explicit DA and other heads.
    policy = load_ctc_settings()
    midpoint = (float(policy["basic_min_pct_of_ctc"]) + float(policy["basic_max_pct_of_ctc"])) / 2
    inputs["basic_salary"] = _round2(monthly * midpoint / 100 - inputs["dearness_allowance"])
    inputs["special_allowance"] = 0
    if not math.isfinite(monthly) or inputs["basic_salary"] <= 0:
        raise ValueError("Enter a higher fixed CTC or adjust DA in Custom mode.")
    for _ in range(12):
        result = _ctc_calculate(**inputs)
        difference = annual_ctc - result["computed"]["fixed_ctc_annual"]
        if abs(difference) <= 1:
            result["derived"] = {**result["inputs"], "annual_ctc": annual_ctc}
            return result
        balance = _round2(inputs["special_allowance"] + difference / 12)
        if balance < 0:
            break
        inputs["special_allowance"] = balance
    raise ValueError("These components cannot match the fixed CTC. Review allowances in Custom mode.")


def _ctc_reverse_from_annual(
    *,
    annual_ctc,
    dearness_allowance=0,
    other_allowance=0,
    special_allowance=0,
    conveyance_allowance=0,
    medical_allowance=0,
    lta_allowance=0,
    hra_pct,
    epf_mode,
    epf_pct,
    month,
    gender,
    mediclaim_yearly=0,
    variable_ctc_annual=0,
    include_pf_admin_in_ctc=True,
    include_edli_in_ctc=True,
    include_statutory_bonus_in_ctc=False,
    statutory_bonus_pct=8.33,
    include_lwf_in_ctc=False,
    lwf_employer_yearly_amount=12.0,
    include_nps_in_ctc=False,
    nps_employer_pct=10.0,
    vpf_monthly=0,
    reimbursement_monthly=0,
    is_metro_hra=False,
    ptax_state="MH",
    as_of=None,
    unrestricted_pf=False,
    esic_once_covered=False,
    apply_bonus_eligibility=True,
):
    """
    Derive Basic from fixed annual CTC including employer PF, ESIC, mediclaim, gratuity.
    """
    lwf_employer_yearly_amount = lwf_employer_yearly_for_state(
        ptax_state, policy_employer_yearly=lwf_employer_yearly_amount)
    heads, allowance_total = normalize_allowance_heads(
        special_allowance=special_allowance,
        conveyance_allowance=conveyance_allowance,
        medical_allowance=medical_allowance,
        lta_allowance=lta_allowance,
        other_allowance=other_allowance,
    )
    employer_kw = dict(
        include_pf_admin_in_ctc=include_pf_admin_in_ctc,
        include_edli_in_ctc=include_edli_in_ctc,
        include_statutory_bonus_in_ctc=include_statutory_bonus_in_ctc,
        statutory_bonus_pct=statutory_bonus_pct,
        include_lwf_in_ctc=include_lwf_in_ctc,
        lwf_employer_yearly_amount=lwf_employer_yearly_amount,
        include_nps_in_ctc=include_nps_in_ctc,
        nps_employer_pct_of_basic=nps_employer_pct,
    )
    solved = reverse_ctc_breakup(
        annual_ctc,
        hra_pct,
        allowance_total=allowance_total,
        mediclaim_yearly=mediclaim_yearly,
        dearness_allowance=dearness_allowance,
        variable_ctc_annual=variable_ctc_annual,
        **employer_kw,
        special_allowance=heads["special_allowance"],
        conveyance_allowance=heads["conveyance_allowance"],
        medical_allowance=heads["medical_allowance"],
        lta_allowance=heads["lta_allowance"],
    )
    result = _ctc_calculate(
        basic_salary=solved["basic_salary"],
        dearness_allowance=solved["dearness_allowance"],
        special_allowance=solved["special_allowance"],
        conveyance_allowance=solved["conveyance_allowance"],
        medical_allowance=solved["medical_allowance"],
        lta_allowance=solved["lta_allowance"],
        other_allowance=solved["other_allowance"],
        hra_pct=solved["hra_pct"],
        epf_mode=epf_mode,
        epf_pct=epf_pct,
        month=month,
        gender=gender,
        mediclaim_yearly=mediclaim_yearly,
        variable_ctc_annual=variable_ctc_annual,
        ptax_state=ptax_state,
        vpf_monthly=vpf_monthly,
        reimbursement_monthly=reimbursement_monthly,
        is_metro_hra=is_metro_hra,
        include_pf_admin_in_ctc=include_pf_admin_in_ctc,
        include_edli_in_ctc=include_edli_in_ctc,
        include_statutory_bonus_in_ctc=include_statutory_bonus_in_ctc,
        statutory_bonus_pct=statutory_bonus_pct,
        include_lwf_in_ctc=include_lwf_in_ctc,
        lwf_employer_yearly_amount=lwf_employer_yearly_amount,
        include_nps_in_ctc=include_nps_in_ctc,
        nps_employer_pct=nps_employer_pct,
        as_of=as_of,
        unrestricted_pf=unrestricted_pf,
        esic_once_covered=esic_once_covered,
        apply_bonus_eligibility=apply_bonus_eligibility,
    )
    result["computed"]["annual_ctc_total"] = _round2(solved.get("annual_ctc_computed") or 0)
    result["computed"]["fixed_ctc_annual"] = _round2(solved.get("annual_ctc_computed") or 0)
    result["computed"]["total_ctc_annual"] = _round2(
        total_ctc_annual(solved.get("annual_ctc_computed"), variable_ctc_annual)
    )
    result["computed"]["mediclaim_yearly"] = _round2(mediclaim_yearly or 0)
    result["derived"] = {
        "annual_ctc": solved["annual_ctc"],
        "annual_ctc_computed": solved.get("annual_ctc_computed"),
        "fixed_ctc_annual": solved.get("fixed_ctc_annual"),
        "variable_ctc_annual": solved.get("variable_ctc_annual"),
        "total_ctc_annual": solved.get("total_ctc_annual"),
        "basic_salary": solved["basic_salary"],
        "dearness_allowance": solved.get("dearness_allowance", 0),
        "hra_amount": solved["hra_amount"],
        "hra_pct": solved["hra_pct"],
        "special_allowance": solved.get("special_allowance", 0),
        "conveyance_allowance": solved.get("conveyance_allowance", 0),
        "medical_allowance": solved.get("medical_allowance", 0),
        "lta_allowance": solved.get("lta_allowance", 0),
        "other_allowance": solved["other_allowance"],
        "monthly_gross": solved["gross_salary"],
        "mediclaim_yearly": solved.get("mediclaim_yearly", 0),
        "employer_costs": solved.get("employer_costs", {}),
    }
    return result


def _recompute_saved_ctc_row(row, data=None):
    """Server-side statutory recompute — ignore client employer/deduction amounts."""
    data = data or {}
    heads, _total = _parse_ctc_allowances({
        "special_allowance": row.special_allowance,
        "conveyance_allowance": row.conveyance_allowance,
        "medical_allowance": row.medical_allowance,
        "lta_allowance": row.lta_allowance,
        "other_allowance": row.other_allowance,
    })
    row.special_allowance = heads["special_allowance"]
    row.conveyance_allowance = heads["conveyance_allowance"]
    row.medical_allowance = heads["medical_allowance"]
    row.lta_allowance = heads["lta_allowance"]
    _sync_ctc_allowance_heads(row)
    include_pf, include_edli = _ctc_include_flags_from_row(row)
    include_bonus, include_lwf, bonus_pct, lwf_y = _ctc_bonus_lwf_from_row(row)
    vpf, include_nps, nps_pct, reimb = _ctc_advanced_from_row(row)
    stat = _ctc_stat_kwargs(data, row)
    gender = _resolve_employee_gender(row.admin_id, data=data)
    result = _ctc_calculate(
        basic_salary=row.basic_salary,
        dearness_allowance=row.dearness_allowance,
        special_allowance=row.special_allowance,
        conveyance_allowance=row.conveyance_allowance,
        medical_allowance=row.medical_allowance,
        lta_allowance=row.lta_allowance,
        other_allowance=row.other_allowance,
        hra_pct=row.hra_pct,
        epf_mode=row.epf_mode or data.get("epf_mode"),
        epf_pct=row.epf_pct if row.epf_pct is not None else data.get("epf_pct"),
        month=row.ptax_month or data.get("month") or data.get("ptax_month"),
        gender=gender,
        mediclaim_yearly=row.mediclaim_yearly,
        variable_ctc_annual=row.variable_ctc_annual,
        include_pf_admin_in_ctc=include_pf,
        include_edli_in_ctc=include_edli,
        include_statutory_bonus_in_ctc=include_bonus,
        statutory_bonus_pct=bonus_pct,
        include_lwf_in_ctc=include_lwf,
        lwf_employer_yearly_amount=lwf_y,
        include_nps_in_ctc=include_nps,
        nps_employer_pct=nps_pct,
        vpf_monthly=vpf,
        reimbursement_monthly=reimb,
        is_metro_hra=_resolve_metro_hra(row.admin_id, data=data, row=row),
        ptax_state=_resolve_ptax_state(row.admin_id, data=data, row=row),
        **stat,
    )
    inputs = result["inputs"]
    computed = result["computed"]
    row.basic_salary = inputs["basic_salary"]
    row.dearness_allowance = inputs["dearness_allowance"]
    row.hra_pct = inputs["hra_pct"]
    row.hra = computed.get("hra_amount")
    row.gross_salary = computed.get("gross_salary")
    row.net_salary = computed.get("net_salary")
    row.epf = computed.get("epf_amount")
    row.epf_mode = inputs["epf_mode"]
    row.epf_pct = inputs["epf_pct"]
    row.ptax_state = inputs["ptax_state"]
    row.esic = computed.get("esic_employee_amount")
    row.esic_employer = computed.get("esic_employer_amount")
    row.ptax = computed.get("ptax_amount")
    row.deductions_total = computed.get("deductions_total")
    row.annual_ctc_computed = computed.get("fixed_ctc_annual")
    if computed.get("esic_covered"):
        row.esic_covered = True
    _apply_employer_costs_to_row(row, computed)


def _sync_annual_ctc_computed(row):
    """Recompute fixed annual CTC from components (not rounded gross snapshot)."""
    basic = float(row.basic_salary or 0)
    if basic <= 0 and not float(row.dearness_allowance or 0):
        return
    hra_pct = float(row.hra_pct if row.hra_pct is not None else 40)
    da = float(row.dearness_allowance or 0)
    _, allowance_total = _allowances_from_ctc_row(row)
    mediclaim = float(row.mediclaim_yearly or 0)
    include_pf, include_edli = _ctc_include_flags_from_row(row)
    include_bonus, include_lwf, bonus_pct, lwf_y = _ctc_bonus_lwf_from_row(row)
    _vpf, include_nps, nps_pct, _reimb = _ctc_advanced_from_row(row)
    employer_kw = dict(
        include_pf_admin_in_ctc=include_pf,
        include_edli_in_ctc=include_edli,
        include_statutory_bonus_in_ctc=include_bonus,
        statutory_bonus_pct=bonus_pct,
        include_lwf_in_ctc=include_lwf,
        lwf_employer_yearly_amount=lwf_y,
        include_nps_in_ctc=include_nps,
        nps_employer_pct_of_basic=nps_pct,
    )
    component_kw = {
        k: v
        for k, v in employer_kw.items()
        if not k.startswith("include_nps") and not k.startswith("nps_")
    }
    _b, _da, _hra, _o, gross = monthly_components(
        basic,
        da,
        hra_pct,
        allowance_total,
        apply_floor=True,
        mediclaim_yearly=mediclaim,
        **component_kw,
    )
    row.annual_ctc_computed = _round2(
        annual_ctc_from_monthly(
            basic, hra_pct, allowance_total, mediclaim, dearness_allowance=da,
            **employer_kw,
        )
    )
    row.gross_salary = _round2(gross)
    costs = employer_costs_summary(basic, gross, mediclaim, da, **employer_kw)
    _apply_employer_costs_to_row(row, costs)
    _sync_ctc_allowance_heads(row)


_EMP_ACC_STRING_FIELDS = (
    "function",
    "designation",
    "location",
    "bank_details",
    "tax_regime",
    "pan",
    "uan",
    "pf_account_number",
    "esi_number",
    "pran",
)


def _get_uploads_root():
    """Single source for uploads directory. Use UPLOADS_ROOT in production if files live elsewhere."""
    root = current_app.config.get("UPLOADS_ROOT")
    if root and str(root).strip():
        return os.path.abspath(str(root).strip())
    return os.path.abspath(os.path.join(current_app.root_path, "..", "uploads"))






@Accounts.route("/employee-type-count", methods=["GET"])
@jwt_required()
def employee_type_count():
    email = get_jwt().get("email")
    admin = current_admin()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    # Group by emp_type and count
    results = db.session.query(
        Admin.emp_type,
        func.count(Admin.id)
    ).filter(
        admin_tenant_clause(),
        Admin.is_active == True,
        Admin.is_exited == False
    ).group_by(
        Admin.emp_type
    ).all()

    data = []
    for emp_type, count in results:
        data.append({
            "emp_type": emp_type if emp_type else "Not Assigned",
            "count": count
        })

    return jsonify({
        "success": True,
        "data": data
    }), 200




@Accounts.route("/employees-by-type-circle", methods=["GET"])
@jwt_required()
def employees_by_type_and_circle():
    email = get_jwt().get("email")
    admin = current_admin()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    emp_type = request.args.get("emp_type")
    circle = request.args.get("circle")

    if not emp_type or not circle:
        return jsonify({
            "success": False,
            "message": "emp_type and circle are required"
        }), 400

    from .attendance_engine import attendance_breakdown, load_attendance_month_context, preload_attendance
    from .plan_features import has_feature
    from .work_schedule import saturday_working

    today = datetime.now(IST).date()
    try:
        start = date(int(request.args.get("year", today.year)), int(request.args.get("month", today.month)), 1)
        if not 1900 <= start.year <= 9998:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify(success=False, message="Choose a valid payroll month."), 400
    selected_year, selected_month = start.year, start.month
    end = start.replace(day=calendar.monthrange(selected_year, selected_month)[1])

    employees = tenant_admin_query().filter(
        Admin.emp_type == emp_type,
        Admin.circle == circle,
        Admin.is_active == True,
        or_(Admin.is_exited == False, Admin.is_exited.is_(None))
    ).all()

    ids = [emp.id for emp in employees]
    if "breakdown" in request.args:
        employee_id = request.args.get("breakdown", type=int)
        if employee_id not in ids:
            return jsonify(success=False, message="Employee not found in this roster."), 404
        context = load_attendance_month_context(employee_id, selected_year, selected_month,
                                                include_pending=False, today=today)
        return jsonify(success=True, **attendance_breakdown(context))

    data = []
    grouped = preload_attendance(ids, start, end)
    details = {r.admin_id: r for r in Employee.query.filter(Employee.admin_id.in_(ids))}
    documents = {r.admin_id: r for r in UploadDoc.query.filter(UploadDoc.admin_id.in_(ids))}
    forms = {r.admin_id: r for r in Form16.query.filter(Form16.admin_id.in_(ids)).order_by(Form16.id)}
    payrolls = {r.admin_id: r for r in MonthlyPayroll.query.with_entities(
        MonthlyPayroll.admin_id, MonthlyPayroll.actual_working_days, MonthlyPayroll.status
    ).filter(MonthlyPayroll.admin_id.in_(ids), MonthlyPayroll.month_num == selected_month,
             MonthlyPayroll.year == str(selected_year))} if has_feature("account_payroll") else {}
    for emp in employees:
        employee_details = details.get(emp.id)
        upload_doc = documents.get(emp.id)
        latest_form16 = forms.get(emp.id)
        saved = payrolls.get(emp.id)
        ctx = load_attendance_month_context(emp.id, selected_year, selected_month, today=today,
                                            include_pending=False, preloaded=grouped)
        totals = attendance_breakdown(ctx)["totals"]

        data.append({
            "id": emp.id,
            "emp_id": emp.emp_id,
            "first_name": employee_details.name if employee_details and employee_details.name else emp.first_name,
            "email": employee_details.email if employee_details and employee_details.email else emp.email,
            "mobile": emp.mobile,
            "working_days": totals["payable"],
            "attendance": totals,
            "saved_days": saved.actual_working_days if saved else None,
            "payroll_status": saved.status if saved else None,
            "bank_details_available": bool(upload_doc and upload_doc.passbook_front),
            "bank_details_path": upload_doc.passbook_front if upload_doc else None,
            "documents": _serialize_upload_doc(upload_doc),
            "form16_available": bool(latest_form16 and latest_form16.file_path),
            "form16_path": latest_form16.file_path if latest_form16 else None
        })

    return jsonify({
        "success": True,
        "count": len(data),
        "employees": data,
        "as_of": min(today, end).isoformat(),
        "saturday_working": saturday_working(start, emp_type, tenant_id_for_admin(admin)),
        "period": start.strftime("%Y-%m"),
    }), 200


def _serialize_upload_doc(upload_doc):
    """Identity fields + file paths for Accounts / HR document views."""
    if not upload_doc:
        return {}
    from .auth import _upload_doc_profile_dict
    return _upload_doc_profile_dict(upload_doc)


@Accounts.route("/employee-documents/<int:admin_id>", methods=["GET"])
@jwt_required()
def employee_documents(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    from .plan_features import can_access_accounts_panel

    if not can_access_accounts_panel(get_jwt() or {}):
        return jsonify({
            "success": False,
            "message": "Accounts access required"
        }), 403

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    upload_doc = UploadDoc.query.filter_by(admin_id=admin_id).first()
    latest_form16 = Form16.query.filter_by(admin_id=admin_id).order_by(Form16.id.desc()).first()

    return jsonify({
        "success": True,
        "documents": _serialize_upload_doc(upload_doc),
        "form16_path": latest_form16.file_path if latest_form16 else None
    }), 200


@Accounts.route("/form16/upload", methods=["POST"])
@jwt_required()
def upload_form16():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    admin_id = request.form.get("admin_id", type=int)
    financial_year = (request.form.get("financial_year") or "").strip()
    file = request.files.get("form16_file")

    if not admin_id or not financial_year or not file:
        return jsonify({
            "success": False,
            "message": "admin_id, financial_year and form16_file are required"
        }), 400

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    safe_name = secure_filename(file.filename)
    cert_type = (request.form.get("certificate_type") or "upload_manual").strip().lower()
    part_type = (request.form.get("part_type") or "combined").strip().lower()
    is_official = cert_type == "official_traces"
    if is_official and not safe_name.lower().endswith(".pdf"):
        return jsonify({
            "success": False,
            "message": "Official TRACES Form 16 must be uploaded as PDF.",
        }), 400

    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    import uuid as _uuid

    final_name = f"{admin_id}_{financial_year}_{timestamp}_{_uuid.uuid4().hex[:10]}_{safe_name}"
    abs_path, rel_path = tenant_upload_path(
        _get_uploads_root(), f"form16/{final_name}", tenant_id_for_admin(target_admin)
    )
    file.save(abs_path)

    data_source = "official_traces" if is_official else (request.form.get("data_source") or "upload_manual").strip()

    form16 = Form16(
        admin_id=admin_id,
        financial_year=financial_year,
        file_path=rel_path,
        parsed_gross_salary=request.form.get("parsed_gross_salary", type=float),
        parsed_tds_deducted=request.form.get("parsed_tds_deducted", type=float),
        parsed_taxable_income=request.form.get("parsed_taxable_income", type=float),
        parsed_annual_tax=request.form.get("parsed_annual_tax", type=float),
        data_source=data_source or "upload_manual",
        certificate_type=cert_type or "upload_manual",
        part_type=part_type if part_type in ("part_a", "part_b", "combined") else "combined",
    )
    db.session.add(form16)
    db.session.commit()

    # Notify employee (and CC Accounts) about Form 16 upload
    try:
        send_form16_uploaded_email(target_admin, financial_year)
    except Exception:
        current_app.logger.warning(
            f"Form16 upload email failed for admin_id={admin_id}"
        )

    variance_result = None
    try:
        variance_result = form16_variance_svc.notify_form16_variance_if_needed(admin_id, financial_year)
    except Exception:
        current_app.logger.warning("Form16 variance check failed for admin_id=%s", admin_id)

    return jsonify({
        "success": True,
        "message": "Form 16 uploaded successfully",
        "file_path": form16.file_path,
        "certificate_type": form16.certificate_type,
        "part_type": form16.part_type,
        "variance_alert": variance_result,
    }), 201


@Accounts.route("/form16/history/<int:admin_id>", methods=["GET"])
@jwt_required()
def form16_history(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != admin.id:
        return jsonify({
            "success": False,
            "message": "You can only view your own Form 16 history"
        }), 403

    blocked = require_sensitive_for_employee(admin, admin_id)
    if blocked:
        return blocked

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    rows = Form16.query.filter_by(admin_id=admin_id).order_by(Form16.created_at.desc(), Form16.id.desc()).all()
    history = []
    for row in rows:
        history.append({
            "id": row.id,
            "financial_year": row.financial_year,
            "file_path": row.file_path,
            "created_at": isoformat_api(row.created_at),
            "parsed_gross_salary": float(row.parsed_gross_salary) if row.parsed_gross_salary is not None else None,
            "parsed_tds_deducted": float(row.parsed_tds_deducted) if row.parsed_tds_deducted is not None else None,
            "parsed_taxable_income": float(row.parsed_taxable_income) if row.parsed_taxable_income is not None else None,
            "parsed_annual_tax": float(row.parsed_annual_tax) if row.parsed_annual_tax is not None else None,
            "data_source": row.data_source,
            "certificate_type": getattr(row, "certificate_type", None) or row.data_source,
            "part_type": getattr(row, "part_type", None),
            "is_official_traces": (
                (getattr(row, "certificate_type", None) or "").lower() == "official_traces"
                or (row.data_source or "").lower() == "official_traces"
            ),
        })

    return jsonify({
        "success": True,
        "history": history
    }), 200


@Accounts.route("/form16/bulk-upload", methods=["POST"])
@jwt_required()
def bulk_upload_form16():
    email = get_jwt().get("email")
    admin_user = current_admin()
    if not admin_user:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    financial_year = (request.form.get("financial_year") or "").strip()
    files = request.files.getlist("form16_files")

    if not financial_year or not files:
        return jsonify({
            "success": False,
            "message": "financial_year and form16_files are required"
        }), 400

    saved_docs = []
    unmatched_files = []

    for file in files:
        if not file or not file.filename or not file.filename.strip():
            continue

        original_name = secure_filename(file.filename)
        base_name = os.path.splitext(original_name)[0]
        emp_id_part = base_name[:5].upper()

        target_admin = tenant_admin_query().filter(
            func.upper(func.coalesce(Admin.emp_id, "")).like(f"%{emp_id_part}%")
        ).first()

        if not target_admin:
            unmatched_files.append({
                "filename": original_name,
                "reason": f"No employee match (emp_id like '{emp_id_part}')"
            })
            continue

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        final_name = f"{target_admin.id}_{financial_year}_{timestamp}_{original_name}"
        abs_path, rel_path = tenant_upload_path(
            _get_uploads_root(), f"form16/{final_name}", tenant_id_for_admin(target_admin)
        )
        file.save(abs_path)

        doc = Form16(
            admin_id=target_admin.id,
            financial_year=financial_year,
            file_path=rel_path
        )
        db.session.add(doc)
        saved_docs.append(target_admin)

    db.session.commit()

    email_failures = []
    for target_admin in saved_docs:
        success, message = send_form16_uploaded_email(target_admin, financial_year)
        if not success:
            email_failures.append({
                "email": target_admin.email,
                "reason": message
            })

    errors = [f"{item['filename']}: {item['reason']}" for item in unmatched_files]
    email_failure_messages = [f"{item['email']}: {item['reason']}" for item in email_failures]

    return jsonify({
        "success": True,
        "message": "Bulk Form16 upload processed",
        "uploaded_count": len(saved_docs),
        "unmatched_files": unmatched_files,
        "email_failure_details": email_failures,
        "errors": errors,
        "email_failures": email_failure_messages
    }), 201


@Accounts.route("/payslip/upload", methods=["POST"])
@jwt_required()
def upload_payslip():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    admin_id = request.form.get("admin_id", type=int)
    month = (request.form.get("month") or "").strip()
    year = (request.form.get("year") or "").strip()
    file = request.files.get("payslip_file")

    if not admin_id or not month or not year or not file:
        return jsonify({
            "success": False,
            "message": "admin_id, month, year and payslip_file are required"
        }), 400

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    safe_name = secure_filename(file.filename)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    import uuid as _uuid

    final_name = f"{admin_id}_{month}_{year}_{timestamp}_{_uuid.uuid4().hex[:10]}_{safe_name}"
    abs_path, rel_path = tenant_upload_path(
        _get_uploads_root(), f"payslips/{final_name}", tenant_id_for_admin(target_admin)
    )
    file.save(abs_path)

    payslip = PaySlip(
        admin_id=admin_id,
        month=month,
        year=year,
        file_path=rel_path
    )
    db.session.add(payslip)
    db.session.commit()

    # Notify employee (and CC Accounts) about payslip upload
    try:
        send_payslip_uploaded_email(target_admin, month, year)
    except Exception:
        current_app.logger.warning(
            f"Payslip upload email failed for admin_id={admin_id}"
        )

    return jsonify({
        "success": True,
        "message": "Payslip uploaded successfully",
        "file_path": payslip.file_path
    }), 201


@Accounts.route("/payslip/bulk-upload", methods=["POST"])
@jwt_required()
def bulk_upload_payslips():
    email = get_jwt().get("email")
    admin_user = current_admin()
    if not admin_user:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    month = (request.form.get("month") or "").strip()
    year = (request.form.get("year") or "").strip()
    files = request.files.getlist("payslip_files")

    if not month or not year or not files:
        return jsonify({
            "success": False,
            "message": "month, year and payslip_files are required"
        }), 400

    saved_slips = []
    unmatched_files = []

    for file in files:
        if not file or not file.filename or not file.filename.strip():
            continue

        original_name = secure_filename(file.filename)
        base_name = os.path.splitext(original_name)[0]
        emp_id_part = base_name[:5].upper()

        target_admin = tenant_admin_query().filter(
            func.upper(func.coalesce(Admin.emp_id, "")).like(f"%{emp_id_part}%")
        ).first()

        if not target_admin:
            unmatched_files.append({
                "filename": original_name,
                "reason": f"No employee match (emp_id like '{emp_id_part}')"
            })
            continue

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        import uuid as _uuid

        final_name = f"{target_admin.id}_{month}_{year}_{timestamp}_{_uuid.uuid4().hex[:10]}_{original_name}"
        abs_path, rel_path = tenant_upload_path(
            _get_uploads_root(), f"payslips/{final_name}", tenant_id_for_admin(target_admin)
        )
        file.save(abs_path)

        slip = PaySlip(
            admin_id=target_admin.id,
            month=month,
            year=year,
            file_path=rel_path
        )
        db.session.add(slip)
        saved_slips.append((target_admin, original_name))

    db.session.commit()

    email_failures = []
    for target_admin, _ in saved_slips:
        success, message = send_payslip_uploaded_email(target_admin, month, year)
        if not success:
            email_failures.append({
                "email": target_admin.email,
                "reason": message
            })

    errors = [f"{item['filename']}: {item['reason']}" for item in unmatched_files]
    email_failure_messages = [f"{item['email']}: {item['reason']}" for item in email_failures]

    return jsonify({
        "success": True,
        "message": "Bulk payslip upload processed",
        "uploaded_count": len(saved_slips),
        "unmatched_files": unmatched_files,
        "email_failure_details": email_failures,
        "errors": errors,
        "email_failures": email_failure_messages
    }), 201


@Accounts.route("/payslip/history/<int:admin_id>", methods=["GET"])
@jwt_required()
def payslip_history(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    # Option A: employee can only fetch their own; Accounts/HR/Admin can fetch any
    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != admin.id:
        return jsonify({
            "success": False,
            "message": "You can only view your own payslip history"
        }), 403

    blocked = require_sensitive_for_employee(admin, admin_id)
    if blocked:
        return blocked

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    rows = PaySlip.query.filter_by(admin_id=admin_id).order_by(PaySlip.id.desc()).all()
    history = []
    for row in rows:
        history.append({
            "id": row.id,
            "month": row.month,
            "year": row.year,
            "file_path": row.file_path
        })

    return jsonify({
        "success": True,
        "history": history
    }), 200


@Accounts.route("/ctc-breakup/<int:admin_id>", methods=["GET"])
@jwt_required()
def get_ctc_breakup(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    err, decision = _compensation_read_decision(admin, admin_id)
    if err:
        return err

    from . import ctc_approval_service as ctc_appr
    from .compensation_visibility import apply_visibility, log_compensation_view

    row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    pending = ctc_appr.pending_for_employee(admin_id)
    log_compensation_view(admin, admin_id, "ctc_breakup", decision.status)
    return jsonify(apply_visibility({
        "success": True,
        "ctc_breakup": _ctc_dict_with_advanced(row) if row else None,
        "pending_request": pending.to_dict() if pending else None,
        "approval": ctc_appr.approval_settings(),
    }, decision)), 200


@Accounts.route("/ctc-breakup/<int:admin_id>/pdf", methods=["GET"])
@jwt_required()
def download_ctc_annexure_pdf(admin_id):
    from . import ctc_annexure_service as ctc_pdf

    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    err, decision = _compensation_read_decision(admin, admin_id, export=True)
    if err:
        return err
    from .compensation_visibility import log_compensation_view

    log_compensation_view(admin, admin_id, "ctc_breakup_pdf", decision.status)

    row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    if not row:
        return jsonify({"success": False, "message": "No CTC breakup on file"}), 404

    try:
        _sync_annual_ctc_computed(row)
        db.session.commit()
        pdf_buffer = ctc_pdf.generate_ctc_annexure_pdf(admin_id)
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 400

    emp_no = (getattr(target_admin, "emp_id", None) or str(admin_id)).strip()
    emp_name = (
        getattr(target_admin, "first_name", None)
        or getattr(target_admin, "user_name", None)
        or "employee"
    ).strip()
    safe_name = re.sub(r"[^\w\-]+", "-", emp_name, flags=re.UNICODE).strip("-") or "employee"
    filename = f"ctc-annexure-{emp_no}-{safe_name}.pdf".replace(" ", "-")
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@Accounts.route("/ctc-policy", methods=["GET", "PUT"])
@jwt_required()
def ctc_policy():
    """Company-wide CTC structuring policy (Accounts / HR only for PUT)."""
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    if not _can_edit_employee_ctc(admin):
        return jsonify(success=False, message="Payroll settings access required."), 403
    if request.method == "GET":
        return jsonify({"success": True, "policy": ctc_policy_payload()}), 200

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify(success=False, message="Provide changed settings."), 400
    from .ctc_settings import _BOOL_KEYS, _FLOAT_KEYS
    if set(data) - {*_BOOL_KEYS, *_FLOAT_KEYS, "default_ptax_state"}:
        return jsonify(success=False, message="Use the statutory update workflow to change rules."), 400
    if any(type(data[k]) is not bool for k in data.keys() & set(_BOOL_KEYS)):
        return jsonify(success=False, message="Invalid policy switch."), 400
    if any(not _is_unsigned_amount(data[k]) for k in data.keys() & set(_FLOAT_KEYS)):
        return jsonify(success=False, message="Enter valid non-negative numbers."), 400
    current = ctc_policy_payload()
    if "default_ptax_state" in data and data["default_ptax_state"] not in [s["code"] for s in current["ptax_states"]]:
        return jsonify(success=False, message="Choose a valid professional tax state."), 400
    for pct in ("hra", "basic"):
        suffix = "_pct" if pct == "hra" else "_pct_of_ctc"
        lower, upper = [float(data.get(k, current[k])) for k in
                        (pct + "_min" + suffix, pct + "_max" + suffix)]
        if not 0 <= lower <= upper <= 100:
            return jsonify(success=False, message="Check the salary percentage range."), 400
        if pct == "hra" and "default_hra_pct" in data and not lower <= float(data["default_hra_pct"]) <= upper:
            return jsonify(success=False, message="Default HRA must be within the company range."), 400
    try:
        _validate_ctc_amounts(data)
        save_ctc_settings(data, admin_id=admin.id)
        return jsonify({"success": True, "policy": ctc_policy_payload()}), 200
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@Accounts.route("/ctc-policy/recalc-candidates", methods=["GET"])
@jwt_required()
def ctc_recalc_candidates():
    admin = current_admin()
    if not admin or not _can_edit_employee_ctc(admin):
        return jsonify({"success": False, "message": "Access denied"}), 403
    from . import ctc_approval_service as ctc_appr
    if request.args.get("summary") == "1":
        return jsonify(success=True, count=ctc_appr.recalc_candidate_count()), 200
    caps = ctc_appr.recalc_queue_caps()
    return jsonify({
        "success": True,
        "candidates": ctc_appr.recalc_candidates(),
        "previous_pf_wage_cap_monthly": caps["previous_pf_wage_cap_monthly"],
        "current_pf_wage_cap_monthly": caps["current_pf_wage_cap_monthly"],
    }), 200


@Accounts.route("/ctc-policy/adopt-pack", methods=["POST"])
@jwt_required()
def ctc_adopt_pack():
    admin = current_admin()
    if not admin or not _can_edit_employee_ctc(admin):
        return jsonify({"success": False, "message": "Access denied"}), 403
    from . import ctc_approval_service as ctc_appr
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict) or type(data.get("include_recalc", False)) is not bool:
        return jsonify(success=False, message="Invalid update options."), 400
    pack_id = str(data.get("pack_id") or "").strip()
    if pack_id != ctc_policy_payload()["statutory"]["active_pack"]["id"]:
        return jsonify(success=False, message="The statutory rules changed. Reload and review the current update."), 409
    if not pack_id:
        return jsonify({"success": False, "message": "pack_id is required"}), 400
    try:
        req, applied = ctc_appr.submit_statutory_adopt(
            actor=admin,
            pack_id=pack_id,
            include_recalc=bool(data.get("include_recalc")),
            note=data.get("note"),
        )
        if applied:
            _apply_approved_change_request(req, admin.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 400
    return jsonify({
        "success": True,
        "applied": applied,
        "pending_request": req.to_dict(),
        "message": "Statutory pack published" if applied else f"Pack adopt submitted — {req.status.replace('_', ' ')}",
        "policy": ctc_policy_payload(),
    }), 200


@Accounts.route("/ctc-approvals/<int:req_id>/decide", methods=["POST"])
@jwt_required()
def ctc_accounts_decide(req_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    from . import ctc_approval_service as ctc_appr
    from .models.ctc_change_request import CTCChangeRequest
    from .tenant_context import tenant_column_clause
    req = CTCChangeRequest.query.filter(CTCChangeRequest.id == req_id, tenant_column_clause(CTCChangeRequest.tenant_id)).with_for_update().first()
    if not req:
        return jsonify({"success": False, "message": "Request not found"}), 404
    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "").strip().lower()
    step = "hr"
    if action == "cancel":
        step = "hr"
    elif req.status == "pending_admin":
        step = "admin"
    elif req.status == "pending_hr":
        step = "hr"
    else:
        return jsonify({"success": False, "message": "Use Finance to approve this request"}), 403
    try:
        req, apply_now = ctc_appr.decide(
            req, actor=admin, action=action, reason=data.get("reason"), step=step
        )
        if apply_now:
            _apply_approved_change_request(req, admin.id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 400
    return jsonify({"success": True, "request": req.to_dict()}), 200


@Accounts.route("/tds-settings", methods=["GET", "PUT"])
@jwt_required()
def tds_settings_route():
    """The company's TDS / payroll settings: employer name, TAN, PAN, declaration rules."""
    from . import tds_settings as tds_cfg

    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    if emp_type_lower not in ("account", "accounts", "accountant", "hr", "human resource", "admin"):
        return jsonify({"success": False, "message": "Access denied"}), 403

    if request.method == "GET":
        return jsonify({"success": True, "settings": tds_cfg.load_tds_settings()}), 200

    data = request.get_json(silent=True) or {}
    saved = tds_cfg.save_tds_settings(data, admin_id=admin.id)
    return jsonify({"success": True, "settings": saved}), 200


@Accounts.route("/ctc-breakup/calculate", methods=["POST"])
@jwt_required()
def calculate_ctc_breakup():
    """
    Calculates CTC breakup using current govt rules and employee gender.
    Expects JSON:
    {
      "admin_id": 123,
      "basic_salary": 50000,
      "hra_pct": 5,
      "other_allowance": 0,
      "epf_mode": "min" | "percent",
      "epf_pct": 8,
      "month": "2026-02"
    }
    """
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid admin_id"}), 400

    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != admin.id:
        return jsonify({"success": False, "message": "You can only calculate your own CTC breakup"}), 403

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    gender = _resolve_employee_gender(admin_id, data=data)

    try:
        _validate_ctc_amounts(data)
        heads, _allowance_total = _parse_ctc_allowances(data)
        include_pf, include_edli = _ctc_include_flags_from_data(data)
        include_bonus, include_lwf, bonus_pct, lwf_y = _ctc_bonus_lwf_from_data(data)
        vpf_m, include_nps, nps_pct, reimb_m = _ctc_advanced_from_data(data)
        is_metro = _resolve_metro_hra(admin_id, data=data)
        ptax_state = _resolve_ptax_state(admin_id, data=data)
        result = _ctc_calculate(
            basic_salary=_parse_amount(data.get("basic_salary")) or 0,
            dearness_allowance=_parse_amount(data.get("dearness_allowance")) or 0,
            other_allowance=_parse_amount(data.get("other_allowance")) or 0,
            special_allowance=heads["special_allowance"],
            conveyance_allowance=heads["conveyance_allowance"],
            medical_allowance=heads["medical_allowance"],
            lta_allowance=heads["lta_allowance"],
            hra_pct=data.get("hra_pct"),
            epf_mode=data.get("epf_mode"),
            epf_pct=data.get("epf_pct"),
            month=data.get("month"),
            gender=gender,
            mediclaim_yearly=_parse_amount(data.get("mediclaim_yearly")) or 0,
            variable_ctc_annual=_parse_amount(data.get("variable_ctc_annual")) or 0,
            include_pf_admin_in_ctc=include_pf,
            include_edli_in_ctc=include_edli,
            include_statutory_bonus_in_ctc=include_bonus,
            statutory_bonus_pct=bonus_pct,
            include_lwf_in_ctc=include_lwf,
            lwf_employer_yearly_amount=lwf_y,
            include_nps_in_ctc=include_nps,
            nps_employer_pct=nps_pct,
            vpf_monthly=vpf_m,
            reimbursement_monthly=reimb_m,
            is_metro_hra=is_metro,
            ptax_state=ptax_state,
            **_ctc_stat_kwargs(data),
        )
        return jsonify({"success": True, "data": result}), 200
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@Accounts.route("/ctc-breakup/reverse-calculate", methods=["POST"])
@jwt_required()
def reverse_calculate_ctc_breakup():
    """
    Derive Basic + DA and HRA from annual CTC; returns full computed breakup.
    Expects JSON:
    {
      "admin_id": 123,
      "annual_ctc": 500000,
      "other_allowance": 0,
      "hra_pct": 40,
      "epf_mode": "min" | "percent",
      "epf_pct": 8,
      "month": "2026-06"
    }
    """
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid admin_id"}), 400

    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in (
        "account", "accounts", "accountant", "hr", "human resource", "admin"
    )
    if not can_view_any and admin_id != admin.id:
        return jsonify({
            "success": False,
            "message": "You can only calculate your own CTC breakup",
        }), 403

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    gender = _resolve_employee_gender(admin_id, data=data)

    try:
        _validate_ctc_amounts(data)
    except ValueError as exc:
        return jsonify(success=False, message=str(exc)), 400
    annual_ctc = _parse_amount(data.get("annual_ctc"))
    if not annual_ctc or annual_ctc <= 0:
        return jsonify({
            "success": False,
            "message": "annual_ctc is required and must be greater than 0",
        }), 400

    try:
        heads, _allowance_total = _parse_ctc_allowances(data)
        include_pf, include_edli = _ctc_include_flags_from_data(data)
        include_bonus, include_lwf, bonus_pct, lwf_y = _ctc_bonus_lwf_from_data(data)
        vpf_m, include_nps, nps_pct, reimb_m = _ctc_advanced_from_data(data)
        is_metro = _resolve_metro_hra(admin_id, data=data)
        ptax_state = _resolve_ptax_state(admin_id, data=data)
        calculate = _automatic_ctc if data.get("automatic") is True else _ctc_reverse_from_annual
        result = calculate(
            annual_ctc=annual_ctc,
            dearness_allowance=_parse_amount(data.get("dearness_allowance")) or 0,
            other_allowance=_parse_amount(data.get("other_allowance")) or 0,
            special_allowance=heads["special_allowance"],
            conveyance_allowance=heads["conveyance_allowance"],
            medical_allowance=heads["medical_allowance"],
            lta_allowance=heads["lta_allowance"],
            hra_pct=data.get("hra_pct"),
            epf_mode=data.get("epf_mode"),
            epf_pct=data.get("epf_pct"),
            month=data.get("month"),
            gender=gender,
            mediclaim_yearly=_parse_amount(data.get("mediclaim_yearly")) or 0,
            variable_ctc_annual=_parse_amount(data.get("variable_ctc_annual")) or 0,
            include_pf_admin_in_ctc=include_pf,
            include_edli_in_ctc=include_edli,
            include_statutory_bonus_in_ctc=include_bonus,
            statutory_bonus_pct=bonus_pct,
            include_lwf_in_ctc=include_lwf,
            lwf_employer_yearly_amount=lwf_y,
            include_nps_in_ctc=include_nps,
            nps_employer_pct=nps_pct,
            vpf_monthly=vpf_m,
            reimbursement_monthly=reimb_m,
            is_metro_hra=is_metro,
            ptax_state=ptax_state,
            **_ctc_stat_kwargs(data),
        )
        return jsonify({"success": True, "data": result}), 200
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


_CTC_REVISION_FIELDS = tuple(
    column.key for column in CTCBreakup.__table__.columns
    if column.key not in {"id", "admin_id", "amount_blob", "created_at", "updated_at"}
)
_CTC_MONEY_FIELDS = tuple(
    column.key for column in CTCBreakup.__table__.columns if isinstance(column.type, Money)
)
_CTC_MONEY_LIMIT = 10 ** (MONEY_PRECISION - MONEY_SCALE)


def _validate_ctc_money_range(values):
    for field, value in values.items():
        amount = _parse_amount(value)
        if amount is not None and (not math.isfinite(amount) or abs(round(amount, 2)) >= _CTC_MONEY_LIMIT):
            raise ValueError(f"Amount is outside the supported range for {field.replace('_', ' ')}.")


def _prepare_ctc_revision(admin_id, data, live=None):
    """Calculate a candidate off-session so lookups cannot flush unfinished amounts."""
    if not isinstance(data, dict) or data.get("_sealed"):
        raise ValueError("CTC amounts are unavailable. Ask Accounts to resubmit the revision.")
    _validate_ctc_amounts(data)
    _validate_ctc_money_range({field: data[field] for field in _CTC_MONEY_FIELDS if field in data})
    if not any((_parse_amount(data.get(field)) or 0) > 0 for field in ("basic_salary", "dearness_allowance")):
        raise ValueError("Basic salary plus DA must be greater than zero. Complete the CTC calculation and resubmit.")
    previous = {field: getattr(live, field) for field in _CTC_REVISION_FIELDS} if live else {}
    row = CTCBreakup(admin_id=admin_id, **previous)
    amount_fields = (
        "basic_salary",
        "dearness_allowance",
        "hra_pct",
        "special_allowance",
        "conveyance_allowance",
        "medical_allowance",
        "lta_allowance",
        "other_allowance",
        "epf_pct",
        "annual_ctc",
        "variable_ctc_annual",
        "mediclaim_yearly",
        "vpf_monthly",
        "nps_employer_pct",
        "reimbursement_monthly",
    )
    for field in amount_fields:
        if field in data:
            setattr(row, field, _parse_amount(data[field]))
    if "other_allowance" not in data and any(
        field in data for field in ("special_allowance", "conveyance_allowance", "medical_allowance", "lta_allowance")
    ):
        row.other_allowance = row.allowance_heads_total()
    if "epf_mode" in data:
        row.epf_mode = (data.get("epf_mode") or "").strip() or None
    if "ptax_month" in data:
        row.ptax_month = (data.get("ptax_month") or "").strip() or None
    if "ptax_state" in data:
        row.ptax_state = str(data.get("ptax_state") or "").strip().upper()[:2] or None
    if "include_pf_admin_in_ctc" in data:
        row.include_pf_admin_in_ctc = _parse_ctc_bool(data.get("include_pf_admin_in_ctc"), True)
    if "include_edli_in_ctc" in data:
        row.include_edli_in_ctc = _parse_ctc_bool(data.get("include_edli_in_ctc"), True)
    if "include_statutory_bonus_in_ctc" in data:
        row.include_statutory_bonus_in_ctc = _parse_ctc_bool(
            data.get("include_statutory_bonus_in_ctc"), False
        )
    if "include_lwf_in_ctc" in data:
        row.include_lwf_in_ctc = _parse_ctc_bool(data.get("include_lwf_in_ctc"), False)
    if "include_nps_in_ctc" in data:
        row.include_nps_in_ctc = _parse_ctc_bool(data.get("include_nps_in_ctc"), False)
    if "is_metro_hra" in data:
        val = data.get("is_metro_hra")
        row.is_metro_hra = None if val is None or str(val).strip() == "" else _parse_ctc_bool(val, False)
    if "esic_covered" in data:
        row.esic_covered = _parse_ctc_bool(data.get("esic_covered"), False)
    row.effective_from = ctc_rev.parse_effective_from(data.get("effective_from"), strict=True)
    _recompute_saved_ctc_row(row, data)
    if data.get("automatic") is True and (
        not row.annual_ctc or abs(row.annual_ctc_computed - row.annual_ctc) > 1
    ):
        raise ValueError("Fixed CTC no longer matches the preview. Recalculate before submitting.")
    _validate_ctc_money_range({field: getattr(row, field) for field in _CTC_MONEY_FIELDS})
    for amount in (row.gross_salary, row.annual_ctc_computed, row.total_ctc_annual()):
        if not math.isfinite(amount or 0) or (amount or 0) <= 0:
            raise ValueError("Calculated gross salary and annual CTC must be greater than zero.")
    if not _is_unsigned_amount(row.net_salary):
        raise ValueError("Calculated deductions cannot exceed gross salary.")
    return row


def _refresh_ctc_drafts(admin_id, effective_from):
    """Reprice editable drafts while preserving deliberate Accounts overrides."""
    drafts = MonthlyPayroll.query.filter_by(admin_id=admin_id, status="draft").with_for_update().all()
    for draft in drafts:
        year, month = int(draft.year), int(draft.month_num)
        if date(year, month, calendar.monthrange(year, month)[1]) < effective_from:
            if payroll_tds.financial_year_for_calendar_month(year, month) != financial_year_for_date(effective_from):
                continue
            reprice = False
        else:
            reprice = True
        try:
            payroll_batch.assert_row_not_batch_frozen(draft)
        except ValueError:
            continue
        manual_tax = draft.tds_final is not None and draft.tds_final != draft.tds_computed
        tax_override = draft.tds_final
        if reprice:
            try:
                result = calculate_monthly_payroll_from_ctc_and_attendance(
                    admin_id=admin_id, year=year, month_num=month, payable_override=draft.actual_working_days)
            except ValueError as exc:
                from .commands.payroll_earnings import SplitPeriodError
                if not isinstance(exc, SplitPeriodError):
                    raise
                # Preserve the original aggregate. Regeneration must resolve the date allocation.
                draft.ctc_gross_salary = None
                continue
            overrides = {field: getattr(draft, field + "_final")
                         for field in ("epf", "esic", "ptax", "lwf", "loan_recovery", "reimbursement")
                         if getattr(draft, field + "_final") is not None and
                         getattr(draft, field + "_final") != getattr(draft, field + "_computed")}
            _apply_payroll_computed_result(draft, result)
            for field, value in overrides.items():
                setattr(draft, field + "_final", value)
        if manual_tax:
            draft.tds_final = tax_override
        payroll_tds.apply_tds_to_payroll_row(draft, overwrite_final=not manual_tax)


def _publish_ctc_revision(candidate, live, actor_id, note):
    """Write the validated amounts and their matching history snapshot together."""
    row = live if live is not None else candidate
    if live is not None:
        if (live.effective_from and live.effective_from < candidate.effective_from
                and not ctc_rev.CTCBreakupRevision.query.filter_by(
                    admin_id=live.admin_id, effective_from=live.effective_from).first()):
            ctc_rev.save_ctc_revision(admin_id=live.admin_id, effective_from=live.effective_from,
                                      snapshot=ctc_rev.snapshot_from_row(live),
                                      note="Prior salary before revision", created_by_admin_id=actor_id)
        for field in _CTC_REVISION_FIELDS:
            setattr(row, field, getattr(candidate, field))
    else:
        db.session.add(row)
    row.updated_at = utc_now()
    snapshot = ctc_rev.snapshot_from_row(row)
    ctc_rev.save_ctc_revision(
        admin_id=row.admin_id,
        effective_from=row.effective_from,
        snapshot=snapshot,
        note=note,
        created_by_admin_id=actor_id,
    )
    db.session.flush()
    _refresh_ctc_drafts(row.admin_id, row.effective_from)
    return row


def _apply_payload_to_ctc_row(admin_id, data, actor_id, note=None):
    with db.session.no_autoflush:
        live = CTCBreakup.query.filter_by(admin_id=admin_id).first()
        candidate = _prepare_ctc_revision(admin_id, data, live)
        return _publish_ctc_revision(candidate, live, actor_id, note)


def _apply_approved_change_request(req, actor_id):
    from .ctc_settings import save_ctc_settings

    if req.kind == "employee_ctc":
        if not req.admin_id:
            raise ValueError("The CTC revision is missing its employee.")
        payload = req.payload
        if isinstance(payload, dict) and req.effective_from:
            payload = {**payload, "effective_from": req.effective_from}
        return _apply_payload_to_ctc_row(req.admin_id, payload, actor_id, req.note)
    payload = req.payload if isinstance(req.payload, dict) else {}
    if req.kind == "statutory_adopt":
        pack_id = payload.get("pack_id")
        save_ctc_settings({"active_statutory_pack_id": pack_id}, admin_id=actor_id)
        if payload.get("include_recalc"):
            for emp_id in payload.get("recalc_admin_ids") or []:
                live = CTCBreakup.query.filter_by(admin_id=int(emp_id)).first()
                if not live:
                    continue
                recalc = live.to_dict()
                recalc["revision_note"] = f"Statutory pack {pack_id} recalc"
                recalc["effective_from"] = date.today().isoformat()
                _apply_payload_to_ctc_row(int(emp_id), recalc, actor_id, recalc["revision_note"])
        return None
    return None


@Accounts.route("/ctc-breakup", methods=["PUT"])
@jwt_required()
def upsert_ctc_breakup():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, message="Provide a CTC revision as a JSON object."), 400
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({
            "success": False,
            "message": "admin_id is required"
        }), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({
            "success": False,
            "message": "Invalid admin_id"
        }), 400

    if not _can_edit_employee_ctc(admin):
        return jsonify({
            "success": False,
            "message": "Only Accounts, HR, or Admin can save CTC breakup",
        }), 403

    target_admin = tenant_admin_query().filter(Admin.id == admin_id).with_for_update().first()
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    from . import ctc_approval_service as ctc_appr

    try:
        live = CTCBreakup.query.filter_by(admin_id=admin_id).first()
        candidate = _prepare_ctc_revision(admin_id, data, live)
        effective_from = candidate.effective_from
        data["effective_from"] = effective_from.isoformat()
        revision_note = data.get("revision_note")
        if revision_note is not None and not isinstance(revision_note, str):
            raise ValueError("Enter the CTC revision note as text.")
        data["revision_note"] = (revision_note or "").strip() or None
        if len(data["revision_note"] or "") > 255:
            raise ValueError("The CTC revision note must be 255 characters or fewer.")
        for field in ("hra", "gross_salary", "net_salary", "annual_ctc_computed"):
            data[field] = getattr(candidate, field)
        req, applied = ctc_appr.submit_employee_ctc(
            actor=admin,
            admin_id=admin_id,
            payload=data,
            note=data.get("revision_note"),
            effective_from=effective_from,
        )
        if applied:
            live = _publish_ctc_revision(candidate, live, admin.id, data["revision_note"])
        db.session.commit()
        arrears_preview = None
        if applied and data.get("include_arrears_preview") and live:
            today = date.today()
            arrears_preview = _ctc_arrears_preview(
                admin_id, effective_from, today.year, today.month
            )
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": str(e)
        }), 500

    live = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    payload = {
        "success": True,
        "message": (
            "CTC breakup approved and published"
            if applied
            else f"CTC submitted — {req.status.replace('_', ' ')}"
        ),
        "applied": applied,
        "pending_request": req.to_dict(),
        "ctc_breakup": live.to_dict() if live else None,
    }
    if arrears_preview is not None:
        payload["arrears_preview"] = arrears_preview
    return jsonify(payload), 200


@Accounts.route("/ctc-breakup/revisions/<int:admin_id>", methods=["GET"])
@jwt_required()
def ctc_breakup_revisions(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    if not get_admin_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    err, decision = _compensation_read_decision(admin, admin_id)
    if err:
        return err
    from .compensation_visibility import apply_visibility, log_compensation_view

    log_compensation_view(admin, admin_id, "ctc_revisions", decision.status)
    return jsonify(apply_visibility({
        "success": True,
        "revisions": ctc_rev.list_ctc_revisions(admin_id),
    }, decision)), 200


@Accounts.route("/ctc-breakup/arrears-preview", methods=["POST"])
@jwt_required()
def ctc_arrears_preview():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
        through_year = int(data.get("through_year") or date.today().year)
        through_month = int(data.get("through_month") or date.today().month)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid parameters"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    effective_from = ctc_rev.parse_effective_from(data.get("effective_from"))
    new_gross = _parse_amount(data.get("new_gross_monthly"))

    preview = _ctc_arrears_preview(
        admin_id, effective_from, through_year, through_month, new_gross=new_gross
    )
    return jsonify({"success": True, "preview": preview}), 200


@Accounts.route("/payroll/apply-arrears", methods=["POST"])
@jwt_required()
def payroll_apply_arrears():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    try:
        admin_id = int(data.get("admin_id"))
        applications = data.get("applications") or []
        if not isinstance(applications, list) or any(
            not isinstance(a, dict) or not 1 <= int(a.get("month_num")) <= 12
            or not 1 <= int(a.get("year")) <= 9999
            or not _is_unsigned_amount(a.get("arrears_gross")) for a in applications
        ):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return jsonify(success=False, message="Invalid employee, period or arrears amount."), 400
    if not applications:
        return jsonify({"success": False, "message": "applications list is required"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    updated = []
    for item in applications:
        y = int(item.get("year"))
        m = int(item.get("month_num"))
        amt = float(item.get("arrears_gross") or 0)
        row = MonthlyPayroll.query.filter_by(
            admin_id=admin_id, year=str(y), month_num=m
        ).first()
        if not row:
            continue
        try:
            payroll_gov.assert_payroll_editable(row)
            payroll_batch.assert_row_not_batch_frozen(row)
        except ValueError:
            continue
        row.arrears_gross_computed = amt
        row.arrears_gross_final = amt
        payroll_tds.apply_tds_to_payroll_row(row)
        updated.append(row.to_dict())

    db.session.commit()
    return jsonify({"success": True, "updated": updated}), 200


@Accounts.route("/ctc-breakup/history/<int:admin_id>", methods=["GET"])
@jwt_required()
def ctc_breakup_history(admin_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({
            "success": False,
            "message": "Employee not found"
        }), 404

    err, decision = _compensation_read_decision(admin, admin_id)
    if err:
        return err
    from .compensation_visibility import apply_visibility, log_compensation_view

    rows = ctc_rev.list_ctc_revisions(admin_id)
    if rows:
        latest_id = max(item["id"] for item in rows)
        for item in rows:
            item["is_latest_published"] = item["id"] == latest_id
    else:
        row = CTCBreakup.query.filter_by(admin_id=admin_id).first()
        rows = [{**row.to_dict(), "is_latest_published": True}] if row else []
    log_compensation_view(admin, admin_id, "ctc_history", decision.status)
    return jsonify(apply_visibility({
        "success": True,
        "history": rows
    }, decision)), 200


def _parse_iso_date(val):
    if not val:
        return None
    if hasattr(val, "isoformat"):
        return val
    s = str(val).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def _tds_ytd_gross_and_tds(admin_id, financial_year):
    """Sum gross and TDS from monthly payroll rows in the financial year."""
    return payroll_tds.payroll_ytd_in_financial_year(admin_id, financial_year)


def _savings_declaration_inputs(admin_id, financial_year, profile, tds_inputs):
    """Inputs for tax-savings comparison — always from saved declaration when present."""
    if tds_inputs.get("declaration_source", {}).get("found"):
        return tds_inputs
    alt = tax_decl.resolved_tds_inputs_for_projection(
        admin_id, financial_year, profile, {}, use_declaration=True
    )
    return alt if alt.get("declaration_source", {}).get("found") else {}


@Accounts.route("/tax-rules", methods=["GET"])
@jwt_required()
def get_tax_rules():
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    fy = (request.args.get("financial_year") or "").strip()
    regime = (request.args.get("regime") or "new").strip()

    if fy:
        try:
            rules = load_tax_rules(fy, regime)
            return jsonify({"success": True, "rules": rules}), 200
        except ValueError as e:
            return jsonify({"success": False, "message": str(e)}), 404

    return jsonify({
        "success": True,
        "available": list_available_tax_rules(),
    }), 200


@Accounts.route("/tds/projection", methods=["POST"])
@jwt_required()
def tds_projection():
    """
    Project annual tax and monthly TDS for an employee using CTC breakup
    and Employee Accounts profile (tax regime, PAN, DOJ).
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid admin_id"}), 400

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    blocked = require_sensitive_for_employee(viewer, admin_id)
    if blocked:
        return blocked

    target_admin = get_admin_in_tenant(admin_id)
    if not target_admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    from . import ctc_approval_service as ctc_appr

    projection_mode = payroll_tds.normalize_projection_mode(
        data.get("projection_mode"),
        allow_what_if=can_view_any,
    )
    pending = ctc_appr.pending_for_employee(admin_id)
    ctc = CTCBreakup.query.filter_by(admin_id=admin_id).first()
    amounts = payroll_tds.ctc_amounts_for_projection(ctc, pending, projection_mode)
    if amounts["monthly_gross"] <= 0:
        return jsonify({
            "success": False,
            "message": "CTC breakup not found or gross salary is zero. Save CTC first.",
        }), 400

    profile_row = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    profile = profile_row.to_dict() if profile_row else {}

    financial_year = tax_decl.normalize_financial_year(data.get("financial_year"))
    as_of_str = (data.get("as_of") or "").strip()
    as_of = _parse_iso_date(as_of_str) if as_of_str else date.today()

    doj = _parse_iso_date(profile.get("date_of_joining")) or _parse_iso_date(
        getattr(target_admin, "doj", None)
    )

    scenario = None
    if amounts["ctc_basis"] == "pending_what_if":
        scenario = dict(gross_salary=amounts["monthly_gross"], basic_salary=amounts["monthly_basic"],
                        dearness_allowance=amounts["monthly_da"], hra=amounts["monthly_hra"],
                        epf=amounts["monthly_epf"], ptax=amounts["monthly_ptax"],
                        employer_nps_monthly=amounts.get("employer_nps_annual", 0) / 12)
    try:
        annual = payroll_tds.annual_basis(admin_id, financial_year, as_of, joining=doj, scenario=scenario)
    except ValueError as e:
        return jsonify(success=False, message=str(e)), 400
    ytd_gross, ytd_tds = annual["ytd"], annual["deducted"]

    ptax_annual = annual["pt"]

    use_declaration = data.get("use_declaration", True)
    if isinstance(use_declaration, str):
        use_declaration = use_declaration.strip().lower() not in ("0", "false", "no")

    if projection_mode == "payroll_ready":
        tds_inputs = payroll_tds.resolved_tds_inputs_for_payroll(admin_id, financial_year, profile)
        use_declaration = True
    else:
        request_data = dict(data)
        override_keys = (
            "rent_paid_annual",
            "section_80c_extra",
            "section_80d",
            "is_metro",
            "previous_employer_tds",
            "tax_regime",
        )
        if any(request_data.get(k) not in (None, "") for k in override_keys if k in request_data):
            request_data["override_declaration"] = True
        tds_inputs = tax_decl.resolved_tds_inputs_for_projection(
            admin_id,
            financial_year,
            profile,
            request_data,
            use_declaration=bool(use_declaration),
        )

    try:
        projection = run_tds_projection(
            payroll_basis=annual,
            monthly_gross=amounts["monthly_gross"],
            monthly_basic=amounts["monthly_basic"],
            monthly_hra=amounts["monthly_hra"],
            monthly_epf=amounts["monthly_epf"],
            tax_regime=tds_inputs.get("tax_regime"),
            financial_year=financial_year,
            pan=profile.get("pan"),
            date_of_joining=doj,
            ytd_gross=ytd_gross if data.get("use_ytd_gross", True) else 0,
            ytd_tds=_parse_amount(data.get("ytd_tds")) or ytd_tds,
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
            **payroll_tds.statutory_projection_extras(tds_inputs, amounts, admin_id=admin_id),
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    projection["next_salary_month"] = annual["remaining"][0] if annual["remaining"] else None
    projection["missing_salary_months"] = annual["missing"]
    projection["approved_salary"] = {
        "gross": amounts["monthly_gross"], "basic": amounts["monthly_basic"],
        "epf": amounts["monthly_epf"], "hra": amounts["monthly_hra"],
    }
    projection["employee"] = {
        "admin_id": admin_id,
        "name": (target_admin.first_name or "").strip() or target_admin.email,
        "tax_regime": tds_inputs.get("tax_regime") or profile.get("tax_regime"),
        "pan": profile.get("pan"),
        "date_of_joining": doj.isoformat() if doj else None,
    }
    projection["declaration_source"] = tds_inputs.get("declaration_source")
    projection["inputs_used"] = {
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
        "from_declaration": bool(use_declaration and tds_inputs.get("declaration_source", {}).get("found")),
        "tds_basis": tds_inputs.get("declaration_source", {}).get("tds_basis"),
    }

    projection["tds"]["schedule"] = payroll_tds.merge_schedule_with_payroll_actuals(
        admin_id,
        financial_year,
        projection.get("tds", {}).get("schedule") or [],
    )
    projection["variance"] = payroll_tds.build_tds_variance_report(
        admin_id, financial_year, projection
    )
    projection["tax_savings"] = tax_savings.build_tax_savings_comparison(
        payroll_basis=annual,
        monthly_gross=amounts["monthly_gross"],
        monthly_basic=amounts["monthly_basic"],
        monthly_hra=amounts["monthly_hra"],
        monthly_epf=amounts["monthly_epf"],
        tax_regime=tds_inputs.get("tax_regime"),
        financial_year=financial_year,
        pan=profile.get("pan"),
        date_of_joining=doj,
        ytd_gross=ytd_gross if data.get("use_ytd_gross", True) else 0,
        ytd_tds=_parse_amount(data.get("ytd_tds")) or ytd_tds,
        ptax_annual=ptax_annual,
        as_of=as_of,
        declaration_inputs=_savings_declaration_inputs(
            admin_id, financial_year, profile, tds_inputs
        ),
        employer_nps_annual=amounts.get("employer_nps_annual") or 0,
        monthly_da=amounts.get("monthly_da") or 0,
        date_of_birth=payroll_tds.employee_dob(admin_id),
    )

    basis = payroll_tds.build_tds_basis(
        projection_mode=projection_mode,
        ctc_basis=amounts["ctc_basis"],
        declaration_source=tds_inputs.get("declaration_source"),
        rules_version=projection.get("rules_version"),
        pending=pending,
    )
    projection["tds_basis"] = basis

    if pending and amounts["ctc_basis"] == "approved":
        projection.setdefault("warnings", []).append(
            "A CTC draft is waiting on Finance. This number uses the last approved CTC — same as payroll."
        )
    if amounts["ctc_basis"] == "pending_what_if":
        projection.setdefault("warnings", []).append(
            "What-if uses the pending CTC draft. Payroll will not change until Finance publishes it."
        )
    if projection_mode == "what_if" and not basis["payroll_would_use"]["uses_this_declaration"]:
        projection.setdefault("warnings", []).append(
            "What-if declaration is not payroll-ready. Payroll uses approved declarations only."
        )
    if use_declaration and not tds_inputs.get("declaration_source", {}).get("found"):
        projection.setdefault("warnings", []).append(
            "No tax declaration found for this FY — projection uses CTC and profile only. "
            "Submit a tax declaration for accurate TDS estimates."
        )
    elif tds_inputs.get("declaration_source", {}).get("status") == "draft":
        projection.setdefault("warnings", []).append(
            "Using draft declaration — submit and get approval for payroll-ready TDS."
        )
    elif tds_inputs.get("declaration_source", {}).get("status") == "submitted":
        projection.setdefault("warnings", []).append(
            "Submitted declarations are excluded until Accounts approves them."
        )
    elif tds_inputs.get("declaration_source", {}).get("status") == "approved":
        projection.setdefault("warnings", []).append(
            "Final declaration approved — payroll TDS uses verified declaration values."
        )
    elif tds_inputs.get("regime_norm") == "new":
        projection.setdefault("warnings", []).append(
            "New Tax Regime selected — Chapter VI-A deductions (80C, 80D, HRA) do not reduce taxable income."
        )

    return jsonify({"success": True, "projection": projection}), 200


@Accounts.route("/tds/recalculate", methods=["POST"])
@jwt_required()
def tds_recalculate():
    """
    Recalculate payroll TDS for one employee or the whole company (Phase 6).

    Body: { financial_year, admin_id? , async? }
    Default is synchronous. With BACKGROUND_JOBS=1 and async=true, returns a job ID.
    """
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    from .tax_declaration_service import normalize_financial_year

    financial_year = normalize_financial_year(data.get("financial_year"))
    if not financial_year:
        return jsonify({"success": False, "message": "financial_year is required"}), 400

    admin_id = data.get("admin_id")
    if admin_id not in (None, ""):
        try:
            admin_id = int(admin_id)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "Invalid admin_id"}), 400
        if not admin_id_in_tenant(admin_id):
            return jsonify({"success": False, "message": "Employee not found"}), 404
    else:
        admin_id = None

    from .jobs import KIND_PAYROLL_TDS_RECALC, enqueue, want_async

    payload = {"financial_year": financial_year, "admin_id": admin_id}
    if want_async():
        job = enqueue(
            KIND_PAYROLL_TDS_RECALC,
            payload,
            tenant_id=get_current_tenant_id(),
            requested_by_admin_id=viewer.id,
        )
        return jsonify({
            "success": True,
            "async": True,
            "job_id": job.id,
            "job": {"id": job.id, "status": job.status, "kind": job.kind},
            "message": "TDS recalculation queued. Poll /api/jobs/<id> for status.",
        }), 202

    from .jobs import process_job

    # Run through the same handler path so sync and async share one implementation.
    job = enqueue(
        KIND_PAYROLL_TDS_RECALC,
        payload,
        tenant_id=get_current_tenant_id(),
        requested_by_admin_id=viewer.id,
        kick=False,
    )
    process_job(job.id)
    db.session.refresh(job)
    from .jobs import job_to_dict

    body = {"success": job.status == "succeeded", "job": job_to_dict(job)}
    if job.status != "succeeded":
        body["message"] = job.error_message or "TDS recalculation failed"
        return jsonify(body), 500
    body["result"] = body["job"].get("result")
    return jsonify(body), 200


@Accounts.route("/tds/variance", methods=["POST"])
@jwt_required()
def tds_variance():
    """TDS reconciliation: declared/projected tax vs payroll deductions YTD."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    if not admin_id:
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    try:
        admin_id = int(admin_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid admin_id"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    blocked = require_sensitive_for_employee(viewer, admin_id)
    if blocked:
        return blocked

    proj_resp = tds_projection()
    if isinstance(proj_resp, tuple):
        body, status = proj_resp
        if status != 200:
            return proj_resp
        payload = body.get_json()
    else:
        payload = proj_resp.get_json()

    if not payload.get("success"):
        return jsonify(payload), 400

    return jsonify({
        "success": True,
        "variance": payload.get("projection", {}).get("variance"),
        "projection": payload.get("projection"),
    }), 200


@Accounts.route("/form16/summary/<int:admin_id>", methods=["GET"])
@jwt_required()
def form16_summary(admin_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    blocked = require_sensitive_for_employee(viewer, admin_id)
    if blocked:
        return blocked

    financial_year = (request.args.get("financial_year") or "").strip() or financial_year_for_date()
    try:
        summary = form16_svc.build_form16_summary(admin_id, financial_year)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    return jsonify({"success": True, "summary": summary}), 200


@Accounts.route("/form16/summary/<int:admin_id>/download", methods=["GET"])
@jwt_required()
def form16_summary_download(admin_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    blocked = require_sensitive_for_employee(viewer, admin_id)
    if blocked:
        return blocked

    financial_year = (request.args.get("financial_year") or "").strip() or financial_year_for_date()
    try:
        pdf_buffer = form16_svc.generate_form16_summary_pdf(admin_id, financial_year)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    filename = f"form16-summary-{admin_id}-{financial_year.replace('/', '-')}.pdf"
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


@Accounts.route("/form16/reconciliation/<int:admin_id>", methods=["GET"])
@jwt_required()
def form16_reconciliation(admin_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    can_view_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")
    if not can_view_any and admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    financial_year = (request.args.get("financial_year") or "").strip() or financial_year_for_date()
    try:
        summary = form16_svc.build_form16_summary(admin_id, financial_year)
        reconciliation = summary.get("reconciliation") or form16_svc.build_form16_reconciliation(
            admin_id, summary["financial_year"], summary
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    return jsonify({"success": True, "reconciliation": reconciliation, "summary": summary}), 200


@Accounts.route("/form16/traces-import", methods=["POST"])
@jwt_required()
def form16_traces_import():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    emp_type_lower = (getattr(viewer, "emp_type", None) or "").strip().lower()
    if emp_type_lower not in ("account", "accounts", "accountant", "hr", "human resource", "admin"):
        return jsonify({"success": False, "message": "Access denied"}), 403

    financial_year = (request.form.get("financial_year") or "").strip() or financial_year_for_date()
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return jsonify({"success": False, "message": "CSV file is required"}), 400

    try:
        content = upload.read()
        rows = traces_svc.parse_traces_csv(content)
        result = traces_svc.import_traces_rows(
            rows,
            financial_year=financial_year,
            tenant_id=get_current_tenant_id(),
            data_source="traces",
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    return jsonify({
        "success": True,
        "message": f"Imported {result['imported']} row(s).",
        **result,
    }), 200


@Accounts.route("/tax-declaration/self", methods=["GET"])
def get_tax_declaration_self_accounts():
    return tax_decl.get_tax_declaration_self()


@Accounts.route("/tax-declaration/self", methods=["POST"])
def save_tax_declaration_self_accounts():
    return tax_decl.save_tax_declaration_self()


@Accounts.route("/tax-declarations", methods=["GET"])
def list_tax_declarations_review_accounts():
    return tax_decl.list_tax_declarations_review()


@Accounts.route("/tax-declarations/<int:decl_id>/review", methods=["POST"])
def review_tax_declaration_accounts(decl_id):
    return tax_decl.review_tax_declaration(decl_id)


@Accounts.route("/tax-declarations/<int:decl_id>", methods=["GET"])
def get_tax_declaration_detail_accounts(decl_id):
    return tax_decl.get_tax_declaration_detail(decl_id)


@Accounts.route("/tax-declaration/financial-years", methods=["GET"])
def list_tax_declaration_financial_years_accounts():
    return tax_decl.list_tax_declaration_financial_years()


@Accounts.route("/tax-declaration/backfill-regime", methods=["POST"])
@jwt_required()
def backfill_tax_regime_accounts():
    return tax_decl.backfill_tax_regime_route()


@Accounts.route("/tax-declaration/self/final-proof", methods=["GET"])
def get_final_proof_self_accounts():
    return tax_decl.get_final_proof_self()


@Accounts.route("/tax-declaration/self/final-proof", methods=["POST"])
def save_final_proof_self_accounts():
    return tax_decl.save_final_proof_self()


@Accounts.route("/tax-declarations/<int:decl_id>/final-proof-review", methods=["POST"])
@jwt_required()
def review_final_proof_accounts(decl_id):
    return tax_decl.review_final_proof(decl_id)


@Accounts.route("/tax-declarations/<int:decl_id>/amend", methods=["POST"])
@jwt_required()
def amend_tax_declaration_accounts(decl_id):
    return tax_decl.amend_tax_declaration(decl_id)


@Accounts.route("/tax-declaration/deadline", methods=["GET"])
@jwt_required()
def get_declaration_deadline_accounts():
    return tax_decl.get_declaration_deadline_route()


@Accounts.route("/tax-declaration/deadline", methods=["PUT"])
@jwt_required()
def update_declaration_deadline_accounts():
    return tax_decl.update_declaration_deadline_route()


@Accounts.route("/employees/<int:admin_id>/tax-regime-override", methods=["PUT"])
@jwt_required()
def set_tax_regime_override_accounts(admin_id):
    return tax_decl.set_tax_regime_override_route(admin_id)


@Accounts.route("/employees/<int:admin_id>/tax-regime-override", methods=["DELETE"])
@jwt_required()
def clear_tax_regime_override_accounts(admin_id):
    return tax_decl.clear_tax_regime_override_route(admin_id)


@Accounts.route("/payslip/<int:payslip_id>", methods=["DELETE"])
@jwt_required()
def delete_payslip(payslip_id):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
    can_delete_any = emp_type_lower in ("account", "accounts", "accountant", "hr", "human resource", "admin")

    payslip = db.session.get(PaySlip, payslip_id)
    if not payslip or not admin_id_in_tenant(payslip.admin_id):
        return jsonify({
            "success": False,
            "message": "Payslip not found"
        }), 404

    if not can_delete_any and payslip.admin_id != admin.id:
        return jsonify({
            "success": False,
            "message": "You are not allowed to delete this payslip"
        }), 403

    # Best-effort delete of underlying file
    try:
        uploads_root = _get_uploads_root()
        abs_path = os.path.join(uploads_root, payslip.file_path)
        if os.path.isfile(abs_path):
            os.remove(abs_path)
    except Exception:
        current_app.logger.warning("Error deleting payslip file for id=%s", payslip_id)

    db.session.delete(payslip)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Payslip deleted successfully"
    }), 200


@Accounts.route("/file/<path:relative_path>", methods=["GET"])
@jwt_required()
def serve_uploaded_file(relative_path):
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    normalized = "/".join(part for part in (relative_path or "").replace("\\", "/").split("/") if part and part != ".")
    if not normalized or ".." in normalized.split("/"):
        return jsonify({
            "success": False,
            "message": "Invalid file path"
        }), 400
    from .upload_tenancy import split_tenant_rel, upload_in_admin_tenant

    if not upload_in_admin_tenant(admin, normalized):
        return jsonify({"success": False, "message": "File not found"}), 404
    # Folder checks use the path inside tenants/{id}/; row lookups use the stored (full) path.
    _, inner = split_tenant_rel(normalized)
    from .module_access import operation_allowed

    if inner.lower().startswith(("queries/", "expenses/")):
        from .secure_file_service import authorize_upload_access

        allowed, reason = authorize_upload_access(admin, normalized, get_jwt())
        if not allowed:
            return jsonify(success=False, message=reason), 403
        if inner.startswith("expenses/"):
            from .secure_file_service import send_resolved_upload

            return send_resolved_upload(normalized)

    can_view_staff_files = _accounts_can_access_any_profile(admin) and operation_allowed("account", protected=True)

    # Restrict payslip files: allow if payslip belongs to current user, or user is Accounts/HR/Admin
    if inner.startswith("payslips/"):
        payslip = PaySlip.query.filter_by(file_path=normalized).first()
        if not payslip or not admin_id_in_tenant(payslip.admin_id):
            return jsonify({
                "success": False,
                "message": "Payslip not found"
            }), 404
        can_view_any = can_view_staff_files
        if not can_view_any and payslip.admin_id != admin.id:
            return jsonify({
                "success": False,
                "message": "Access denied"
            }), 403
        blocked = require_sensitive_for_employee(admin, payslip.admin_id)
        if blocked:
            return blocked

    if inner.startswith("form16/"):
        form16_row = Form16.query.filter_by(file_path=normalized).first()
        if form16_row and not admin_id_in_tenant(form16_row.admin_id):
            return jsonify({"success": False, "message": "File not found"}), 404
        if form16_row:
            can_view_any = can_view_staff_files
            if not can_view_any and form16_row.admin_id != admin.id:
                return jsonify({
                    "success": False,
                    "message": "Access denied"
                }), 403
            blocked = require_sensitive_for_employee(admin, form16_row.admin_id)
            if blocked:
                return blocked

    if inner.startswith("tax_declarations/"):
        from .models.employee_tax_declaration import TaxDeclarationDocument
        doc = TaxDeclarationDocument.query.filter_by(file_path=normalized).first()
        decl = doc.declaration if doc else None
        if not decl or not admin_id_in_tenant(decl.admin_id):
            return jsonify(success=False, message="File not found"), 404
        if decl.admin_id != admin.id:
            if not tax_decl._accounts_reviewer(admin):
                return jsonify(success=False, message="Access denied"), 403
        else:
            blocked = require_sensitive_for_employee(admin, decl.admin_id)
            if blocked:
                return blocked
    elif not inner.startswith(("payslips/", "form16/", "tax_declarations/")) and not inner.lower().startswith(("queries/", "expenses/")):
        # Unknown upload prefixes: Accounts panel (or org admin) only — no open JWT file browse.
        from .plan_features import can_access_accounts_panel, is_org_admin

        claims = get_jwt() or {}
        emp_type_lower = (getattr(admin, "emp_type", None) or "").strip().lower()
        privileged = emp_type_lower in (
            "account", "accounts", "accountant", "hr", "human resource", "admin"
        ) or is_org_admin(claims) or can_access_accounts_panel(claims)
        if not privileged or not operation_allowed("account", protected=True):
            return jsonify({"success": False, "message": "Access denied"}), 403

    uploads_root = _get_uploads_root()

    def _serve_raw_file(abs_path: str, download_name: str):
        """Serve the stored file when the normal directory lookup fails."""
        mime = "application/pdf" if (download_name or "").lower().endswith(".pdf") else None
        return send_file(
            abs_path,
            mimetype=mime,
            as_attachment=False,
            download_name=download_name,
        )

    def _try_serve(directory: str, relative_name: str):
        abs_path = os.path.join(directory, relative_name)
        if not os.path.isfile(abs_path):
            return None
        try:
            return send_from_directory(directory, relative_name, as_attachment=False)
        except Exception:
            current_app.logger.exception(
                "Failed to serve uploaded file %s; attempting raw send",
                abs_path,
            )
            try:
                return _serve_raw_file(abs_path, os.path.basename(relative_name))
            except Exception:
                current_app.logger.exception("Raw serve also failed for %s", abs_path)
                return None

    # Try primary path first (e.g. payslips/foo.pdf or flat foo.pdf).
    served = _try_serve(uploads_root, normalized)
    if served is not None:
        return served

    # Fallback for legacy DB: flat filename (no folder) stored in payslips/form16 subfolders.
    if "/" not in normalized:
        for subdir in ("payslips", "form16"):
            candidate_dir = os.path.join(uploads_root, subdir)
            served = _try_serve(candidate_dir, normalized)
            if served is not None:
                return served

    # Profile docs and other static uploads live under Flask static/uploads/
    # Example: upload_profile_file stores "profile/<filename>" under static/uploads/profile/.
    static_uploads_root = os.path.join(current_app.static_folder, "uploads")
    served = _try_serve(static_uploads_root, normalized)
    if served is not None:
        return served

    # Claim receipts: stored under uploads/expenses/; DB may hold basename or expenses/name
    if "/" not in normalized:
        expense_rel = os.path.join("expenses", normalized).replace("\\", "/")
        served = _try_serve(static_uploads_root, expense_rel)
        if served is not None:
            return served

    # Case-insensitive basename match under payslips/ (legacy / mistyped DB paths).
    if normalized.startswith("payslips/"):
        payslips_dir = os.path.join(uploads_root, "payslips")
        want = os.path.basename(normalized).lower()
        if os.path.isdir(payslips_dir) and want:
            try:
                for name in os.listdir(payslips_dir):
                    if name.lower() == want:
                        served = _try_serve(payslips_dir, name)
                        if served is not None:
                            return served
                        break
            except OSError:
                current_app.logger.exception("Unable to list payslips dir %s", payslips_dir)

    return jsonify({
        "success": False,
        "message": "File not found on server."
    }), 404




@Accounts.route("/employee-type-circle-summary", methods=["GET"])
@jwt_required()
def employee_type_circle_summary():
    email = get_jwt().get("email")
    admin = current_admin()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    try:
        results = db.session.query(
            Admin.emp_type,
            Admin.circle,
            func.count(Admin.id)
        ).filter(
            admin_tenant_clause(),
            Admin.is_active == True,
            or_(Admin.is_exited == False, Admin.is_exited.is_(None))
        ).group_by(
            Admin.emp_type,
            Admin.circle
        ).all()
    except Exception:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": "Unable to load payroll by department. Please try again."
        }), 500

    summary_map = {}
    for emp_type, circle, count in results:
        dept_key = emp_type if emp_type else "Not Assigned"
        if dept_key not in summary_map:
            summary_map[dept_key] = {
                "department": dept_key,
                "employees": 0,
                "circles": set()
            }
        summary_map[dept_key]["employees"] += count
        if circle:
            summary_map[dept_key]["circles"].add(circle)

    data = []
    for item in summary_map.values():
        data.append({
            "department": item["department"],
            "employees": item["employees"],
            "circles": sorted(item["circles"])
        })

    data.sort(key=lambda x: x["department"])

    return jsonify({
        "success": True,
        "data": data
    }), 200


@Accounts.route("/download-excel", methods=["GET"])
@jwt_required()
def download_excel_acc_api():
    circle = request.args.get("circle")
    emp_type = request.args.get("emp_type")
    month_str = request.args.get("month")

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle and emp_type are required"
        }), 400

    if month_str:
        try:
            year, month = map(int, month_str.split("-"))
            if not (1900 <= year <= 9998 and 1 <= month <= 12):
                raise ValueError
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid month format. Use YYYY-MM"
            }), 400
    else:
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        year, month = now.year, now.month

    admins = fetch_admins_for_attendance_export(circle, emp_type, year, month)

    if not admins:
        return jsonify({
            "success": False,
            "message": "No employees found"
        }), 404

    output = generate_attendance_excel_Accounts(
        admins=admins,
        emp_type=emp_type,
        circle=circle,
        year=year,
        month=month
    )

    filename = f"ACC_Attendance_{circle}_{emp_type}_{calendar.month_name[month]}_{year}.xlsx"
    return send_excel_file(
        output,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


@Accounts.route("/download-excel-client", methods=["GET"])
@jwt_required()
def download_excel_client_api():
    circle = request.args.get("circle")
    emp_type = request.args.get("emp_type")
    month_str = request.args.get("month")

    if not circle or not emp_type:
        return jsonify({
            "success": False,
            "message": "circle and emp_type are required"
        }), 400

    if month_str:
        try:
            year, month = map(int, month_str.split("-"))
            if not (1900 <= year <= 9998 and 1 <= month <= 12):
                raise ValueError
        except ValueError:
            return jsonify({
                "success": False,
                "message": "Invalid month format. Use YYYY-MM"
            }), 400
    else:
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        year, month = now.year, now.month

    admins = fetch_admins_for_attendance_export(circle, emp_type, year, month)

    if not admins:
        return jsonify({
            "success": False,
            "message": "No employees found"
        }), 404

    output = generate_client_attendance_excel(
        admins=admins,
        year=year,
        month=month,
        circle=circle,
        emp_type=emp_type,
    )

    filename = f"Client_Attendance_{circle}_{emp_type}_{calendar.month_name[month]}_{year}.xlsx"
    return send_excel_file(
        output,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


@Accounts.route("/payroll-summary", methods=["GET"])
@jwt_required()
def payroll_summary():
    email = get_jwt().get("email")
    admin = current_admin()

    if not admin:
        return jsonify({
            "success": False,
            "message": "Unauthorized user"
        }), 401

    now = datetime.now()
    current_month = now.strftime("%B")
    current_year = str(now.year)

    total_employees = 0
    payslips_generated = 0
    ytd_expenses = 0
    try:
        total_employees = tenant_admin_query().filter(
            db.func.coalesce(Admin.is_exited, False) == False,
            db.func.coalesce(Admin.is_active, True) == True,
        ).count()
    except Exception:
        db.session.rollback()

    try:
        payslips_generated = PaySlip.query.filter(
            PaySlip.month == current_month,
            PaySlip.year == current_year,
            PaySlip.admin_id.in_(tenant_admin_ids()),
        ).count()
    except Exception:
        db.session.rollback()

    try:
        ytd_expenses = db.session.query(
            func.coalesce(func.sum(ExpenseLineItem.amount), 0)
        ).join(
            ExpenseClaimHeader, ExpenseLineItem.claim_id == ExpenseClaimHeader.id
        ).filter(
            func.extract('year', ExpenseLineItem.date) == now.year,
            ExpenseClaimHeader.admin_id.in_(tenant_admin_ids()),
        ).scalar()
    except Exception:
        db.session.rollback()
        ytd_expenses = 0

    return jsonify({
        "success": True,
        "data": {
            "total_employees": total_employees,
            "employees_paid": payslips_generated,
            "payslips_generated": payslips_generated,
            "ytd_expenses": float(ytd_expenses or 0)
        }
    }), 200


def _claim_status_from_line_items(items):
    if not items:
        return "Pending"
    statuses = {str(i.status or "Pending") for i in items}
    if statuses == {"Approved"}:
        return "Approved"
    if statuses == {"Rejected"}:
        return "Rejected"
    if "Pending" in statuses:
        return "Pending"
    return "Partially Approved"


@Accounts.route("/expense-claims", methods=["GET"])
@jwt_required()
def list_expense_claims():
    """Accounts: list all expense claims with optional filters."""
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    status = (request.args.get("status") or "All").strip()
    circle = (request.args.get("circle") or "").strip()
    emp_type = (request.args.get("emp_type") or "").strip()
    q = (request.args.get("q") or "").strip()
    month_year_raw = (request.args.get("month_year") or "").strip()
    month_raw = (request.args.get("month") or "All").strip()
    year_raw = (request.args.get("year") or "All").strip()
    from_date_raw = (request.args.get("from_date") or "").strip()
    to_date_raw = (request.args.get("to_date") or "").strip()

    filter_month = None
    filter_year = None
    if month_year_raw:
        try:
            parts = month_year_raw.split("-")
            if len(parts) < 2:
                raise ValueError("month_year must be YYYY-MM")
            filter_year = int(parts[0])
            filter_month = int(parts[1])
            if filter_month < 1 or filter_month > 12:
                raise ValueError("invalid month")
        except ValueError:
            return jsonify({"success": False, "message": "Invalid month_year (YYYY-MM)"}), 400
    else:
        if month_raw.lower() != "all":
            try:
                filter_month = _parse_month_to_num(month_raw)
            except ValueError:
                return jsonify({"success": False, "message": "Invalid month"}), 400
        if year_raw.lower() != "all":
            try:
                filter_year = int(str(year_raw).strip())
            except ValueError:
                return jsonify({"success": False, "message": "Invalid year"}), 400

    from_date = None
    to_date = None
    try:
        if from_date_raw:
            from_date = datetime.fromisoformat(from_date_raw[:10]).date()
        if to_date_raw:
            to_date = datetime.fromisoformat(to_date_raw[:10]).date()
    except ValueError:
        return jsonify({"success": False, "message": "Invalid from_date or to_date (YYYY-MM-DD)"}), 400

    from sqlalchemy.orm import selectinload, joinedload
    from sqlalchemy import and_
    query = (ExpenseClaimHeader.query.options(selectinload(ExpenseClaimHeader.expenses), joinedload(ExpenseClaimHeader.admin))
             .join(Admin, ExpenseClaimHeader.admin_id == Admin.id)
             .filter(admin_tenant_clause()).order_by(ExpenseClaimHeader.id.desc()))
    if circle and circle.lower() != "all":
        query = query.filter(func.lower(func.trim(Admin.circle)) == circle.lower())
    if emp_type and emp_type.lower() != "all":
        query = query.filter(func.lower(func.trim(Admin.emp_type)) == emp_type.lower())
    if q:
        query = query.filter(or_(*(func.lower(field).contains(q.lower(), autoescape=True) for field in (
            ExpenseClaimHeader.employee_name, ExpenseClaimHeader.emp_id, ExpenseClaimHeader.email,
            ExpenseClaimHeader.project_name, Admin.first_name, Admin.email))))
    dates = []
    if from_date:
        dates.append(ExpenseLineItem.date >= from_date)
    if to_date:
        dates.append(ExpenseLineItem.date <= to_date)
    if filter_month:
        dates.append(func.extract("month", ExpenseLineItem.date) == filter_month)
    if filter_year:
        dates.append(func.extract("year", ExpenseLineItem.date) == filter_year)
    if dates:
        query = query.filter(ExpenseClaimHeader.expenses.any(and_(*dates)))
    page = request.args.get("page", type=int)
    if page is not None and status.lower() == "all":
        query = query.offset((max(1, page)-1)*25).limit(26)
    rows = query.all()
    has_more = page is not None and status.lower() == "all" and len(rows) > 25
    if has_more:
        rows = rows[:25]
    from .finance_controls import FinanceEvent
    verified = {x[0] for x in db.session.query(FinanceEvent.record_id).filter_by(
        tenant_id=get_current_tenant_id(), kind="claim", action="verified").filter(
            FinanceEvent.record_id.in_([r.id for r in rows]))}
    claims_out = []
    for row in rows:
        emp = row.admin
        line_items = sorted(row.expenses, key=lambda item: item.sr_no)
        derived_status = _claim_status_from_line_items(line_items)
        if status and status.lower() != "all" and derived_status.lower() != status.lower():
            continue

        items_out = []
        for li in line_items:
            if from_date and li.date and li.date < from_date:
                continue
            if to_date and li.date and li.date > to_date:
                continue
            if filter_month and (not li.date or li.date.month != filter_month):
                continue
            if filter_year and (not li.date or li.date.year != filter_year):
                continue
            file_path = claim_attach_storage_name(li.Attach_file) if li.Attach_file else None
            items_out.append(
                {
                    "id": li.id,
                    "sr_no": li.sr_no,
                    "date": li.date.isoformat() if li.date else None,
                    "purpose": li.purpose,
                    "amount": float(li.amount or 0),
                    "currency": li.currency,
                    "status": li.status,
                    "attach_file": li.Attach_file,
                    "file_path": file_path,
                    "rejection_reason": getattr(li, "rejection_reason", None),
                }
            )

        if (from_date or to_date or filter_month or filter_year) and not items_out:
            continue

        claims_out.append(
            {
                "id": row.id,
                "employee_name": row.employee_name or (emp.first_name if emp else ""),
                "employee_email": row.email or (emp.email if emp else ""),
                "emp_id": row.emp_id or (emp.emp_id if emp else ""),
                "circle": emp.circle if emp else None,
                "emp_type": emp.emp_type if emp else None,
                "designation": row.designation,
                "project_name": row.project_name,
                "country_state": row.country_state,
                "travel_from_date": row.travel_from_date.isoformat() if row.travel_from_date else None,
                "travel_to_date": row.travel_to_date.isoformat() if row.travel_to_date else None,
                "status": derived_status,
                "accounts_verified": row.id in verified,
                "all_lines_visible": len(items_out) == len(line_items),
                "own_claim": row.admin_id == admin.id,
                "payout_status": (getattr(row, "payout_status", None) or "to_pay"),
                "line_items": items_out,
                "total_amount": sum(i["amount"] for i in items_out),
            }
        )

    filter_options = {
        "circles": sorted(
            {
                (a.circle or "").strip()
                for a in tenant_admin_query().filter(
                    db.func.coalesce(Admin.is_exited, False) == False,
                    db.func.coalesce(Admin.is_active, True) == True,
                ).all()
                if (a.circle or "").strip()
            }
        ),
        "emp_types": sorted(
            {
                (a.emp_type or "").strip()
                for a in tenant_admin_query().filter(
                    db.func.coalesce(Admin.is_exited, False) == False,
                    db.func.coalesce(Admin.is_active, True) == True,
                ).all()
                if (a.emp_type or "").strip()
            }
        ),
    }

    return jsonify(
        {
            "success": True,
            "count": len(claims_out),
            "has_more": has_more,
            "filter_options": filter_options,
            "claims": claims_out,
        }
    ), 200


@Accounts.route("/expense-claims/<int:claim_id>/excel", methods=["GET"])
@jwt_required()
def download_expense_claim_excel(claim_id):
    """Accounts: download one expense claim as Excel."""
    email = get_jwt().get("email")
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    row = db.session.get(ExpenseClaimHeader, claim_id)
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Claim not found"}), 404

    emp = row.admin
    line_items = (
        ExpenseLineItem.query.filter_by(claim_id=row.id)
        .order_by(ExpenseLineItem.sr_no.asc())
        .all()
    )
    if not line_items:
        return jsonify({"success": False, "message": "No line items for this claim"}), 404

    status = _claim_status_from_line_items(line_items)
    output = generate_expense_claim_excel(
        row,
        line_items,
        circle=getattr(emp, "circle", None) if emp else None,
        emp_type=getattr(emp, "emp_type", None) if emp else None,
        claim_status=status,
    )
    safe_emp = (row.emp_id or "claim").replace("/", "-")
    filename = f"Expense_Claim_{safe_emp}_{claim_id}.xlsx"
    return send_excel_file(output, filename)


@Accounts.route("/expense-claims/<int:claim_id>/verify", methods=["POST"])
@jwt_required()
def verify_expense_claim(claim_id):
    from .finance_controls import events, record
    actor = current_admin()
    row = ExpenseClaimHeader.query.filter_by(id=claim_id).with_for_update().first()
    if not actor or not row or not admin_id_in_tenant(row.admin_id):
        return jsonify(success=False, message="Claim not found"), 404
    history = events("claim", row.id)
    if actor.id == row.admin_id or history.filter_by(actor_id=actor.id, action="approve").first():
        return jsonify(success=False, message="Another Accounts reviewer must verify this claim."), 403
    if row.payout_status == "paid" or history.filter_by(action="verified").first():
        return jsonify(success=False, message="Claim already verified or paid."), 409
    if not row.expenses or any(line.status != "Approved" for line in row.expenses):
        return jsonify(success=False, message="Manager approval is required on every line."), 409
    record("claim", row.id, "verified", actor.id)
    db.session.commit()
    return jsonify(success=True), 200


@Accounts.route("/expense-claims/line-items/<int:line_item_id>/action", methods=["POST"])
@jwt_required()
def act_on_expense_claim_line_item(line_item_id):
    """Accounts: approve or reject a single expense claim line item."""
    email = get_jwt().get("email")
    approver = current_admin()
    if not approver:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    action = (data.get("action") or "").strip().lower()
    rejection_reason = (data.get("rejection_reason") or "").strip()

    if action not in ("approve", "reject"):
        return jsonify({"success": False, "message": "action must be approve or reject"}), 400
    if action == "reject" and not rejection_reason:
        return jsonify({"success": False, "message": "Rejection reason is required"}), 400

    line_item = db.session.get(ExpenseLineItem, line_item_id)
    claim = ExpenseClaimHeader.query.filter_by(id=line_item.claim_id).with_for_update().first() if line_item else None
    if not line_item or not claim or not admin_id_in_tenant(claim.admin_id):
        return jsonify({"success": False, "message": "Expense line item not found"}), 404
    from .manager import _is_manager_for_target
    from .finance_controls import record
    if approver.id == claim.admin_id or not _is_manager_for_target(approver, claim.admin):
        return jsonify(success=False, message="Only the assigned manager can review this claim."), 403
    db.session.refresh(line_item, with_for_update=True)
    if (line_item.status or "Pending") != "Pending":
        return jsonify({"success": False, "message": "Only pending items can be updated"}), 409

    employee = claim.admin or get_admin_in_tenant(claim.admin_id)
    if not employee:
        return jsonify({"success": False, "message": "Employee not found for this claim"}), 404

    new_status = "Approved" if action == "approve" else "Rejected"
    line_item.status = new_status
    line_item.rejection_reason = rejection_reason if action == "reject" else None
    record("claim", claim.id, action, approver.id, {"reason": rejection_reason[:500]})

    db.session.commit()

    try:
        send_claim_line_item_decision_email(
            line_item=line_item,
            claim_header=claim,
            employee=employee,
            approver=approver,
            action=action,
            rejection_reason=rejection_reason if action == "reject" else None,
        )
    except Exception as e:
        current_app.logger.warning(
            "Claim line item email failed (line_item_id=%s): %s", line_item_id, e
        )

    all_items = ExpenseLineItem.query.filter_by(claim_id=claim.id).all()
    claim_status = _claim_status_from_line_items(all_items)

    return jsonify(
        {
            "success": True,
            "message": f"Expense item {new_status.lower()}",
            "line_item": {
                "id": line_item.id,
                "status": line_item.status,
                "rejection_reason": line_item.rejection_reason,
            },
            "claim_status": claim_status,
            "claim_id": claim.id,
        }
    ), 200


def _parse_month_to_num(month_val):
    """
    Accepts:
      - "January" / "jan"
      - numeric month string/int like "1" / 1
    Returns 1..12 or raises ValueError.
    """
    if month_val is None:
        raise ValueError("month is required")

    if isinstance(month_val, int):
        m = month_val
    else:
        s = str(month_val).strip()
        if not s:
            raise ValueError("month is required")
        if s.isdigit():
            m = int(s)
        else:
            # Match calendar.month_name (1..12)
            lower = s.lower()
            month_lookup = {calendar.month_name[i].lower(): i for i in range(1, 13)}
            if lower not in month_lookup:
                # Also allow common abbreviations (jan, feb, ...)
                abbr_lookup = {calendar.month_name[i][:3].lower(): i for i in range(1, 13)}
                m = abbr_lookup.get(lower)
            else:
                m = month_lookup[lower]

    if m < 1 or m > 12:
        raise ValueError("Invalid month")
    return m


@Accounts.route("/payroll/generate", methods=["POST"])
@jwt_required()
def payroll_generate():
    """
    Create or recalculate payroll-by-month row using:
      - CTC breakup gross_salary prorated by calendar days (gross 1-day salary)
      - actual working days (Excel-style attendance logic)
      - deductions initially fetched from CTC breakup

    Expected JSON:
      {
        "admin_id": 123,
        "month": "January",     # or 1..12
        "year": "2026"
      }
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    month_val = data.get("month")
    year_val = data.get("year")

    try:
        admin_id = int(admin_id)
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception as e:
        return jsonify({"success": False, "message": str(e) or "Invalid input"}), 400

    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    # Calculate computed payroll amounts
    result = calculate_monthly_payroll_from_ctc_and_attendance(
        admin_id=admin_id,
        year=year_int,
        month_num=month_num,
    )

    month_name = calendar.month_name[month_num]
    year_str = str(year_int)

    row = MonthlyPayroll.query.filter_by(
        admin_id=admin_id,
        month_num=month_num,
        year=year_str,
    ).first()

    # Upsert
    if not row:
        row = MonthlyPayroll(
            admin_id=admin_id,
            month=month_name,
            month_num=month_num,
            year=year_str,
        )
        db.session.add(row)
    else:
        try:
            payroll_gov.assert_payroll_regeneratable(row)
            payroll_batch.assert_row_not_batch_frozen(row)
        except ValueError as e:
            return jsonify({"success": False, "message": str(e)}), 409

    # Earnings
    _apply_payroll_computed_result(row, result, overwrite_finals=True)

    # Deductions - computed fetched from CTC
    tds_meta = payroll_tds.apply_tds_to_payroll_row(row, overwrite_final=True)

    db.session.flush()
    payroll_gov.log_payroll_audit(
        row,
        "regenerate",
        viewer.id,
        comment="payroll/generate",
    )

    db.session.commit()
    payload = row.to_dict()
    payload["tds_meta"] = tds_meta
    return jsonify({"success": True, "payroll": payload}), 200


@Accounts.route("/payroll/deductions-update", methods=["PUT"])
@jwt_required()
def payroll_deductions_update():
    """
    Accounts can override the final deductions before saving.

    Expected JSON:
      {
        "admin_id": 123,
        "month": "January",
        "year": "2026",
        "epf_final": 0,
        "esic_final": 0,
        "ptax_final": 0,
        "actual_working_days": 22.5
      }
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id = data.get("admin_id")
    month_val = data.get("month")
    year_val = data.get("year")

    if admin_id is None or month_val is None or year_val is None:
        return jsonify({"success": False, "message": "admin_id, month, year are required"}), 400

    try:
        admin_id = int(admin_id)
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception as e:
        return jsonify({"success": False, "message": str(e) or "Invalid input"}), 400

    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    row = MonthlyPayroll.query.filter_by(
        admin_id=admin_id,
        month_num=month_num,
        year=str(year_int),
    ).with_for_update().first()
    if not row:
        return jsonify({"success": False, "message": "Payroll row not found. Generate it first."}), 404

    try:
        payroll_gov.assert_payroll_editable(row)
        payroll_batch.assert_row_not_batch_frozen(row)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 409

    for field, label in (
        ("epf_final", "EPF"), ("ptax_final", "P.Tax"), ("esic_final", "ESIC"),
        ("lwf_final", "LWF"), ("arrears_gross_final", "Arrears"),
        ("tds_final", "TDS"), ("actual_working_days", "Working days"),
        ("reimbursement_final", "Reimbursement"), ("loan_recovery_final", "Loan recovery"),
        ("leave_encashment_final", "Leave encashment"),
    ):
        if field not in data:
            continue
        if not _is_unsigned_amount(data[field]):
            return jsonify(success=False, message=f"{label} must be zero or a positive number without a sign."), 400

    from .models.payroll_opening import PayrollOpening
    if PayrollOpening.query.filter_by(admin_id=admin_id, period=date(year_int, month_num, 1)).filter(
            PayrollOpening.status != "rejected").first():
        return jsonify(success=False, message="This month has an opening balance. Review it before editing."), 409

    reason = data.get("override_reason") or ""
    if not isinstance(reason, str) or len(reason.strip()) > 240:
        return jsonify(success=False, message="Enter a deduction reason of up to 240 characters."), 400
    reason = reason.strip()
    edited = ("epf_final", "esic_final", "ptax_final", "lwf_final", "tds_final")
    overrides = [key for key in edited if key in data
                 and abs(float(data[key] or 0) - float(getattr(row, key) or 0)) > 0.005]
    if overrides and not reason:
        return jsonify(success=False, message="Enter a reason for overriding statutory deductions."), 400
    before = payroll_gov.snapshot_payroll_fields(row)
    prev_awd = float(row.actual_working_days or 0)
    working_days_changed = False

    if "actual_working_days" in data:
        calendar_days = int(
            row.calendar_days or calendar.monthrange(year_int, month_num)[1]
        )
        awd = float(data.get("actual_working_days") or 0.0)
        maximum = (0 if date(year_int, month_num, 1) > payroll_batch._today_ist() else
                   payroll_batch.counted_through_date(year_int, month_num).day)
        if awd > min(maximum, calendar_days):
            return jsonify(success=False, message=f"Payable days exceed the {maximum} days available."), 400
        row.actual_working_days = awd
        working_days_changed = abs(float(row.actual_working_days or 0) - prev_awd) > 1e-6
        if working_days_changed:
            try:
                result = calculate_monthly_payroll_from_ctc_and_attendance(
                    admin_id=admin_id, year=year_int, month_num=month_num, payable_override=awd)
            except ValueError as exc:
                db.session.rollback()
                return jsonify(success=False, message=str(exc)), 409
            _apply_payroll_computed_result(row, result, overwrite_finals=False)
            for key in ("epf", "esic", "ptax", "lwf", "reimbursement"):
                final = key + "_final"
                if final in data and float(data[final] or 0) == float(getattr(row, final) or 0):
                    data.pop(final)
                setattr(row, final, getattr(row, key + "_computed"))

    if "epf_final" in data:
        row.epf_final = float(data.get("epf_final") or 0.0)
    if "esic_final" in data:
        row.esic_final = float(data.get("esic_final") or 0.0)
    if "ptax_final" in data:
        row.ptax_final = float(data.get("ptax_final") or 0.0)
    if "lwf_final" in data:
        row.lwf_final = float(data.get("lwf_final") or 0.0)
    if "arrears_gross_final" in data:
        row.arrears_gross_final = float(data.get("arrears_gross_final") or 0.0)
        row.arrears_gross_computed = row.arrears_gross_final
    if "leave_encashment_final" in data:
        row.leave_encashment_final = float(data.get("leave_encashment_final") or 0.0)
        row.leave_encashment_computed = row.leave_encashment_final
    if "loan_recovery_final" in data:
        row.loan_recovery_final = float(data.get("loan_recovery_final") or 0.0)
        row.loan_recovery_computed = row.loan_recovery_final
    if "reimbursement_final" in data:
        row.reimbursement_final = float(data.get("reimbursement_final") or 0.0)
        row.reimbursement_computed = row.reimbursement_final

    requested_tds = None
    if "tds_final" in data:
        requested_tds = float(data.get("tds_final") or 0.0)
    elif not working_days_changed and row.tds_final is not None and row.tds_final != row.tds_computed:
        requested_tds = row.tds_final

    payroll_tds.refresh_payroll_tds_final(
        row,
        working_days_changed=working_days_changed and "tds_final" not in overrides,
        requested_tds_final=requested_tds,
    )

    if row.deductions_total_final > row.total_gross_amount():
        db.session.rollback()
        return jsonify(success=False, message="Deductions exceed earnings. Review the payroll amounts."), 409

    after = payroll_gov.snapshot_payroll_fields(row)
    changes = payroll_gov.diff_payroll_fields(before, after)
    if changes:
        payroll_gov.log_payroll_audit(
            row,
            "deductions_update",
            viewer.id,
            comment=reason[:240] if overrides else None,
            field_changes=changes,
        )

    payroll_batch.mark_accounts_saved(payroll_batch.batch_for_payroll_row(row))
    db.session.commit()
    return jsonify({"success": True, "payroll": row.to_dict()}), 200


@Accounts.route("/payroll/status", methods=["POST"])
@jwt_required()
def payroll_status_update():
    """Bulk transition payroll status: draft → reviewed → paid → locked."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    admin_ids = data.get("admin_ids") or []
    month_val = data.get("month")
    year_val = data.get("year")
    to_status = (data.get("status") or "").strip().lower()
    comment = (data.get("comment") or "").strip() or None

    if not isinstance(admin_ids, list) or not admin_ids:
        return jsonify({"success": False, "message": "admin_ids list is required"}), 400
    if not to_status:
        return jsonify({"success": False, "message": "status is required"}), 400

    try:
        admin_ids = [int(x) for x in admin_ids]
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception as e:
        return jsonify({"success": False, "message": str(e) or "Invalid input"}), 400

    updated = []
    errors = []
    allowed_ids = _tenant_admin_id_set(admin_ids)
    for admin_id in admin_ids:
        row = MonthlyPayroll.query.filter_by(
            admin_id=admin_id,
            month_num=month_num,
            year=str(year_int),
        ).with_for_update().first()
        if not row or admin_id not in allowed_ids:
            errors.append({"admin_id": admin_id, "message": "Payroll row not found"})
            continue
        try:
            payroll_batch.assert_legacy_status_allowed(row)
            payroll_gov.transition_payroll_status(
                row, to_status, viewer.id, comment=comment
            )
            updated.append(row.to_dict())
        except ValueError as e:
            errors.append({"admin_id": admin_id, "message": str(e)})

    db.session.commit()
    return jsonify({
        "success": len(errors) == 0,
        "updated": updated,
        "errors": errors,
    }), 200 if not errors else 207


@Accounts.route("/payroll/statutory-bonus-run", methods=["POST"])
@jwt_required()
def payroll_statutory_bonus_run():
    """Apply statutory bonus earning to draft payroll rows for a month."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    admin_ids = data.get("admin_ids") or []
    month_val = data.get("month")
    year_val = data.get("year")
    payout_mode = (data.get("payout_mode") or "monthly").strip().lower()

    if not isinstance(admin_ids, list) or not admin_ids:
        return jsonify({"success": False, "message": "admin_ids list is required"}), 400

    try:
        admin_ids = [int(x) for x in admin_ids]
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception as e:
        return jsonify({"success": False, "message": str(e) or "Invalid input"}), 400

    results = []
    errors = []
    allowed_ids = _tenant_admin_id_set(admin_ids)
    for admin_id in admin_ids:
        row = MonthlyPayroll.query.filter_by(
            admin_id=admin_id,
            month_num=month_num,
            year=str(year_int),
        ).first()
        if not row or admin_id not in allowed_ids:
            errors.append({"admin_id": admin_id, "message": "Payroll row not found"})
            continue
        try:
            payroll_batch.assert_row_not_batch_frozen(row)
            amount = payroll_gov.apply_statutory_bonus_to_row(
                row,
                payout_mode=payout_mode,
                actor_admin_id=viewer.id,
            )
            results.append({"admin_id": admin_id, "statutory_bonus_final": amount})
        except ValueError as e:
            errors.append({"admin_id": admin_id, "message": str(e)})

    db.session.commit()
    return jsonify({
        "success": len(errors) == 0,
        "results": results,
        "errors": errors,
    }), 200 if not errors else 207


@Accounts.route("/payroll/audit/<int:payroll_id>", methods=["GET"])
@jwt_required()
def payroll_audit_trail(payroll_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    row = db.session.get(MonthlyPayroll, payroll_id)
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Payroll not found"}), 404
    if not _accounts_can_access_any_profile(viewer) and row.admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403

    return jsonify({
        "success": True,
        "audit": payroll_gov.list_payroll_audit(payroll_id),
        "payroll": row.to_dict(),
    }), 200


@Accounts.route("/payroll/list", methods=["POST"])
@jwt_required()
def payroll_list():
    """
    Fetch payroll rows for given admin_ids + month + year.
    If a row doesn't exist yet, create it with computed deductions (initial finals),
    but if it exists, do NOT overwrite existing final deductions.

    Expected JSON:
      {
        "admin_ids": [1,2,3],
        "month": "January",
        "year": "2026"
      }
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_ids = data.get("admin_ids") or []
    month_val = data.get("month")
    year_val = data.get("year")
    circle = (data.get("circle") or "").strip()
    emp_type = (data.get("emp_type") or "").strip()

    if not isinstance(admin_ids, list) or not admin_ids:
        return jsonify({"success": False, "message": "admin_ids list is required"}), 400
    if month_val is None or year_val is None:
        return jsonify({"success": False, "message": "month and year are required"}), 400

    try:
        admin_ids = [int(x) for x in admin_ids]
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception:
        return jsonify({"success": False, "message": "Invalid admin_ids/month/year"}), 400

    if not _accounts_can_access_any_profile(viewer):
        # Non-Accounts users can only fetch their own payroll row.
        if not (len(admin_ids) == 1 and admin_ids[0] == viewer.id):
            return jsonify({"success": False, "message": "Access denied"}), 403

    if len(admin_ids) != len(set(admin_ids)):
        return jsonify(success=False, message="Duplicate employee selection."), 400
    if circle and emp_type and _accounts_can_access_any_profile(viewer):
        from .finance_controls import validate_roster
        try:
            validate_roster(admin_ids, circle, emp_type, year_int, month_num)
        except ValueError as exc:
            return jsonify(success=False, message=str(exc)), 409
    allowed_ids = _tenant_admin_id_set(admin_ids)
    admin_ids = [a for a in admin_ids if a in allowed_ids]

    month_name = calendar.month_name[month_num]
    year_str = str(year_int)

    openings = {}
    if admin_ids and _accounts_can_access_any_profile(viewer):
        from .models.payroll_opening import PayrollOpening
        openings = {r.admin_id: r.status for r in PayrollOpening.query.filter(
            PayrollOpening.admin_id.in_(admin_ids), PayrollOpening.period == date(year_int, month_num, 1),
            PayrollOpening.status != "rejected").all()}
        admin_ids = [aid for aid in admin_ids if aid not in openings]
    payrolls = []
    rows_to_create = []
    batch = None
    force_refresh = bool(data.get("refresh_attendance"))
    existing_rows = MonthlyPayroll.query.filter(
        MonthlyPayroll.admin_id.in_(admin_ids),
        MonthlyPayroll.month_num == month_num,
        MonthlyPayroll.year == year_str,
    ).all()
    existing_by_admin = {r.admin_id: r for r in existing_rows}
    if circle and emp_type and _accounts_can_access_any_profile(viewer):
        batch = payroll_batch.get_or_create_draft_batch(
            tenant_id=get_current_tenant_id(),
            circle=circle,
            emp_type=emp_type,
            month=month_name,
            month_num=month_num,
            year=year_str,
        )
        if force_refresh and payroll_batch.is_frozen_batch(batch):
            force_refresh = False
        if (
            batch.status in ("draft", "rejected")
            and not batch.accounts_saved
            and any(float(r.gross_salary_for_month or 0) > 0 or float(r.actual_working_days or 0) > 0 for r in existing_rows)
        ):
            batch.accounts_saved = True
    if not _accounts_can_access_any_profile(viewer):
        existing_by_admin = {key: row for key, row in existing_by_admin.items()
                             if payroll_batch.employee_may_see_payroll_row(row)}
        admin_ids = []
        payrolls.extend(existing_by_admin.values())
    overwrite_finals = bool(
        force_refresh or payroll_batch.should_overwrite_computed(batch)
    ) and not payroll_batch.is_frozen_batch(batch)

    # Create missing rows using computed values
    for admin_id in admin_ids:
        row = existing_by_admin.get(admin_id)
        if row:
            if payroll_gov.normalize_payroll_status(getattr(row, "status", None)) in payroll_gov.REGENERATE_BLOCKED_STATUSES:
                payrolls.append(row)
                continue
            if payroll_batch.is_frozen_batch(payroll_batch.batch_for_payroll_row(row) or batch):
                payrolls.append(row)
                continue
            if overwrite_finals or float(row.actual_working_days or 0) < 0 or float(row.gross_salary_for_month or 0) < 0:
                computed = calculate_monthly_payroll_from_ctc_and_attendance(
                    admin_id=admin_id,
                    year=year_int,
                    month_num=month_num,
                )
                _apply_payroll_computed_result(row, computed, overwrite_finals=True)
                payroll_tds.apply_tds_to_payroll_row(row, overwrite_final=True)
            elif row.tds_final is None and row.tds_computed is None:
                payroll_tds.apply_tds_to_payroll_row(row, overwrite_final=True)
            payrolls.append(row)
            continue

        computed = calculate_monthly_payroll_from_ctc_and_attendance(
            admin_id=admin_id,
            year=year_int,
            month_num=month_num,
        )
        new_row = MonthlyPayroll(
            admin_id=admin_id,
            month=month_name,
            month_num=month_num,
            year=year_str,
        )
        _apply_payroll_computed_result(new_row, computed, overwrite_finals=True)
        payroll_tds.apply_tds_to_payroll_row(new_row, overwrite_final=True)

        db.session.add(new_row)
        rows_to_create.append(new_row)
        payrolls.append(new_row)

    db.session.flush()
    if batch is not None and payroll_batch.is_editable_batch(batch):
        payroll_batch.sync_batch_members(batch, payrolls)
        if force_refresh:
            batch.accounts_saved = False
    db.session.commit()

    # Return only the columns your UI needs
    return jsonify({
        "success": True,
        "batch": payroll_batch.batch_public_payload(batch) if batch else None,
        "opening_status": openings,
        "payrolls": [
            {
                "admin_id": p.admin_id,
                "requires_attendance_refresh": p.ctc_gross_salary is None and p.status == "draft",
                "month": p.month,
                "month_num": p.month_num,
                "year": p.year,
                "one_day_salary": float(p.one_day_salary or 0.0),
                "gross_salary_for_month": p.gross_salary_for_month,
                "actual_working_days": p.actual_working_days,
                "epf_final": p.epf_final,
                "ptax_final": p.ptax_final,
                "esic_final": p.esic_final,
                "lwf_final": p.lwf_final,
                "arrears_gross_final": p.arrears_gross_final,
                "leave_encashment_final": p.leave_encashment_final,
                "loan_recovery_final": p.loan_recovery_final,
                "reimbursement_final": p.reimbursement_final,
                "statutory_bonus_final": p.statutory_bonus_final,
                "status": payroll_gov.normalize_payroll_status(getattr(p, "status", None)),
                "payroll_id": p.id,
                "tds_final": p.tds_final,
                "tds_computed": p.tds_computed,
                "net_salary_final": p.net_salary_final,
            }
            for p in payrolls
        ],
    }), 200


@Accounts.route("/payroll/history", methods=["POST"])
@jwt_required()
def payroll_history():
    """
    Read-only history from monthly_payrolls for a given month/year.
    Optionally filter by circle + emp_type (department) to match the filtered users list.

    Expected JSON:
      {
        "month": "January",
        "year": "2026",
        "circle": "NHQ",
        "emp_type": "Accounts"
      }
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    month_val = data.get("month")
    year_val = data.get("year")
    circle = (data.get("circle") or "").strip()
    emp_type = (data.get("emp_type") or "").strip()

    if month_val is None or year_val is None:
        return jsonify({"success": False, "message": "month and year are required"}), 400

    try:
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception:
        return jsonify({"success": False, "message": "Invalid month/year"}), 400

    q = (
        db.session.query(MonthlyPayroll, Admin)
        .join(Admin, Admin.id == MonthlyPayroll.admin_id)
        .filter(
            admin_tenant_clause(),
            MonthlyPayroll.month_num == month_num,
            MonthlyPayroll.year == str(year_int),
        )
    )

    if circle:
        q = q.filter(Admin.circle == circle)
    if emp_type:
        q = q.filter(Admin.emp_type == emp_type)

    q = q.order_by(Admin.first_name.asc(), Admin.emp_id.asc())
    rows = q.all()

    history = []
    for payroll, admin in rows:
        history.append({
            "admin_id": admin.id,
            "name": admin.first_name or "N/A",
            "emp_id": admin.emp_id,
            "circle": admin.circle,
            "emp_type": admin.emp_type,
            "month": payroll.month,
            "year": payroll.year,
            "gross_salary_for_month": float(payroll.gross_salary_for_month or 0.0),
            "epf_final": float(payroll.epf_final or 0.0),
            "ptax_final": float(payroll.ptax_final or 0.0),
            "esic_final": float(payroll.esic_final or 0.0),
            "lwf_final": float(payroll.lwf_final or 0.0),
            "arrears_gross_final": float(payroll.arrears_gross_final or 0.0),
            "leave_encashment_final": float(payroll.leave_encashment_final or 0.0),
            "loan_recovery_final": float(payroll.loan_recovery_final or 0.0),
            "tds_final": float(payroll.tds_final or 0.0),
            "actual_working_days": float(payroll.actual_working_days or 0.0),
            "net_salary_final": float(payroll.net_salary_final or 0.0),
            "created_at": isoformat_api(payroll.created_at),
            "updated_at": isoformat_api(payroll.updated_at),
        })

    return jsonify({"success": True, "history": history}), 200


@Accounts.route("/payroll/<int:payroll_id>/download", methods=["GET"])
@jwt_required()
def download_payroll_slip(payroll_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    payroll = db.session.get(MonthlyPayroll, payroll_id)
    if not payroll or not admin_id_in_tenant(payroll.admin_id):
        return jsonify({"success": False, "message": "Payroll record not found"}), 404

    err, decision = _compensation_read_decision(viewer, payroll.admin_id, export=True)
    if err:
        return err
    if not _accounts_can_access_any_profile(viewer) and payroll.admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403
    if (
        payroll.admin_id == viewer.id
        and not _accounts_can_access_any_profile(viewer)
        and not payroll_batch.employee_may_see_payroll_row(payroll)
    ):
        return jsonify({
            "success": False,
            "message": "This month is waiting on Finance approval and is not available yet.",
        }), 403

    blocked = require_sensitive_for_employee(viewer, payroll.admin_id)
    if blocked:
        return blocked

    admin = get_admin_in_tenant(payroll.admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    profile = EmployeeAccounts.query.filter_by(admin_id=admin.id).first()
    from types import SimpleNamespace
    snapshot = ctc_rev.resolve_ctc_snapshot_for_month(admin.id, int(payroll.year), int(payroll.month_num))
    ctc = SimpleNamespace(**snapshot) if snapshot else None
    employee_details = Employee.query.filter_by(admin_id=admin.id).first()

    emp_name = (getattr(admin, "first_name", None) or getattr(admin, "user_name", None) or "Employee").strip()
    emp_no = (getattr(admin, "emp_id", None) or "").strip() or "-"
    month_year = f"{payroll.month}-{payroll.year}"

    basic = float(getattr(ctc, "basic_salary", 0.0) or 0.0)
    da = float(getattr(ctc, "dearness_allowance", 0.0) or 0.0)
    hra = float(getattr(ctc, "hra", 0.0) or 0.0)
    heads, allowance_total = _allowances_from_ctc_row(ctc) if ctc else (None, 0.0)
    special = float((heads or {}).get("special_allowance", 0) or 0)
    conveyance = float((heads or {}).get("conveyance_allowance", 0) or 0)
    medical = float((heads or {}).get("medical_allowance", 0) or 0)
    lta = float((heads or {}).get("lta_allowance", 0) or 0)
    other = float(allowance_total or getattr(ctc, "other_allowance", 0.0) or 0.0)
    gross = float(getattr(payroll, "gross_salary_for_month", 0.0) or 0.0)
    epf = float(getattr(payroll, "epf_final", 0.0) or 0.0)
    ptax = float(getattr(payroll, "ptax_final", 0.0) or 0.0)
    esic = float(getattr(payroll, "esic_final", 0.0) or 0.0)
    lwf = float(getattr(payroll, "lwf_final", 0.0) or 0.0)
    arrears_gross = float(getattr(payroll, "arrears_gross_final", 0.0) or 0.0)
    leave_encash = float(getattr(payroll, "leave_encashment_final", 0.0) or 0.0)
    reimb = float(getattr(payroll, "reimbursement_final", 0.0) or 0.0)
    bonus = float(getattr(payroll, "statutory_bonus_final", 0.0) or 0.0)
    loan_rec = float(getattr(payroll, "loan_recovery_final", 0.0) or 0.0)
    _tds_final = getattr(payroll, "tds_final", None)
    tds = float(
        _tds_final if _tds_final is not None else getattr(payroll, "tds_computed", 0.0) or 0.0
    )
    total_ded = float(getattr(payroll, "deductions_total_final", 0.0) or 0.0)
    net = float(getattr(payroll, "net_salary_final", 0.0) or 0.0)
    work_days = float(getattr(payroll, "actual_working_days", 0.0) or 0.0)
    cal_days = int(getattr(payroll, "calendar_days", 0) or 0)

    prorated = _prorate_earning_heads_to_gross(
        basic=basic,
        da=da,
        hra=hra,
        special=special,
        conveyance=conveyance,
        medical=medical,
        lta=lta,
        other_fallback=other,
        target_gross=gross,
    )
    earning_lines = []
    if prorated["basic"] > 0:
        earning_lines.append(("Basic Salary", prorated["basic"]))
    if prorated["da"] > 0:
        earning_lines.append(("Dearness Allowance", prorated["da"]))
    if prorated["hra"] > 0:
        earning_lines.append(("HRA", prorated["hra"]))
    for label, key in (
        ("Special Allowance", "special"),
        ("Conveyance", "conveyance"),
        ("Medical Allowance", "medical"),
        ("LTA", "lta"),
    ):
        if prorated[key] > 0:
            earning_lines.append((label, prorated[key]))
    if not earning_lines:
        earning_lines.append(("Gross Earnings", gross))

    if arrears_gross > 0:
        earning_lines.append(("Salary Arrears", arrears_gross))
    if leave_encash > 0:
        earning_lines.append(("Leave Encashment", leave_encash))
    if reimb > 0:
        earning_lines.append(("FBP Reimbursement", reimb))
    if bonus > 0:
        earning_lines.append(("Statutory Bonus", bonus))
    total_gross_earn = round(gross + arrears_gross + leave_encash + reimb + bonus, 2)

    deduction_lines = [
        ("EPF", epf),
        ("P.Tax", ptax),
        ("ESIC", esic),
    ]
    if lwf > 0:
        deduction_lines.append(("LWF", lwf))
    if loan_rec > 0:
        deduction_lines.append(("Loan Recovery", loan_rec))
    deduction_lines.append(("Income Tax (TDS)", tds))
    pair_rows = max(len(earning_lines), len(deduction_lines)) + 2

    ytd = _payroll_ytd_for_employee(
        payroll.admin_id,
        int(payroll.year),
        int(payroll.month_num),
    )

    leave_balance = LeaveBalance.query.filter_by(admin_id=admin.id).first()
    pl_balance = float((leave_balance.privilege_leave_balance if leave_balance else 0.0) or 0.0)
    cl_balance = float((leave_balance.casual_leave_balance if leave_balance else 0.0) or 0.0)

    from .work_schedule import dates_in_span, is_weekly_off
    from .models.payroll_batch import PayrollBatchMember

    month_num = int(getattr(payroll, "month_num", 0) or 0)
    year_int = int(getattr(payroll, "year", 0) or 0)
    weekly_off_days = 0
    if 1 <= month_num <= 12 and year_int > 0:
        start = date(year_int, month_num, 1)
        end = start.replace(day=calendar.monthrange(year_int, month_num)[1])
        tenant_id = tenant_id_for_admin(admin)
        emp_type = (getattr(admin, "emp_type", None) or "").strip()
        member = PayrollBatchMember.query.filter_by(payroll_id=payroll.id).first()
        if member and member.batch and member.batch.tenant_id == tenant_id:
            emp_type = member.batch.emp_type
        start = max(start, admin.doj or start)
        end = min(end, admin.exit_date or end)
        weekly_off_days = sum(is_weekly_off(day, emp_type, tenant_id) for day in dates_in_span(start, end))

    def _fmt_balance(v):
        vv = float(v or 0.0)
        if abs(vv - round(vv)) < 1e-6:
            return str(int(round(vv)))
        s = f"{vv:.2f}"
        return s.rstrip("0").rstrip(".")

    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    from .document_branding import draw_document_footer, draw_document_header, draw_payslip_signatory, load_document_branding

    tenant_id = tenant_id_for_admin(admin)
    branding = load_document_branding(tenant_id)
    install_page_watermark(c, A4, branding=branding)
    left_margin = 36
    right_margin = width - 36
    usable_w = right_margin - left_margin
    c.setLineWidth(0.5)
    # Six columns only: [Earnings, Amount, Gross] + [Deductions, Amount, Gross]
    x0 = left_margin
    x1 = x0 + usable_w * 0.27
    x2 = x1 + usable_w * 0.115
    x3 = x2 + usable_w * 0.115
    # Right side (Deductions): shift boundary to reduce the visual gap after the
    # "Deductions" label and give more width to the "Amount" column so Net Amount
    # fits cleanly in the last column.
    #
    # Total for right half must remain 0.5 * usable_w to keep table width unchanged.
    x4 = x3 + usable_w * 0.22   # narrower "Deductions" label column
    x5 = x4 + usable_w * 0.16   # wider "Amount" column
    x6 = x5 + usable_w * 0.12   # remaining width for "Gross Salary" column

    def _clip_text(text, max_chars=42):
        t = str(text or "-").strip()
        if len(t) <= max_chars:
            return t
        return f"{t[:max_chars - 3]}..."

    def _amt_right(right_edge, yy, text):
        """Right-align amount inside column ending at right_edge (pt)."""
        c.drawRightString(right_edge - 6, yy, text)

    from .company_mailbox import company_mailbox

    finance_email = company_mailbox("EMAIL_FINANCE", tenant_id) or company_mailbox("EMAIL_ACCOUNTS", tenant_id)
    contact = (f"Email: {finance_email}",) if finance_email else ()
    y = min(draw_document_header(c, width, height - 32, branding, extra_lines=contact), height - 82)
    c.setLineWidth(0.7)
    c.line(left_margin + 40, y - 4, right_margin - 40, y - 4)

    y -= 28
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(width / 2, y, "Pay Slip")
    y -= 16
    c.setFont("Helvetica-Bold", 11)
    c.drawCentredString(width / 2, y, f"for {month_year}")
    y -= 18
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(width / 2, y, emp_name)

    y -= 14
    c.line(left_margin, y, right_margin, y)
    y -= 16
    meta_font = "Helvetica"
    meta_size = 10
    c.setFont(meta_font, meta_size)

    mid_split = left_margin + usable_w * 0.5
    left_block_end = mid_split - 10
    right_block_start = mid_split + 10
    label_line_step = 10

    meta_left = [
        ("Employee Number", emp_no),
        ("Function", getattr(profile, "function", None) or getattr(admin, "emp_type", None) or "-"),
        (
            "Designation",
            (getattr(profile, "designation", None) or (getattr(employee_details, "designation", None) if employee_details else None) or "-"),
        ),
        ("Location", getattr(profile, "location", None) or getattr(admin, "circle", None) or "-"),
        ("Bank Details", _clip_text(getattr(profile, "bank_details", None), 38)),
        ("Date of joining", getattr(admin, "doj", None).strftime("%d-%b-%y") if getattr(admin, "doj", None) else "-"),
    ]
    meta_right = [
        ("Tax Regime", getattr(profile, "tax_regime", None) or "Regular Tax Regime"),
        ("Income Tax Number (PAN)", getattr(profile, "pan", None) or "-"),
        ("Universal Account Number (UAN)", getattr(profile, "uan", None) or "-"),
        ("PF account number", getattr(profile, "pf_account_number", None) or "-"),
        ("ESI Number", getattr(profile, "esi_number", None) or "-"),
        ("PR Account Number (PRAN)", getattr(profile, "pran", None) or "-"),
    ]

    # Tight label columns: colon sits just after longest label (capped), not a fixed 84% band — frees space for values
    left_inner_w = left_block_end - left_margin - 14
    right_inner_w = right_margin - right_block_start - 14
    max_left_pt = max(stringWidth(l[0], meta_font, meta_size) for l in meta_left)
    # Left: keep compact so value has enough room.
    meta_left_max_w = min(max_left_pt, left_inner_w * 0.38)
    left_colon_x = left_margin + 2 + meta_left_max_w + 4
    left_val_x = left_colon_x + 6
    left_val_max_w = max(24.0, left_block_end - left_val_x)

    # Right: reserve space for values, widen label band, shrink label font if needed
    # so long labels (Income Tax Number (PAN), UAN, PRAN) stay on one line.
    min_value_reserve = 110
    right_label_band = max(120.0, min(right_inner_w * 0.78, right_inner_w - min_value_reserve))
    meta_right_font_size = meta_size
    for sz in (10, 9, 8):
        wmax = max(stringWidth(r[0], meta_font, sz) for r in meta_right)
        if wmax <= right_label_band:
            meta_right_font_size = float(sz)
            break
    meta_right_max_w = right_label_band
    # Slightly larger gap between label and value on the right so
    # the data sits visually apart from "Tax Regime" text.
    right_colon_x = right_block_start + meta_right_max_w + 4
    right_val_x = right_colon_x + 10
    right_val_max_w = max(28.0, right_margin - right_val_x - 4)

    y_cursor = y
    for i in range(6):
        left_lines = _wrap_lines_pdf(meta_left[i][0], meta_font, meta_size, meta_left_max_w)
        right_lines = _wrap_lines_pdf(
            meta_right[i][0], meta_font, meta_right_font_size, meta_right_max_w
        )
        n_lines = max(len(left_lines), len(right_lines), 1)
        for j, line in enumerate(left_lines):
            c.setFont(meta_font, meta_size)
            c.drawString(left_margin + 2, y_cursor - j * label_line_step, line)
        for j, line in enumerate(right_lines):
            c.setFont(meta_font, meta_right_font_size)
            c.drawString(right_block_start, y_cursor - j * label_line_step, line)
        c.setFont(meta_font, meta_size)
        c.drawString(left_colon_x, y_cursor, ":")
        c.drawString(right_colon_x, y_cursor, ":")
        val_l = _fit_text_pdf(str(meta_left[i][1]), meta_font, meta_size, left_val_max_w)
        c.drawString(left_val_x, y_cursor, val_l)
        val_r = _fit_text_pdf(str(meta_right[i][1]), meta_font, meta_size, right_val_max_w)
        c.drawString(right_val_x, y_cursor, val_r)
        y_cursor -= 6 + n_lines * label_line_step

    y = y_cursor - 4
    c.line(left_margin, y, right_margin, y)
    y -= 18

    # Attendance section (full content width)
    att_left = left_margin
    att_right = right_margin
    att_h = 78
    att_top = y
    att_bottom = y - att_h
    c.setLineWidth(0.45)
    c.rect(att_left, att_bottom, att_right - att_left, att_top - att_bottom)
    c.line(att_left, att_top - 22, att_right, att_top - 22)
    split_x = att_left + (att_right - att_left) * 0.72
    c.line(split_x, att_top, split_x, att_bottom)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(att_left + 5, att_top - 15, "Attendance Details")
    c.drawRightString(att_right - 6, att_top - 15, "Value")
    c.setFont("Helvetica", 10)
    r1, r2, r3 = att_top - 36, att_top - 54, att_top - 72
    c.drawString(att_left + 5, r1, "CL/PL")
    _amt_right(att_right, r1, f"{_fmt_balance(pl_balance)}/{_fmt_balance(cl_balance)} Days")
    c.drawString(att_left + 5, r2, "Payable Days")
    _amt_right(att_right, r2, f"{_fmt_balance(work_days)} Days")
    c.drawString(att_left + 5, r3, "Weekly Off")
    _amt_right(att_right, r3, f"{weekly_off_days} Days")

    y = att_bottom - 18
    row_h = 22
    hdr_h = 22
    body_rows = max(8, pair_rows)

    # Earnings / deductions table (aligned to six-column grid)
    table_top = y
    table_bottom = table_top - hdr_h - body_rows * row_h
    for xx in (x0, x1, x2, x3, x4, x5, x6):
        c.line(xx, table_top, xx, table_bottom)
    horiz = [table_top, table_top - hdr_h]
    for i in range(1, body_rows + 1):
        horiz.append(table_top - hdr_h - i * row_h)
    for yy in horiz:
        c.line(x0, yy, x6, yy)

    hdr_y = table_top - 12
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(x0 + 4, hdr_y, "Earnings")
    c.drawCentredString((x1 + x2) / 2, hdr_y, "Amount")
    c.drawCentredString((x2 + x3) / 2, hdr_y, "Gross Salary")
    c.drawString(x3 + 4, hdr_y, "Deductions")
    c.drawCentredString((x4 + x5) / 2, hdr_y, "Amount")
    c.drawCentredString((x5 + x6) / 2, hdr_y, "Gross Salary")

    r = table_top - hdr_h - 14
    c.setFont("Helvetica", 10)
    cum_earn = 0.0
    cum_ded = 0.0
    for i in range(pair_rows - 2):
        if i < len(earning_lines):
            elabel, eamt = earning_lines[i]
            cum_earn = round(cum_earn + float(eamt), 2)
            c.drawString(x0 + 4, r, elabel)
            _amt_right(x2, r, _fmt_money(eamt))
            _amt_right(x3, r, _fmt_money(cum_earn))
        if i < len(deduction_lines):
            dlabel, damt = deduction_lines[i]
            cum_ded = round(cum_ded + float(damt), 2)
            c.drawString(x3 + 4, r, dlabel)
            _amt_right(x5, r, _fmt_money(damt))
            _amt_right(x6, r, _fmt_money(cum_ded))
        r -= row_h

    c.setFont("Helvetica-Bold", 10)
    c.drawString(x0 + 4, r, "Total Earnings")
    _amt_right(x2, r, _fmt_money(total_gross_earn))
    _amt_right(x3, r, _fmt_money(total_gross_earn))
    c.drawString(x3 + 4, r, "Total Deductions")
    _amt_right(x5, r, _fmt_money(total_ded))
    _amt_right(x6, r, _fmt_money(total_ded))

    r -= row_h
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(x3 + 4, r, "Net Amount")
    _amt_right(x6, r, f"Rs. {_fmt_money(net)}")

    y = table_bottom - 12
    c.setFont("Helvetica-Bold", 9.5)
    fy_lbl = ytd.get("fy_label") or ""
    c.drawString(
        left_margin,
        y,
        f"Year to Date (FY {fy_lbl}, through {payroll.month} {payroll.year})",
    )
    y -= 14
    c.setFont("Helvetica", 9)
    ytd_pairs = (
        ("Gross", ytd.get("gross_salary_for_month", 0)),
        ("Arrears", ytd.get("arrears_gross_final", 0)),
        ("Bonus", ytd.get("statutory_bonus_final", 0)),
        ("Leave encashment", ytd.get("leave_encashment_final", 0)),
        ("Reimbursement", ytd.get("reimbursement_final", 0)),
        ("Loan recovery", ytd.get("loan_recovery_final", 0)),
        ("Total earnings", ytd.get("total_gross", 0)),
        ("EPF", ytd.get("epf_final", 0)),
        ("P.Tax", ytd.get("ptax_final", 0)),
        ("ESIC", ytd.get("esic_final", 0)),
        ("LWF", ytd.get("lwf_final", 0)),
        ("TDS", ytd.get("tds_final", 0)),
        ("Net pay", ytd.get("net_salary_final", 0)),
    )
    ytd_cols = 3
    for i, (lbl, val) in enumerate(ytd_pairs):
        col = i % ytd_cols
        row_i = i // ytd_cols
        xx = left_margin + col * (usable_w / ytd_cols)
        yy = y - row_i * 11
        c.drawString(xx, yy, f"{lbl}: {_fmt_money(val)}")
    y -= ((len(ytd_pairs) + ytd_cols - 1) // ytd_cols) * 11 + 8

    words = _rupees_in_words(net)
    c.setFont("Helvetica", 10)
    c.drawString(left_margin, y, "Amount (in words):")
    y -= 16
    c.drawString(left_margin, y, f"Indian Rupees {words} Only")

    if y - 84 < 30:
        c.showPage()
        y = height - 50
    draw_payslip_signatory(c, right_margin, y - 54, branding)
    draw_document_footer(c, width, branding)

    c.save()
    buffer.seek(0)

    filename = f"payroll-slip-{emp_no}-{payroll.month}-{payroll.year}.pdf".replace(" ", "-")
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name=filename)


def _batch_or_404(batch_id):
    row = db.session.get(payroll_batch.PayrollBatch, int(batch_id)) if batch_id else None
    if not row or int(row.tenant_id) != int(get_current_tenant_id()):
        return None
    return row


@Accounts.route("/payroll-batches", methods=["GET"])
@jwt_required()
def payroll_batches_list():
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    month_val = request.args.get("month")
    year_val = request.args.get("year")
    if month_val is None or year_val is None:
        return jsonify({"success": False, "message": "month and year are required"}), 400
    try:
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception:
        return jsonify({"success": False, "message": "Invalid month/year"}), 400
    rows = payroll_batch.list_batches_for_month(
        tenant_id=get_current_tenant_id(),
        month_num=month_num,
        year=year_int,
    )
    return jsonify({
        "success": True,
        "batches": [payroll_batch.batch_public_payload(b) for b in rows],
    }), 200


@Accounts.route("/payroll-batches/<int:batch_id>", methods=["GET"])
@jwt_required()
def payroll_batch_detail(batch_id):
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    batch = _batch_or_404(batch_id)
    if not batch:
        return jsonify({"success": False, "message": "Batch not found"}), 404
    members = []
    for member in batch.members or []:
        if not member.included:
            continue
        payroll = member.payroll or db.session.get(MonthlyPayroll, member.payroll_id)
        admin = get_admin_in_tenant(member.admin_id)
        if not payroll:
            continue
        members.append({
            **payroll.to_dict(),
            "name": getattr(admin, "first_name", None) if admin else None,
            "empId": getattr(admin, "emp_id", None) if admin else None,
            "has_payslip": bool(
                payroll_batch.existing_payslip(member.admin_id, batch.month, batch.year)
            ),
        })
    return jsonify({
        "success": True,
        "batch": payroll_batch.batch_public_payload(batch),
        "members": members,
    }), 200


@Accounts.route("/payroll-batches/<int:batch_id>/submit", methods=["POST"])
@jwt_required()
def payroll_batch_submit(batch_id):
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    batch = _batch_or_404(batch_id)
    if not batch:
        return jsonify({"success": False, "message": "Batch not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        db.session.refresh(batch, with_for_update=True)
        if "include_admin_ids" in data and not data["include_admin_ids"]:
            raise ValueError("Select at least one employee.")
        warnings = payroll_batch.submit_batch(
            batch,
            actor_admin_id=viewer.id,
            include_admin_ids=data.get("include_admin_ids"),
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 409
    submitted_on = (batch.submitted_at.date().isoformat() if batch.submitted_at else "")
    try:
        send_payroll_batch_finance_request_email(
            circle=batch.circle,
            emp_type=batch.emp_type,
            month=batch.month,
            year=batch.year,
            submitted_on=submitted_on,
        )
    except Exception:
        current_app.logger.warning("Payroll batch finance request email failed")
    db.session.commit()
    return jsonify({
        "success": True,
        "batch": payroll_batch.batch_public_payload(batch),
        "warnings": warnings,
    }), 200


@Accounts.route("/payroll-batches/<int:batch_id>/return", methods=["POST"])
@jwt_required()
def return_unpaid_batch(batch_id):
    from .finance_controls import record
    actor = current_admin()
    if not actor or not _accounts_can_access_any_profile(actor):
        return jsonify(success=False, message="Access denied"), 403
    batch = _batch_or_404(batch_id)
    if not batch:
        return jsonify(success=False, message="Batch not found"), 404
    db.session.refresh(batch, with_for_update=True)
    if batch.status != "approved" or batch.salary_credited_confirmed:
        return jsonify(success=False, message="Only approved, unpaid batches can be returned."), 409
    try:
        event = record("payroll", batch.id, "returned", actor.id, request.get_json(silent=True), reason_required=True)
        batch.status = payroll_batch.BATCH_REJECTED
        batch.accounts_saved = True
        batch.decision_comment = event.reason
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 400
    return jsonify(success=True), 200


@Accounts.route("/payroll-batches/<int:batch_id>/generate-payslips", methods=["POST"])
@jwt_required()
def payroll_batch_generate_payslips(batch_id):
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    batch = _batch_or_404(batch_id)
    if not batch:
        return jsonify({"success": False, "message": "Batch not found"}), 404
    data = request.get_json(silent=True) or {}
    if data.get("confirm_salary_credited") is not True:
        return jsonify({
            "success": False,
            "message": "Confirm that salary has been credited before generating payslips.",
        }), 400
    try:
        db.session.refresh(batch, with_for_update=True)
        from .finance_controls import FinanceEvent, record, events, validate_members, batch_version
        from .payroll_tds_service import validate_payment
        if batch.salary_credited_confirmed or batch.status != "approved":
            raise ValueError("Only approved, uncredited batches can be released.")
        included = validate_members(batch)
        approval = events("payroll", batch.id).filter_by(action="approve").order_by(FinanceEvent.id.desc()).first()
        if not approval or approval.review_version != batch_version(batch):
            raise ValueError("Return this unpaid batch for a fresh Finance review before release.")
        admins = {emp.id: emp for emp in tenant_admin_query().filter(
            Admin.id.in_([m.admin_id for m in included])).order_by(Admin.id).with_for_update().all()}
        for member in included:
            validate_payment(member.payroll)
            if payroll_batch.existing_payslip(member.admin_id, batch.month, batch.year):
                raise ValueError("An employee already has a payslip for this month. Reconcile before release.")
        payroll_batch.confirm_salary_credited(batch, actor_admin_id=viewer.id)
        month_end = date(int(batch.year), batch.month_num, calendar.monthrange(int(batch.year), batch.month_num)[1])
        record("payroll", batch.id, "credited", viewer.id, data, payment=True, earliest=month_end)
    except ValueError as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 409

    created = 0
    skipped = 0
    mailed = 0
    recipients = []
    for member in included:
        payroll = member.payroll
        admin = admins[member.admin_id]
        apply_loan_recovery_after_payroll(member.admin_id, float(payroll.loan_recovery_final or 0))
        rel_path = payroll_batch.write_generated_payslip_pdf(payroll, admin)
        db.session.add(PaySlip(
            admin_id=member.admin_id,
            month=batch.month,
            year=batch.year,
            file_path=rel_path,
        ))
        created += 1
        recipients.append(admin)
    payroll_batch.mark_payslips_issued(batch)
    db.session.commit()
    for admin in recipients:
        try:
            ok, _ = send_payslip_uploaded_email(admin, batch.month, batch.year)
            if ok:
                mailed += 1
        except Exception:
            current_app.logger.warning("Payslip mail failed for batch member %s", admin.id)
    return jsonify({
        "success": True,
        "batch": payroll_batch.batch_public_payload(batch),
        "created": created,
        "skipped": skipped,
        "mailed": mailed,
    }), 200


@Accounts.route("/employee-accounts-profile", methods=["GET"])
@jwt_required()
def get_employee_accounts_profile():
    """
    Load Accounts payroll/statutory profile for one employee.
    Query: admin_id (int) OR employee_number (matches admins.emp_id).
    If omitted, returns the logged-in user's profile.
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    admin_id_param = request.args.get("admin_id", type=int)
    employee_number = (request.args.get("employee_number") or "").strip()

    target_admin = None
    if _accounts_can_access_any_profile(viewer):
        if admin_id_param:
            target_admin = get_admin_in_tenant(admin_id_param)
        elif employee_number:
            target_admin = _find_admin_by_employee_number(employee_number)
        else:
            target_admin = viewer
    else:
        target_admin = viewer
        if admin_id_param and admin_id_param != viewer.id:
            return jsonify({"success": False, "message": "You can only view your own profile"}), 403
        if employee_number:
            resolved = _find_admin_by_employee_number(employee_number)
            if not resolved or resolved.id != viewer.id:
                return jsonify({"success": False, "message": "Invalid employee number for your account"}), 403

    if not target_admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    row = EmployeeAccounts.query.filter_by(admin_id=target_admin.id).first()
    employee_details = Employee.query.filter_by(admin_id=target_admin.id).first()

    # Auto-fill defaults from authoritative tables.
    # Rule: use EmployeeAccounts value if it's set, otherwise fallback to:
    # - function -> Admin.emp_type
    # - date_of_joining -> Admin.doj
    # - designation -> Employee.designation
    base = row.to_dict() if row else {}

    def _str_or_none(x):
        if x is None:
            return None
        s = str(x).strip()
        return s or None

    def _date_iso(d):
        if d is None:
            return None
        return d.isoformat() if hasattr(d, "isoformat") else None

    auto_function = _str_or_none(getattr(target_admin, "emp_type", None))
    auto_designation = _str_or_none(getattr(employee_details, "designation", None)) if employee_details else None
    auto_doj = _date_iso(getattr(target_admin, "doj", None))

    from .compensation_visibility import CompensationAccess, FULL as _VIS_FULL

    # HR and Accounts edit this record; masking PAN/bank here would wipe values on save.
    if _accounts_can_access_any_profile(viewer):
        decision = CompensationAccess(_VIS_FULL, own=int(target_admin.id) == int(viewer.id))
    elif int(target_admin.id) == int(viewer.id):
        decision = CompensationAccess(_VIS_FULL, own=True)
    else:
        err, decision = _compensation_read_decision(viewer, target_admin.id)
        if err:
            return err

    from .commands.payroll_lifecycle_logic import parse_bank_details_text

    profile = {
        "id": base.get("id"),
        "admin_id": base.get("admin_id"),
        "employee_number": base.get("employee_number") or getattr(target_admin, "emp_id", None),
        "function": _str_or_none(base.get("function")) or auto_function,
        "designation": _str_or_none(base.get("designation")) or auto_designation,
        "location": base.get("location"),
        "bank_details": base.get("bank_details"),
        "bank": parse_bank_details_text(base.get("bank_details")),
        "date_of_joining": base.get("date_of_joining") or auto_doj,
        "tax_regime": base.get("tax_regime"),
        "tax_regime_override": base.get("tax_regime_override"),
        "tax_regime_override_reason": base.get("tax_regime_override_reason"),
        "active_tax_regime_override": base.get("active_tax_regime_override"),
        "pan": base.get("pan"),
        "uan": base.get("uan"),
        "pf_account_number": base.get("pf_account_number"),
        "esi_number": base.get("esi_number"),
        "pran": base.get("pran"),
        "created_at": base.get("created_at"),
        "updated_at": base.get("updated_at"),
    }

    from .compensation_visibility import apply_visibility, last4, log_compensation_view

    log_compensation_view(viewer, target_admin.id, "employee_accounts_profile", decision.status)
    payload = apply_visibility({"success": True, "profile": profile}, decision)
    if decision.status == "full" and profile.get("bank_details"):
        payload["bank_last4"] = last4(profile.get("bank_details"))
    payload["admin"] = {
        "id": target_admin.id,
        "emp_id": target_admin.emp_id,
        "first_name": target_admin.first_name,
        "email": target_admin.email,
        "doj": target_admin.doj.isoformat() if target_admin.doj else None,
    }
    return jsonify(payload), 200


@Accounts.route("/employee-accounts-profile", methods=["PUT"])
@jwt_required()
def put_employee_accounts_profile():
    """
    Partial save. If body contains employee_number, it must match an existing Admin.emp_id;
    then admin_id is set and all other provided fields are merged.
    Staff (Accounts/HR/Admin) may pass admin_id to edit a specific employee without sending employee_number again.
    """
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    data = request.get_json(silent=True) or {}
    admin_id_body = data.get("admin_id")
    try:
        admin_id_body = int(admin_id_body) if admin_id_body is not None and str(admin_id_body).strip() else None
    except (TypeError, ValueError):
        admin_id_body = None

    employee_number_in = data.get("employee_number")
    if employee_number_in is not None:
        employee_number_in = str(employee_number_in).strip() or None

    target_admin = None
    if _accounts_can_access_any_profile(viewer):
        if admin_id_body:
            target_admin = get_admin_in_tenant(admin_id_body)
        elif employee_number_in:
            target_admin = _find_admin_by_employee_number(employee_number_in)
        else:
            target_admin = viewer
    else:
        target_admin = viewer
        if admin_id_body and admin_id_body != viewer.id:
            return jsonify({"success": False, "message": "You can only update your own profile"}), 403
        if employee_number_in:
            resolved = _find_admin_by_employee_number(employee_number_in)
            if not resolved or resolved.id != viewer.id:
                return jsonify({
                    "success": False,
                    "message": "Employee number does not match your account",
                }), 400

    if not target_admin:
        if employee_number_in:
            return jsonify({
                "success": False,
                "message": "Employee number does not match any employee (check Admin emp_id)",
            }), 400
        return jsonify({"success": False, "message": "Employee not found"}), 404

    if employee_number_in:
        resolved = _find_admin_by_employee_number(employee_number_in)
        if not resolved or resolved.id != target_admin.id:
            return jsonify({
                "success": False,
                "message": "Employee number does not match this employee's emp_id",
            }), 400

    row = EmployeeAccounts.query.filter_by(admin_id=target_admin.id).first()
    if not row:
        row = EmployeeAccounts(
            admin_id=target_admin.id,
            employee_number=(employee_number_in or (target_admin.emp_id or "")).strip() or None,
        )
        db.session.add(row)
    else:
        if employee_number_in:
            row.employee_number = employee_number_in
        elif not row.employee_number and target_admin.emp_id:
            row.employee_number = (target_admin.emp_id or "").strip() or None

    if "tax_regime" in data and not _accounts_can_access_any_profile(viewer):
        from . import tax_regime_service as regime_svc
        from .commands.tds_logic import normalize_regime
        new_regime = (data.get("tax_regime") or "").strip()
        old_regime = (row.tax_regime or "").strip() if row else ""
        if normalize_regime(new_regime) != normalize_regime(old_regime):
            allowed, lock_msg = regime_svc.employee_may_change_regime(target_admin.id)
            if not allowed:
                return jsonify({"success": False, "message": lock_msg}), 400

    for key in _EMP_ACC_STRING_FIELDS:
        if key not in data:
            continue
        val = data.get(key)
        setattr(row, key, (str(val).strip() if val is not None and str(val).strip() else None))

    if isinstance(data.get("bank"), dict):
        from .commands.payroll_lifecycle_logic import format_bank_details_text
        from .document_identity import normalize_ifsc, validate_ifsc
        from .pii_crypto import pii_set

        bank_in = data.get("bank") or {}
        ifsc_raw = str(bank_in.get("ifsc_code") or bank_in.get("ifsc") or "").strip()
        ifsc = normalize_ifsc(ifsc_raw) if ifsc_raw else ""
        if ifsc and not validate_ifsc(ifsc):
            return jsonify({"success": False, "message": "IFSC must be 11 characters (e.g. HDFC0001234)."}), 400
        formatted = format_bank_details_text({
            "account_holder": bank_in.get("account_holder") or bank_in.get("holder"),
            "bank_account_number": bank_in.get("bank_account_number") or bank_in.get("account"),
            "bank_name": bank_in.get("bank_name") or bank_in.get("bank"),
            "ifsc_code": ifsc,
            "bank_branch_code": bank_in.get("bank_branch_code") or bank_in.get("branch"),
            "account_type": bank_in.get("account_type") or bank_in.get("type"),
            "notes": bank_in.get("notes"),
        })
        pii_set(row, "bank_details", formatted)

    if "date_of_joining" in data:
        row.date_of_joining = _parse_doj(data.get("date_of_joining"))

    row.updated_at = utc_now()
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("employee_accounts save")
        return jsonify({"success": False, "message": str(e)}), 500

    saved = row.to_dict()
    from .commands.payroll_lifecycle_logic import parse_bank_details_text

    saved["bank"] = parse_bank_details_text(saved.get("bank_details"))
    return jsonify({
        "success": True,
        "message": "Pay and statutory details saved",
        "profile": saved,
    }), 200


@Accounts.route("/noc-requests", methods=["GET"])
@jwt_required()
@accounts_department_required
def accounts_list_noc_department_requests():
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    status_raw = (request.args.get("status") or "All").strip()
    items = list_noc_requests("accounts", admin, status_raw)
    return jsonify({"success": True, "requests": items}), 200


@Accounts.route("/noc-requests/<int:req_id>/upload", methods=["POST"])
@jwt_required()
@accounts_department_required
def accounts_upload_noc_department_document(req_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    file = request.files.get("file")
    out = upload_noc_document("accounts", admin, req_id, file)
    code = out.pop("http", 200)
    return jsonify({k: v for k, v in out.items()}), code


@Accounts.route("/noc-requests/<int:req_id>/download", methods=["GET"])
@jwt_required()
@accounts_department_required
def accounts_download_noc_department_document(req_id):
    admin = current_admin()
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404
    out = download_noc_document("accounts", admin, req_id)
    if not out.get("success"):
        return jsonify({"success": False, "message": out.get("message", "Error")}), out.get("http", 400)
    from .pdf_watermark import send_download_file
    return send_download_file(
        path=out["path"],
        download_name=out["download_name"],
        as_attachment=True,
    )


def _compliance_csv_response(csv_text: str, filename: str):
    buffer = BytesIO()
    buffer.write("\ufeff".encode("utf-8"))
    buffer.write((csv_text or "").encode("utf-8"))
    buffer.seek(0)
    return send_file(buffer, mimetype="text/csv", as_attachment=True, download_name=filename)


def _compliance_month_year_args():
    year_val = request.args.get("year")
    month_val = request.args.get("month")
    if not year_val or month_val is None:
        return None, None, jsonify({"success": False, "message": "year and month are required"}), 400
    try:
        year_int = int(year_val)
        month_num = _parse_month_to_num(month_val)
    except Exception:
        return None, None, jsonify({"success": False, "message": "Invalid month/year"}), 400
    return year_int, month_num, None, None


@Accounts.route("/compliance/pf-ecr", methods=["GET"])
@jwt_required()
def compliance_pf_ecr():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    year_int, month_num, err_resp, err_code = _compliance_month_year_args()
    if err_resp is not None:
        return err_resp, err_code

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    fmt = (request.args.get("format") or "csv").strip().lower()

    from .jobs import KIND_COMPLIANCE_PF_ECR, enqueue, want_async

    if want_async():
        job = enqueue(
            KIND_COMPLIANCE_PF_ECR,
            {
                "year": year_int,
                "month_num": month_num,
                "circle": circle,
                "emp_type": emp_type,
                "format": fmt,
            },
            tenant_id=get_current_tenant_id(),
            requested_by_admin_id=viewer.id,
        )
        return jsonify({
            "success": True,
            "async": True,
            "job_id": job.id,
            "job": {"id": job.id, "status": job.status, "kind": job.kind},
            "message": "PF ECR export queued. Poll /api/jobs/<id> then download when ready.",
        }), 202

    payload = build_pf_ecr_export(
        year=year_int,
        month_num=month_num,
        tenant_id=get_current_tenant_id(),
        circle=circle,
        emp_type=emp_type,
    )
    if fmt == "json":
        return jsonify({"success": True, **payload}), 200
    fname = f"pf-ecr-{calendar.month_name[month_num]}-{year_int}.csv".replace(" ", "-")
    return _compliance_csv_response(payload["csv"], fname)


@Accounts.route("/compliance/esic-statement", methods=["GET"])
@jwt_required()
def compliance_esic_statement():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    year_int, month_num, err_resp, err_code = _compliance_month_year_args()
    if err_resp is not None:
        return err_resp, err_code

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    fmt = (request.args.get("format") or "csv").strip().lower()

    payload = build_esic_statement(
        year=year_int,
        month_num=month_num,
        tenant_id=get_current_tenant_id(),
        circle=circle,
        emp_type=emp_type,
    )
    if fmt == "json":
        return jsonify({"success": True, **payload}), 200
    fname = f"esic-statement-{calendar.month_name[month_num]}-{year_int}.csv".replace(" ", "-")
    return _compliance_csv_response(payload["csv"], fname)


@Accounts.route("/compliance/pt-summary", methods=["GET"])
@jwt_required()
def compliance_pt_summary():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    year_int, month_num, err_resp, err_code = _compliance_month_year_args()
    if err_resp is not None:
        return err_resp, err_code

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    fmt = (request.args.get("format") or "json").strip().lower()

    payload = build_pt_summary(
        year=year_int,
        month_num=month_num,
        tenant_id=get_current_tenant_id(),
        circle=circle,
        emp_type=emp_type,
    )
    if fmt == "csv":
        fname = f"pt-summary-{calendar.month_name[month_num]}-{year_int}.csv".replace(" ", "-")
        return _compliance_csv_response(payload["csv"], fname)
    return jsonify({"success": True, **payload}), 200


@Accounts.route("/compliance/pt-remittance-calendar", methods=["GET"])
@jwt_required()
def compliance_pt_remittance_calendar():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    try:
        year_int = int(request.args.get("year") or date.today().year)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid year"}), 400

    return jsonify({"success": True, **get_pt_remittance_calendar(year_int)}), 200


@Accounts.route("/compliance/form-24q", methods=["GET"])
@jwt_required()
def compliance_form_24q():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    fy = (request.args.get("financial_year") or "").strip()
    if not fy:
        return jsonify({"success": False, "message": "financial_year is required (e.g. 2025-26)"}), 400
    try:
        quarter = int(request.args.get("quarter") or 0)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid quarter"}), 400
    if quarter not in (1, 2, 3, 4):
        return jsonify({"success": False, "message": "quarter must be 1..4"}), 400

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    fmt = (request.args.get("format") or "csv").strip().lower()

    try:
        payload = build_form_24q_export(
            financial_year=fy,
            quarter=quarter,
            tenant_id=get_current_tenant_id(),
            circle=circle,
            emp_type=emp_type,
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    if fmt == "json":
        return jsonify({"success": True, **payload}), 200
    fname = f"form-24q-{fy}-Q{quarter}.csv".replace(" ", "-")
    return _compliance_csv_response(payload["csv"], fname)


@Accounts.route("/compliance/bank-file", methods=["GET"])
@jwt_required()
def compliance_bank_file():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    year_int, month_num, err_resp, err_code = _compliance_month_year_args()
    if err_resp is not None:
        return err_resp, err_code

    circle = (request.args.get("circle") or "").strip() or None
    emp_type = (request.args.get("emp_type") or "").strip() or None
    fmt = (request.args.get("format") or "csv").strip().lower()

    payload = build_bank_payment_file(
        year=year_int,
        month_num=month_num,
        tenant_id=get_current_tenant_id(),
        circle=circle,
        emp_type=emp_type,
    )
    if fmt == "json":
        return jsonify({"success": True, **payload}), 200
    fname = f"bank-neft-{calendar.month_name[month_num]}-{year_int}.csv".replace(" ", "-")
    return _compliance_csv_response(payload["csv"], fname)


@Accounts.route("/payroll/loans", methods=["GET", "POST"])
@jwt_required()
def payroll_loans():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    if request.method == "GET":
        admin_id = request.args.get("admin_id", type=int)
        q = EmployeeSalaryLoan.query.filter(EmployeeSalaryLoan.admin_id.in_(tenant_admin_ids()))
        if admin_id:
            q = q.filter_by(admin_id=admin_id)
        rows = q.order_by(EmployeeSalaryLoan.id.desc()).limit(200).all()
        return jsonify({"success": True, "loans": [r.to_dict() for r in rows]}), 200

    data = request.get_json(silent=True) or {}
    try:
        admin_id = int(data.get("admin_id"))
        principal = float(data.get("principal_amount") or 0)
        emi = float(data.get("emi_monthly") or 0)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid loan parameters"}), 400
    if principal <= 0 or emi <= 0:
        return jsonify({"success": False, "message": "principal_amount and emi_monthly must be > 0"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    start_date = _parse_iso_date(data.get("start_date")) or date.today()
    row = EmployeeSalaryLoan(
        admin_id=admin_id,
        description=(data.get("description") or "").strip() or None,
        principal_amount=principal,
        emi_monthly=emi,
        balance_remaining=float(data.get("balance_remaining") if data.get("balance_remaining") is not None else principal),
        start_date=start_date,
        status="active",
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({"success": True, "loan": row.to_dict()}), 201


@Accounts.route("/payroll/loans/<int:loan_id>", methods=["PUT"])
@jwt_required()
def payroll_loan_update(loan_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    row = db.session.get(EmployeeSalaryLoan, loan_id)
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Loan not found"}), 404

    data = request.get_json(silent=True) or {}
    if "emi_monthly" in data:
        row.emi_monthly = float(data.get("emi_monthly") or 0)
    if "balance_remaining" in data:
        row.balance_remaining = float(data.get("balance_remaining") or 0)
    if "status" in data:
        row.status = (data.get("status") or "active").strip().lower()
    if "description" in data:
        row.description = (data.get("description") or "").strip() or None
    row.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "loan": row.to_dict()}), 200


@Accounts.route("/payroll/leave-encashment-preview", methods=["POST"])
@jwt_required()
def payroll_leave_encashment_preview():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    try:
        admin_id = int(data.get("admin_id"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "admin_id is required"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    preview = preview_leave_encashment(
        admin_id, include_cl=bool(data.get("include_cl"))
    )
    return jsonify({"success": True, "preview": preview}), 200


def _settlement_preview(data, admin_id, separation_date, last_working_day):
    def amount(key):
        value = float(data.get(key) or 0)
        if not math.isfinite(value) or value < 0:
            raise ValueError("Enter valid non-negative settlement amounts and days.")
        return value

    days = amount("pending_salary_days") if data.get("pending_salary_days") is not None else None
    if days is not None and days > last_working_day.day:
        raise ValueError("Pending salary days exceed the last working day.")
    return preview_fnf_settlement(
        admin_id, separation_date=separation_date, last_working_day=last_working_day,
        pending_salary_days=days, include_cl_encashment=data.get("include_cl_encashment") is True,
        notice_recovery_days=amount("notice_recovery_days"),
        other_deductions=amount("other_deductions"), other_earnings=amount("other_earnings"),
    )


@Accounts.route("/payroll/fnf-preview", methods=["POST"])
@jwt_required()
def payroll_fnf_preview():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    try:
        admin_id = int(data.get("admin_id"))
        separation_date = _parse_iso_date(data.get("separation_date"))
        last_working_day = _parse_iso_date(data.get("last_working_day"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid parameters"}), 400
    if not separation_date or not last_working_day:
        return jsonify({"success": False, "message": "separation_date and last_working_day are required"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    try:
        preview = _settlement_preview(data, admin_id, separation_date, last_working_day)
    except (TypeError, ValueError) as exc:
        return jsonify(success=False, message=str(exc)), 400
    return jsonify({"success": True, "preview": preview}), 200


@Accounts.route("/payroll/fnf-settlements", methods=["GET", "POST"])
@jwt_required()
def payroll_fnf_settlements():
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    if request.method == "GET":
        if request.args.get("queue") == "drafts":
            from .payroll_lifecycle_service import settlement_page
            return jsonify(settlement_page(request.args.get("page", 1, type=int), drafts_only=True)), 200
        admin_id = request.args.get("admin_id", type=int)
        if not admin_id:
            return jsonify({"success": False, "message": "admin_id is required"}), 400
        if not admin_id_in_tenant(admin_id):
            return jsonify({"success": False, "message": "Employee not found"}), 404
        return jsonify({
            "success": True,
            "settlements": list_fnf_settlements(admin_id),
        }), 200

    data = request.get_json(silent=True) or {}
    try:
        admin_id = int(data.get("admin_id"))
        separation_date = _parse_iso_date(data.get("separation_date"))
        last_working_day = _parse_iso_date(data.get("last_working_day"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Invalid parameters"}), 400
    if not separation_date or not last_working_day:
        return jsonify({"success": False, "message": "separation_date and last_working_day are required"}), 400
    if not admin_id_in_tenant(admin_id):
        return jsonify({"success": False, "message": "Employee not found"}), 404

    if viewer.id == admin_id:
        return jsonify(success=False, message="Another preparer must prepare your settlement."), 403
    tenant_admin_query().filter(Admin.id == admin_id).with_for_update().one()
    if FnfSettlement.query.filter_by(admin_id=admin_id, last_working_day=last_working_day).filter(
            FnfSettlement.status != "draft").with_for_update().first():
        return jsonify(success=False, message="A settlement for this last working day is already finalized."), 409
    try:
        snapshot = _settlement_preview(data, admin_id, separation_date, last_working_day)["settlement"]
    except (TypeError, ValueError) as exc:
        return jsonify(success=False, message=str(exc)), 400
    supplied = data.get("settlement", data.get("snapshot"))
    if supplied is not None and supplied != snapshot:
        return jsonify(success=False, message="Settlement figures changed. Refresh the preview before saving."), 409

    row = save_fnf_settlement(
        admin_id,
        separation_date=separation_date,
        last_working_day=last_working_day,
        snapshot=snapshot,
        note=data.get("note"),
        created_by_admin_id=viewer.id,
    )
    db.session.commit()
    return jsonify({"success": True, "settlement": row.to_dict()}), 201


@Accounts.route("/payroll/fnf-settlements/<int:settlement_id>", methods=["PATCH"])
@jwt_required()
def payroll_fnf_settlement_update(settlement_id):
    """Update F&F settlement status (draft → finalized → paid)."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json() or {}
    if data.get("status") != "finalized":
        return jsonify(success=False, message="Only Finance may record settlement payments."), 403
    target = db.session.query(FnfSettlement.admin_id).filter_by(id=settlement_id).first()
    if not target or not admin_id_in_tenant(target.admin_id):
        return jsonify(success=False, message="Settlement not found"), 404
    tenant_admin_query().filter(Admin.id == target.admin_id).with_for_update().one()
    row = FnfSettlement.query.filter_by(id=settlement_id).with_for_update().first()
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify(success=False, message="Settlement not found"), 404
    if row.admin_id == viewer.id:
        return jsonify(success=False, message="Another preparer must finalize your settlement."), 403
    from .finance_controls import record
    try:
        if FnfSettlement.query.filter_by(admin_id=row.admin_id, last_working_day=row.last_working_day).filter(
                FnfSettlement.id != row.id, FnfSettlement.status != "draft").with_for_update().first():
            raise ValueError("Another settlement for this exit was already finalized.")
        update_fnf_settlement_status(settlement_id, "finalized")
        # Preserve earlier previews for audit without leaving unpayable drafts in either queue.
        FnfSettlement.query.filter_by(admin_id=row.admin_id, last_working_day=row.last_working_day,
                                      status="draft").filter(FnfSettlement.id != row.id).update(
            {"status": "superseded"}, synchronize_session=False)
        record("settlement", row.id, "finalized", viewer.id)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        return jsonify(success=False, message=str(exc)), 409

    return jsonify({"success": True, "settlement": row.to_dict()}), 200


@Accounts.route("/payroll/fnf-settlements/<int:settlement_id>/pdf", methods=["GET"])
@jwt_required()
def payroll_fnf_settlement_pdf(settlement_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    settlement = db.session.get(FnfSettlement, settlement_id)
    if not settlement or not admin_id_in_tenant(settlement.admin_id):
        return jsonify({"success": False, "message": "Settlement not found"}), 404
    try:
        from .fnf_settlement_pdf_service import generate_fnf_settlement_pdf

        pdf_buffer = generate_fnf_settlement_pdf(settlement_id)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 404
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"fnf-settlement-{settlement_id}.pdf",
    )


@Accounts.route("/pending-salary-revisions", methods=["GET"])
@jwt_required()
def list_pending_salary_revisions():
    """Queue of post-probation CTC reviews for Accounts."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    from .models.salary_revision_request import SalaryRevisionRequest

    status = (request.args.get("status") or "pending").strip().lower()
    q = SalaryRevisionRequest.query.filter(
        SalaryRevisionRequest.admin_id.in_(tenant_admin_ids())
    ).order_by(SalaryRevisionRequest.created_at.desc())
    if status == "pending":
        # Increment proposals wait for HR stamp; probation revisions go straight here.
        q = q.filter(
            SalaryRevisionRequest.status == "pending",
            or_(
                SalaryRevisionRequest.revision_type != "increment",
                SalaryRevisionRequest.hr_approved_at.isnot(None),
            ),
        )
    elif status != "all":
        q = q.filter(SalaryRevisionRequest.status == status)
    rows = q.limit(200).all()
    return jsonify({
        "success": True,
        "requests": [r.to_dict() for r in rows],
        "count": len(rows),
    }), 200


@Accounts.route("/pending-salary-revisions/<int:req_id>", methods=["PATCH"])
@jwt_required()
def update_salary_revision_request(req_id):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    if not _accounts_can_access_any_profile(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    from .models.salary_revision_request import SalaryRevisionRequest
    from .datetime_utils import utc_now

    row = db.session.get(SalaryRevisionRequest, req_id)
    if not row or not admin_id_in_tenant(row.admin_id):
        return jsonify({"success": False, "message": "Request not found"}), 404

    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip().lower()
    if new_status not in ("pending", "completed", "dismissed"):
        return jsonify({"success": False, "message": "status must be pending, completed, or dismissed"}), 400
    row.status = new_status
    if new_status in ("completed", "dismissed"):
        row.completed_at = utc_now()
        row.completed_by_admin_id = viewer.id
    if "notes" in data:
        row.notes = (data.get("notes") or "").strip() or row.notes
    db.session.commit()
    return jsonify({"success": True, "request": row.to_dict()}), 200


@Accounts.route("/payroll/openings", methods=["GET", "POST"])
@jwt_required()
def payroll_openings():
    from .opening_service import opening_queue
    return opening_queue(finance=False)
