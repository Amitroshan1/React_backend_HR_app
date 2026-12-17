"""Employee tax declaration — schema, CRUD, documents, HR review."""
from __future__ import annotations

import math
import re
import copy
from flask import abort, has_request_context
import json
import os
import uuid
from datetime import date
from pathlib import Path

from flask import current_app, jsonify, request
from flask_jwt_extended import get_jwt, jwt_required
from werkzeug.utils import secure_filename

from . import db
from .commands.tds_logic import financial_year_for_date, load_tax_rules, normalize_regime
from .datetime_utils import isoformat_api, utc_now
from .models.Admin_models import Admin
from .tenant_context import (
    admin_id_in_tenant,
    current_admin,
    tenant_admin_ids,
    tenant_id_for_admin,
)
from .models.ctc_breakup import CTCBreakup
from .models.emp_detail_models import Employee
from .models.employee_accounts import EmployeeAccounts
from .models.employee_tax_declaration import (
    EmployeeTaxDeclaration,
    TaxDeclarationApprovalHistory,
    TaxDeclarationDocument,
    TaxDeclarationItem,
)
from .plan_features import has_feature, plan_forbidden_response
from . import tds_settings as tds_cfg

_FORMS_DIR = Path(__file__).resolve().parent / "data" / "tax_declaration_forms"
_BLOCKED_DOC_EXT = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".msi", ".scr", ".ps1", ".vbs", ".wsf",
    ".js", ".jar", ".sh", ".bash", ".php", ".py", ".rb", ".pl", ".cgi",
    ".html", ".htm", ".svg", ".dll", ".so", ".apk", ".app", ".deb", ".rpm",
})
_MAX_DOC_BYTES = 5 * 1024 * 1024
_SECTION_80C_CODES = frozenset({
    "PPF", "ELSS", "LIC", "NSC", "SSY", "FD", "TUITION", "HOME_LOAN_PRINCIPAL", "80C_OTHER",
})


def _validate_upload_filename(filename: str) -> str | None:
    ext = os.path.splitext(filename)[1].lower()
    if not ext:
        return "File must have an extension (e.g. .pdf, .docx, .jpg)"
    if ext in _BLOCKED_DOC_EXT:
        return f"File type {ext} is not allowed"
    return None


def parse_amount(val):
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _problem(message, status=400):
    if has_request_context():
        response = jsonify(success=False, message=message)
        response.status_code = status
        abort(response)
    raise ValueError(message)


def normalize_financial_year(value):
    """Canonical key for all writes. Accept existing display values at the boundary."""
    raw = str(value or financial_year_for_date()).strip()
    match = re.fullmatch(r"(\d{4})(?:\s*[-/]?\s*(\d{2}|\d{4}))?", raw)
    if not match:
        _problem("Select a valid financial year.")
    start = int(match[1])
    if not 1900 <= start <= 9998 or match[2] not in (None, str(start+1), str(start+1)[-2:]):
        _problem("The financial year must span consecutive years.")
    return f"{start}-{str(start+1)[-2:]}"


def year_keys(value):
    fy = normalize_financial_year(value)
    return fy, f"{fy[:4]}-{int(fy[:4])+1}"


def _fy_file_key(financial_year: str) -> str:
    fy = normalize_financial_year(financial_year)
    parts = fy.split("-")
    if len(parts) == 2 and len(parts[1]) == 4:
        return f"{parts[0]}-{parts[1][-2:]}"
    return fy


def load_form_schema(financial_year: str | None = None) -> dict:
    fy_key = _fy_file_key(financial_year or financial_year_for_date())
    path = _FORMS_DIR / f"{fy_key}.json"
    if not path.is_file():
        candidates = sorted(_FORMS_DIR.glob("*.json"), reverse=True)
        if not candidates:
            return {}
        path = candidates[0]
    with open(path, encoding="utf-8") as fh:
        schema = json.load(fh)
    for section in schema["sections"]:
        for item in section["items"]:
            if item["code"] in ("EMPLOYER_NPS", "OTHER_ELIGIBLE") or (section["id"], item["code"]) == ("OTHER_DED", "OTHER"):
                item["readonly"] = True
            if section["id"] == "PREV_EMPLOYER" and item["code"] == "GROSS_INCOME":
                item.update(proof_required=True, document_type="other",
                            label="Previous salary income before standard deduction (attach salary and TDS statement)")
    for i, section in enumerate(schema["sections"]):
        if section["id"] != "HRA":
            continue
        section["items"] = [d for d in section["items"] if d["code"] != "IS_METRO"] + [
            {"type": "text", "code": "RENT_FROM", "label": "First month (defaults to April)"},
            {"type": "text", "code": "RENT_TO", "label": "Last month (defaults to March)"},
        ]
        for number in range(2, 13):
            extra = copy.deepcopy(section)
            extra.update(id=f"HRA_{number}", title=f"Rent period {number}", rent_period=number)
            schema["sections"].insert(i + number - 1, extra)
        break
    return schema


def enrich_schema_with_caps(schema: dict, rules: dict) -> dict:
    """Attach resolved cap amounts from tax rules onto schema sections/items."""
    if not schema:
        return {}
    enriched = copy.deepcopy(schema)
    for sec in enriched.get("sections") or []:
        sec_key = sec.get("cap_key")
        if sec_key and sec_key in rules:
            sec["cap_amount"] = float(rules.get(sec_key) or 0)
        for item in sec.get("items") or []:
            item_key = item.get("cap_key")
            if item.get("cap_scope") == "item" and item_key and item_key in rules:
                item["cap_amount"] = float(rules.get(item_key) or 0)
            elif item.get("cap_scope") == "section" and sec_key and sec_key in rules:
                item["cap_amount"] = float(rules.get(sec_key) or 0)
                item["cap_shared"] = True
    return enriched


def _section_amount_total(
    sec: dict,
    item_map: dict,
    *,
    epf_annual: float = 0,
) -> float:
    total = 0.0
    section_id = (sec.get("id") or "").upper()
    for item_def in sec.get("items") or []:
        if item_def.get("type") != "amount":
            continue
        code = (item_def.get("code") or "").upper()
        if code == "EPF":
            total += epf_annual
        else:
            total += _amount_from_items(item_map, section_id, code)
    return total


def validate_declaration_caps(
    *,
    items_payload: list | None,
    schema: dict,
    rules: dict,
    regime_norm: str,
    epf_annual: float = 0,
    documents: list | None = None,
    submit: bool = False,
) -> list[str]:
    """Return list of validation error messages (empty if valid)."""
    if regime_norm != "old":
        return []

    errors: list[str] = []
    item_map = _item_map(items_payload)
    doc_links = {
        (
            (d.get("section_code") or "").upper(),
            (d.get("item_code") or "").upper(),
        )
        for d in (documents or [])
        if d.get("section_code") and d.get("item_code")
    }

    for sec in schema.get("sections") or []:
        if sec.get("visible_when", {}).get("regime") != "old":
            continue
        section_id = (sec.get("id") or "").upper()
        sec_cap_key = sec.get("cap_key")
        if sec_cap_key:
            cap = float(rules.get(sec_cap_key) or 0)
            if cap > 0:
                total = _section_amount_total(sec, item_map, epf_annual=epf_annual)
                if total > max(cap, epf_annual if section_id == "80C" else 0) + 0.01:
                    errors.append(
                        f"{sec.get('title', section_id)}: total ₹{total:,.0f} exceeds maximum ₹{cap:,.0f}"
                    )

        for item_def in sec.get("items") or []:
            if item_def.get("type") != "amount":
                continue
            code = (item_def.get("code") or "").upper()
            if item_def.get("readonly"):
                continue

            amount = _amount_from_items(item_map, section_id, code)
            if code == "EPF":
                amount = epf_annual
            if amount <= 0:
                continue

            if item_def.get("cap_scope") == "section" and sec_cap_key:
                cap = float(rules.get(sec_cap_key) or 0)
                if cap > 0:
                    others = 0.0
                    for other_def in sec.get("items") or []:
                        if other_def.get("type") != "amount":
                            continue
                        other_code = (other_def.get("code") or "").upper()
                        if other_code == code:
                            continue
                        if other_code == "EPF":
                            others += epf_annual
                        else:
                            others += _amount_from_items(item_map, section_id, other_code)
                    max_allowed = cap - others
                    if amount > max_allowed + 0.01:
                        errors.append(
                            f"{item_def.get('label', code)}: ₹{amount:,.0f} exceeds "
                            f"remaining section limit of ₹{max(0, max_allowed):,.0f}"
                        )

            if item_def.get("cap_scope") == "item" and item_def.get("cap_key"):
                cap = float(rules.get(item_def["cap_key"]) or 0)
                if cap > 0 and amount > cap + 0.01:
                    errors.append(
                        f"{item_def.get('label', code)}: ₹{amount:,.0f} exceeds maximum ₹{cap:,.0f}"
                    )

            if submit and item_def.get("proof_required"):
                if (section_id, code) not in doc_links:
                    errors.append(
                        f"{item_def.get('label', code)}: supporting document is required"
                    )

    return errors


def _fy_display(financial_year: str) -> str:
    """Normalize any FY string to YYYY-YYYY for the frontend."""
    normalized = normalize_financial_year(financial_year)
    parts = normalized.split("-")
    if len(parts) != 2 or not parts[0].isdigit():
        return normalized
    start = int(parts[0])
    end_part = parts[1]
    if len(end_part) == 2:
        end = start + 1
    elif end_part.isdigit():
        end = int(end_part)
    else:
        return normalized
    return f"{start}-{end}"


def _fy_start_year_from_date(d: date | None = None) -> int:
    d = d or date.today()
    return d.year if d.month >= 4 else d.year - 1


def _financial_years_from_schemas() -> set[str]:
    years: set[str] = set()
    for path in _FORMS_DIR.glob("*.json"):
        stem = path.stem
        if "-" not in stem:
            continue
        left, right = stem.split("-", 1)
        if not left.isdigit():
            continue
        start = int(left)
        if len(right) == 2 and right.isdigit():
            years.add(f"{start}-{start + 1}")
        elif len(right) == 4 and right.isdigit():
            years.add(f"{start}-{int(right)}")
    return years


def _build_financial_year_list(
    *,
    years_back: int = 10,
    years_forward: int = 0,
    extra_years: set[str] | None = None,
) -> list[str]:
    start = _fy_start_year_from_date()
    years: set[str] = set(extra_years or set())
    years |= _financial_years_from_schemas()

    for offset in range(-years_forward, years_back + 1):
        y = start - offset
        years.add(f"{y}-{y + 1}")

    # A stored year that is not "2024-2025" must not crash the dropdown.
    years = {fy for fy in years if fy[:4].isdigit() and "-" in fy and fy.split("-", 1)[0].isdigit()}
    return sorted(years, key=lambda fy: int(fy.split("-", 1)[0]), reverse=True)


@jwt_required()
def list_tax_declaration_financial_years():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    years_back = max(1, min(int(request.args.get("years_back", 10) or 10), 30))
    years_forward = max(0, min(int(request.args.get("years_forward", 0) or 0), 2))

    extra: set[str] = set()
    if _accounts_reviewer(viewer):
        rows = (
            db.session.query(EmployeeTaxDeclaration.financial_year)
            .filter(EmployeeTaxDeclaration.admin_id.in_(tenant_admin_ids()))
            .distinct()
            .all()
        )
        for (fy,) in rows:
            if fy:
                extra.add(_fy_display(fy))
    else:
        rows = EmployeeTaxDeclaration.query.filter_by(admin_id=viewer.id).all()
        for row in rows:
            if row.financial_year:
                extra.add(_fy_display(row.financial_year))

    financial_years = _build_financial_year_list(
        years_back=years_back,
        years_forward=years_forward,
        extra_years=extra,
    )
    current = _fy_display(financial_year_for_date())

    return jsonify({
        "success": True,
        "current_financial_year": current,
        "financial_years": financial_years,
        "years_back": years_back,
    }), 200


def _declaration_in_tenant_or_404(decl_id: int) -> EmployeeTaxDeclaration:
    from werkzeug.exceptions import NotFound

    q = EmployeeTaxDeclaration.query.filter_by(id=decl_id)
    row = q.first()
    if not row or not admin_id_in_tenant(row.admin_id):
        raise NotFound()
    if request.method != "GET":
        row = tax_declaration_for_admin(row.admin_id, row.financial_year, lock=True)
    return row


def tax_declaration_for_admin(admin_id, financial_year, *, lock=False):
    if lock:
        # Serialize first drafts and proof uploads even before a declaration row exists.
        db.session.query(Admin.id).filter(Admin.id == admin_id).with_for_update().first()
    q = EmployeeTaxDeclaration.query.filter_by(admin_id=admin_id).filter(
        EmployeeTaxDeclaration.financial_year.in_(year_keys(financial_year)))
    if lock:
        q = q.populate_existing().with_for_update()
    rows = q.limit(2).all()
    if len(rows) > 1:
        _problem("Duplicate declarations for this employee and year. Finance must reconcile both records before proceeding.", 409)
    return rows[0] if rows else None


def _archived_document_ids(row):
    return {doc_id for event in row.approval_history.filter_by(action="amend_unlock")
            for doc_id in (event.approved_snapshot or {}).get("documents", [])}


def _declaration_payload(row):
    result = row.to_dict(include_items=True, include_documents=True)
    archived = _archived_document_ids(row)
    result["documents"] = [doc for doc in result["documents"] if doc["id"] not in archived]
    result["payroll_basis"] = _payroll_label(row)
    return result


def _payroll_label(row):
    if row.status == "approved":
        return "Final proof approved" if _use_final_amounts_for_row(row) else "Provisional approval"
    if prior_approval(row):
        return "Previous approval active"
    return "No approved claims"


def prior_approval(row):
    if not row or row.status == "approved":
        return None
    event = row.approval_history.filter_by(action="amend_unlock").order_by(
        None).order_by(TaxDeclarationApprovalHistory.id.desc()).first()
    return event.approved_snapshot if event else None


def _approval_snapshot(row):
    return {
        "inputs": declaration_tds_inputs_for_row(row, rules=load_tax_rules(row.financial_year, normalize_regime(row.tax_regime))),
        "tax_regime": row.tax_regime,
        "basis": _tds_basis_from_row(row),
        "items": [item.to_dict() for item in row.items.all()],
        "documents": [doc.id for doc in row.documents.all()],
        "reviewed_at": isoformat_api(row.reviewed_at),
    }


def _commit_with_payroll(row):
    from .payroll_tds_service import recalculate_payroll_tds_for_financial_year
    try:
        db.session.flush()
        count = recalculate_payroll_tds_for_financial_year(row.admin_id, row.financial_year)
        db.session.commit()
        return count
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Tax approval and payroll update rolled back")
        _problem("Payroll recalculation failed. No changes were saved. Review payroll and retry.", 409)


def _notify_declaration_tds_impact(admin: Admin, financial_year: str, status: str) -> None:
    """Email employee that payroll TDS was recalculated (best-effort)."""
    try:
        from datetime import date as date_cls

        from .email import send_tax_declaration_tds_updated_email
        from . import payroll_tds_service as payroll_tds

        today = date_cls.today()
        if normalize_financial_year(financial_year) != financial_year_for_date(today):
            return
        tds_result = payroll_tds.compute_monthly_tds_for_payroll(
            admin.id, today.year, today.month
        )
        send_tax_declaration_tds_updated_email(
            admin,
            financial_year,
            status=status,
            monthly_tds=tds_result.get("monthly_tds"),
        )
    except Exception as exc:
        current_app.logger.warning(
            "Tax declaration TDS notification skipped for admin %s: %s",
            getattr(admin, "id", None),
            exc,
        )


def _sync_regime_to_profile(admin_id: int, tax_regime: str | None) -> None:
    """Keep EmployeeAccounts tax regime aligned with submitted/approved declaration."""
    regime = (tax_regime or "").strip()
    if not regime:
        return
    acct = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    if not acct:
        acct = EmployeeAccounts(admin_id=admin_id)
        db.session.add(acct)
    acct.tax_regime = regime


def _declaration_status_label(status: str | None) -> str:
    labels = {
        "approved": "Approved tax declaration",
        "submitted": "Submitted tax declaration (waiting on Accounts)",
        "verified": "Verified by Accounts (waiting on Finance)",
        "returned_to_accounts": "Finance returned this file to Accounts",
        "returned_to_employee": "Returned — update and resubmit",
        "draft": "Draft tax declaration (not submitted)",
        "rejected": "Rejected tax declaration — update and resubmit",
    }
    return labels.get((status or "").lower(), status or "Unknown")


def resolved_tds_inputs_for_projection(
    admin_id: int,
    financial_year: str,
    profile: dict | None,
    request_data: dict | None = None,
    *,
    use_declaration: bool = True,
) -> dict:
    """
    Merge tax declaration rollup with profile / request overrides for TDS projection.
    When use_declaration is True, declaration values take precedence over empty request fields.
    """
    request_data = request_data or {}
    profile = profile or {}

    def _parse_override(key: str, default=0):
        if key not in request_data:
            return default
        val = request_data.get(key)
        if val is None or val == "":
            return default
        try:
            return float(val)
        except (TypeError, ValueError):
            return default

    def _parse_bool_override(key: str, default: bool = False) -> bool:
        if key not in request_data:
            return default
        return bool(request_data.get(key))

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
        "section_80g_pct": 50.0,
        "parents_senior": False,
        "other_deductions": 0.0,
        "other_income": 0.0,
        "new_regime_deductions": 0.0,
    }
    declaration_source = {
        "found": False,
        "status": None,
        "declaration_id": None,
        "label": "No tax declaration found for this financial year.",
        "payroll_ready": False,
        "tds_basis": None,
        "submitted_at": None,
        "financial_year": normalize_financial_year(financial_year),
    }

    row = None
    profile_row = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    if use_declaration:
        row = tax_declaration_for_admin(admin_id, financial_year)
        if row:
            regime_for_rules = normalize_regime(row.tax_regime or inputs["tax_regime"])
            try:
                rules = load_tax_rules(financial_year, regime_for_rules)
            except ValueError:
                rules = {}
            ctc = _ctc_hints(admin_id, financial_year)
            decl_inputs = declaration_tds_inputs_for_row(
                row,
                monthly_epf=float(ctc.get("monthly_epf") or 0),
                rules=rules,
            )
            inputs.update(decl_inputs)
            inputs["tax_regime"] = row.tax_regime or inputs["tax_regime"]
            status = (row.status or "draft").lower()
            declaration_source = {
                "found": True,
                "status": status,
                "declaration_id": row.id,
                "label": _declaration_status_label(status),
                "payroll_ready": status == "approved",
                "tds_basis": _tds_basis_from_row(row),
                "declaration_phase": getattr(row, "declaration_phase", None) or "provisional",
                "final_proof_status": getattr(row, "final_proof_status", None),
                "submitted_at": isoformat_api(row.submitted_at),
                "financial_year": row.financial_year,
            }

    if not use_declaration or request_data.get("override_declaration"):
        if request_data.get("tax_regime"):
            inputs["tax_regime"] = request_data.get("tax_regime")
        if "rent_paid_annual" in request_data:
            inputs["rent_paid_annual"] = _parse_override("rent_paid_annual", inputs["rent_paid_annual"])
            inputs.pop("rent_periods", None)
        if "is_metro" in request_data:
            inputs["is_metro"] = _parse_bool_override("is_metro", inputs["is_metro"])
        if "section_80c_extra" in request_data:
            inputs["section_80c_extra"] = _parse_override("section_80c_extra", inputs["section_80c_extra"])
        if "section_80d" in request_data:
            inputs["section_80d"] = _parse_override("section_80d", inputs["section_80d"])
        if "previous_employer_taxable" in request_data:
            inputs["previous_employer_taxable"] = _parse_override(
                "previous_employer_taxable", inputs["previous_employer_taxable"]
            )
        if "previous_employer_tds" in request_data:
            inputs["previous_employer_tds"] = _parse_override(
                "previous_employer_tds", inputs["previous_employer_tds"]
            )

    from . import tax_regime_service as regime_svc
    regime_info = regime_svc.effective_tax_regime(profile_row, declaration=row, financial_year=financial_year)
    if regime_info.get("tax_regime") and not (use_declaration and row) and not request_data.get("tax_regime"):
        inputs["tax_regime"] = regime_info["tax_regime"]

    return {
        **inputs,
        "declaration_source": declaration_source,
        "tax_regime_source": regime_info,
        "regime_norm": normalize_regime(inputs.get("tax_regime")),
    }


def _payslip_feature_required():
    if not has_feature("dashboard_payslip"):
        return plan_forbidden_response("dashboard_payslip")
    return None


def _emp_norm(admin) -> str:
    emp = (getattr(admin, "emp_type", None) or "").strip().lower().replace("-", " ")
    return " ".join(emp.split())


_REVIEW_ACTION_ALIASES = {
    "return": "return_employee",
    "return_to_employee": "return_employee",
    "returned_to_employee": "return_employee",
    "return_proof": "return_employee",
    "return_proof_to_employee": "return_employee",
    "reject": "return_employee",
    "rejected": "return_employee",
    "reject_proof": "return_employee",
    "reject_final": "return_employee",
    "reject_final_proof": "return_employee",
    "verify_and_send": "verify",
    "send_to_finance": "verify",
    "send_finance": "verify",
}


def _review_request_payload() -> dict:
    data = request.get_json(silent=True, force=True)
    if not isinstance(data, dict):
        data = {}
    if not data.get("action") and request.form:
        data = {**data, **{key: request.form.get(key) for key in request.form}}
    if not data.get("action"):
        raw = (request.get_data(cache=True, as_text=True) or "").strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                data = {**data, **parsed}
    return data


def _normalize_review_action(raw) -> str:
    action = "_".join(str(raw or "").strip().lower().replace("-", "_").split())
    return _REVIEW_ACTION_ALIASES.get(action, action)


def _is_org_admin_viewer(admin) -> bool:
    from .module_access import has_delegated_company_admin
    from .plan_features import is_org_admin

    return has_delegated_company_admin(admin) or is_org_admin({"emp_type": getattr(admin, "emp_type", None)})


def _is_accounts_actor(admin) -> bool:
    from .module_access import native_action_allowed

    emp = _emp_norm(admin)
    return (emp in ("account", "accounts", "accountant") and native_action_allowed("account")) or _is_org_admin_viewer(admin)


def _is_finance_actor(admin) -> bool:
    from .plan_features import is_finance_department
    from .module_access import native_action_allowed

    return (is_finance_department(_emp_norm(admin)) and native_action_allowed("finance")) or _is_org_admin_viewer(admin)


def _accounts_reviewer(admin) -> bool:
    """View tax review queues: Accounts, Finance, HR, org Admin."""
    from flask import has_request_context
    from .module_access import is_read_request, native_action_allowed, operation_allowed, override_mode

    emp = _emp_norm(admin)
    if emp == "admin" or (emp in ("hr", "human resource", "human resources") and native_action_allowed("hr")):
        return True
    if has_request_context() and is_read_request() and any(
        override_mode(module) in {"view", "manage"} and operation_allowed(module)
        for module in ("account", "finance", "hr")
    ):
        return True
    return _is_accounts_actor(admin) or _is_finance_actor(admin)


def _tax_capabilities(admin, row=None) -> dict:
    own = bool(row and admin and row.admin_id == admin.id)
    accounts = _is_accounts_actor(admin) and not own
    finance = _is_finance_actor(admin) and not own
    status = (getattr(row, "status", None) or "").lower() if row else ""
    fps = (getattr(row, "final_proof_status", None) or "").lower() if row else ""
    if finance and row and (status == "verified" or fps == "verified"):
        actions = ("verify_final_proof", "resubmit_final_proof") if fps == "verified" else ("verify", "resubmit_finance")
        verifier = row.approval_history.filter(
            TaxDeclarationApprovalHistory.action.in_(actions)
        ).order_by(None).order_by(TaxDeclarationApprovalHistory.id.desc()).first()
        if (verifier.actor_admin_id if verifier else row.reviewed_by_admin_id) == admin.id:
            finance = False
    return {
        "can_view": _accounts_reviewer(admin),
        "can_verify": accounts and status == "submitted",
        "can_return_employee": accounts and status in ("submitted", "returned_to_accounts"),
        "can_resubmit_finance": accounts and status == "returned_to_accounts",
        "can_approve": finance and status == "verified",
        "can_return_accounts": finance and status == "verified",
        "can_verify_final_proof": accounts and status == "approved" and fps == "submitted",
        "can_return_final_employee": accounts and status == "approved" and fps in ("submitted", "returned", "verified"),
        "can_resubmit_final_proof": accounts and status == "approved" and fps == "returned",
        "can_approve_final_proof": finance and status == "approved" and fps == "verified",
        "can_return_final_accounts": finance and status == "approved" and fps == "verified",
        "can_amend_unlock": (accounts or finance)
            and status == "approved"
            and fps in ("", "draft", "rejected", "approved"),
        "is_accounts": _is_accounts_actor(admin),
        "is_finance": _is_finance_actor(admin),
    }


def _latest_history_comment(row, actions):
    wanted = {str(a).lower() for a in actions}
    for entry in row.approval_history.order_by(None).order_by(TaxDeclarationApprovalHistory.id.desc()):
        if (entry.action or "").lower() in wanted and (entry.comment or "").strip():
            return entry.comment.strip()
    return None


def _require_employee_sensitive(viewer):
    if _accounts_reviewer(viewer):
        return None
    from .sensitive_data_auth import require_sensitive_for_employee
    return require_sensitive_for_employee(viewer, viewer.id)


def _employee_info(admin: Admin) -> dict:
    emp = Employee.query.filter_by(admin_id=admin.id).first()
    acct = EmployeeAccounts.query.filter_by(admin_id=admin.id).first()
    return {
        "employee_id": admin.emp_id or "",
        "employee_name": (emp.name if emp else None) or admin.first_name or admin.email,
        "department": admin.emp_type or "",
        "designation": (emp.designation if emp else None) or (acct.designation if acct else "") or "",
        "pan": (acct.pan if acct else None) or "",
        "tax_regime": (acct.tax_regime if acct else None) or "",
    }


def _ctc_money(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _ctc_hints(admin_id: int, financial_year=None) -> dict:
    ctc = (
        CTCBreakup.query.filter_by(admin_id=admin_id)
        .order_by(CTCBreakup.id.desc())
        .first()
    )
    if not ctc:
        return {"has_ctc": False}
    from .payroll_tax_basis import annual_basis
    employee = db.session.get(Admin, admin_id)
    profile = EmployeeAccounts.query.filter_by(admin_id=admin_id).first()
    joining = getattr(profile, "date_of_joining", None) or getattr(employee, "doj", None)
    basis = annual_basis(admin_id, normalize_financial_year(financial_year), date.today(), joining=joining)
    monthly_epf = _ctc_money(ctc.epf)
    monthly_gross = _ctc_money(ctc.gross_salary)
    monthly_basic = _ctc_money(ctc.basic_salary)
    annual = _ctc_money(ctc.annual_ctc) or _ctc_money(ctc.annual_ctc_computed)
    try:
        total_annual = float(ctc.total_ctc_annual() or 0)
    except (TypeError, ValueError):
        total_annual = 0.0
    has_ctc = any(v > 0 for v in (monthly_gross, monthly_basic, annual, total_annual, monthly_epf))
    return {
        "epf_annual": basis["epf"],
        "epf_paid": basis["epf_paid"],
        "nps_annual": basis["employer_nps"],
        "gross_annual": basis["gross"],
        "missing_months": basis["missing"],
        "monthly_epf": monthly_epf,
        "monthly_hra": _ctc_money(ctc.hra),
        "monthly_basic": monthly_basic,
        "monthly_gross": monthly_gross,
        "has_ctc": has_ctc,
    }


def _rent_periods(item_map, year, *, validate=False):
    """Each occupied month belongs to at most one rent line in this tax year."""
    start = int(normalize_financial_year(year)[:4])
    months = [f"{start + (i + 3) // 12}-{(i + 3) % 12 + 1:02d}" for i in range(12)]
    cities = {"mumbai", "kolkata", "delhi", "new delhi", "chennai"}
    if start >= 2026:
        cities.update({"hyderabad", "pune", "ahmedabad", "bengaluru", "bangalore"})
    rent = {}
    for index in range(1, 13):
        section = "HRA" if index == 1 else f"HRA_{index}"
        amount = _amount_from_items(item_map, section, "RENT_MONTHLY")
        if amount <= 0:
            continue

        def field(code):
            return (item_map.get((section, code), {}).get("text_value") or "").strip()

        city = field("CITY").casefold()
        if validate and (not city or not field("LANDLORD_NAME")):
            _problem("Enter the city and landlord for each rent period.")
        first = field("RENT_FROM") or months[0]
        last = field("RENT_TO") or months[-1]
        if first not in months or last not in months or last < first:
            _problem("Choose a valid rent period within the selected tax year.")
        for month in months[months.index(first):months.index(last)+1]:
            if month in rent:
                _problem("Rent periods overlap. Use one rent entry per month.")
            rent[month] = {"amount": amount, "metro": city in cities if city else
                           _bool_from_items(item_map, section, "IS_METRO")}
    return rent


def _item_map(items_payload: list | None) -> dict:
    out = {}
    for raw in items_payload or []:
        section = (raw.get("section_code") or "").strip().upper()
        code = (raw.get("item_code") or "").strip().upper()
        if section and code:
            out[(section, code)] = raw
    return out


def _amount_from_items(item_map: dict, section: str, code: str) -> float:
    raw = item_map.get((section.upper(), code.upper())) or {}
    return parse_amount(raw.get("amount")) or 0.0


def _bool_from_items(item_map: dict, section: str, code: str) -> bool:
    raw = item_map.get((section.upper(), code.upper())) or {}
    if raw.get("value") is not None:
        return bool(raw.get("value"))
    tv = (raw.get("text_value") or "").strip().lower()
    return tv in ("true", "1", "yes")


def rollup_items_to_tds_inputs(
    items_payload: list | None,
    monthly_epf: float = 0,
    rules: dict | None = None,
) -> dict:
    """Map declaration line items to all TDS projection inputs."""
    rules = rules or {}
    item_map = _item_map(items_payload)
    manual_80c = sum(_amount_from_items(item_map, "80C", c) for c in _SECTION_80C_CODES)
    rent_monthly = _amount_from_items(item_map, "HRA", "RENT_MONTHLY")
    section_80d_self = _amount_from_items(item_map, "80D", "SELF_HEALTH")
    section_80d_parents = _amount_from_items(item_map, "80D", "PARENTS_HEALTH")

    section_80tta = _amount_from_items(item_map, "OTHER_DED", "80TTA")
    section_80ttb = _amount_from_items(item_map, "OTHER_DED", "80TTB")
    if rules:
        section_80tta = min(section_80tta, float(rules.get("section_80tta_cap", 10000)))
        section_80ttb = min(section_80ttb, float(rules.get("section_80ttb_cap", 50000)))

    other_deductions = (
        section_80tta
        + section_80ttb
        + _amount_from_items(item_map, "OTHER_DED", "80U")
        + _amount_from_items(item_map, "OTHER_DED", "80DD")
    )

    section_80ccd1b = _amount_from_items(item_map, "80CCD1B", "NPS_ADDITIONAL")
    if rules:
        section_80ccd1b = min(section_80ccd1b, float(rules.get("section_80ccd1b_cap", 50000)))

    section_24_interest = _amount_from_items(item_map, "SEC24", "HOME_LOAN_INTEREST")
    if rules:
        section_24_interest = min(section_24_interest, float(rules.get("section_24_cap", 200000)))

    lta_exemption = _amount_from_items(item_map, "LTA", "LTA_CLAIMED")
    lta_cap = float(rules.get("section_lta_cap", 0) or 0)
    if lta_cap > 0:
        lta_exemption = min(lta_exemption, lta_cap)

    section_80g = _amount_from_items(item_map, "80G", "DONATION_AMOUNT")
    section_80g_pct = _amount_from_items(item_map, "80G", "DEDUCTION_PCT") or 50
    if section_80g_pct not in (50, 50.0, 100, 100.0):
        section_80g_pct = 100.0 if section_80g_pct >= 75 else 50.0
    parents_senior = _bool_from_items(item_map, "80D", "PARENTS_SENIOR")
    other_income = sum(
        _amount_from_items(item_map, "OTHER_INCOME", c)
        for c in ("BANK_INTEREST", "FD_INTEREST", "RENTAL_INCOME", "OTHER_INCOME")
    )
    new_regime_deductions = 0.0  # derived from approved compensation

    return {
        "rent_paid_annual": rent_monthly * 12,
        "is_metro": _bool_from_items(item_map, "HRA", "IS_METRO"),
        "section_80c_extra": manual_80c,
        "section_80d": section_80d_self + section_80d_parents,
        "section_80d_self": section_80d_self,
        "section_80d_parents": section_80d_parents,
        "previous_employer_taxable": _amount_from_items(item_map, "PREV_EMPLOYER", "GROSS_INCOME"),
        "previous_employer_tds": _amount_from_items(item_map, "PREV_EMPLOYER", "TAX_DEDUCTED"),
        "section_80ccd1b": section_80ccd1b,
        "section_24_interest": section_24_interest,
        "lta_exemption": lta_exemption,
        "section_80e": _amount_from_items(item_map, "80E", "EDU_LOAN_INTEREST"),
        "section_80g": section_80g,
        "section_80g_pct": section_80g_pct,
        "parents_senior": parents_senior,
        "other_deductions": other_deductions,
        "other_income": other_income,
        "new_regime_deductions": new_regime_deductions,
        "epf_annual": monthly_epf * 12,
    }


def rollup_items_to_legacy(items_payload: list | None, monthly_epf: float = 0) -> dict:
    full = rollup_items_to_tds_inputs(items_payload, monthly_epf=monthly_epf)
    return {
        "rent_paid_annual": full["rent_paid_annual"],
        "is_metro": full["is_metro"],
        "section_80c_extra": full["section_80c_extra"],
        "section_80d": full["section_80d"],
        "previous_employer_taxable": full["previous_employer_taxable"],
        "previous_employer_tds": full["previous_employer_tds"],
        "epf_annual": full["epf_annual"],
    }


def items_payload_from_declaration(
    row: EmployeeTaxDeclaration,
    *,
    use_final: bool | None = None,
) -> list[dict]:
    if use_final is None:
        use_final = _use_final_amounts_for_row(row)
    out = []
    for it in row.items.all():
        amount = it.amount
        if use_final and it.final_amount is not None:
            amount = it.final_amount
            verified = (it.meta_json or {}).get("reviewed_amount")
            if verified is not None:
                amount = min(float(amount), float(verified))
        out.append({
            "section_code": it.section_code,
            "item_code": it.item_code,
            "amount": amount,
            "text_value": it.text_value,
            "declared_amount": it.amount,
            "final_amount": it.final_amount,
        })
    return out


def _use_final_amounts_for_row(row: EmployeeTaxDeclaration) -> bool:
    return (
        (getattr(row, "declaration_phase", None) or "provisional") == "final"
        and (getattr(row, "final_proof_status", None) or "").lower() == "approved"
    )


def declaration_tds_inputs_for_row(
    row: EmployeeTaxDeclaration,
    *,
    monthly_epf: float = 0,
    rules: dict | None = None,
) -> dict:
    """Full TDS inputs from declaration items, falling back to header rollup fields."""
    items = items_payload_from_declaration(row)
    if items:
        inputs = rollup_items_to_tds_inputs(items, monthly_epf=monthly_epf, rules=rules)
        periods = _rent_periods(_item_map(items), row.financial_year)
        inputs["rent_periods"] = periods
        inputs["rent_paid_annual"] = sum(v["amount"] for v in periods.values())
        return inputs
    return {
        "rent_paid_annual": float(row.rent_paid_annual or 0),
        "is_metro": bool(row.is_metro),
        "section_80c_extra": float(row.section_80c_extra or 0),
        "section_80d": float(row.section_80d or 0),
        "section_80d_self": float(row.section_80d or 0),
        "section_80d_parents": 0.0,
        "previous_employer_taxable": float(row.previous_employer_taxable or 0),
        "previous_employer_tds": float(row.previous_employer_tds or 0),
        "section_80ccd1b": 0.0,
        "section_24_interest": 0.0,
        "lta_exemption": 0.0,
        "section_80e": 0.0,
        "section_80g": 0.0,
        "section_80g_pct": 50.0,
        "parents_senior": False,
        "other_deductions": 0.0,
        "other_income": 0.0,
        "new_regime_deductions": 0.0,
        "epf_annual": monthly_epf * 12,
    }


def _tds_basis_from_status(status: str | None) -> str | None:
    if (status or "").lower() == "approved":
        return "provisional"
    return None


def _tds_basis_from_row(row: EmployeeTaxDeclaration | None) -> str | None:
    if not row:
        return None
    if _use_final_amounts_for_row(row):
        return "final"
    return _tds_basis_from_status(row.status)


def backfill_tax_regime_from_approved_declarations(*, tenant_id: int | None = None) -> dict:
    """
    One-time sync: copy tax_regime from approved declarations into EmployeeAccounts.
    Uses the latest updated declaration per employee when multiple FY rows exist.
    ``tenant_id=None`` covers every company.
    """
    q = EmployeeTaxDeclaration.query.filter_by(status="approved")
    if tenant_id is not None:
        q = q.filter(EmployeeTaxDeclaration.admin_id.in_(tenant_admin_ids(tenant_id)))
    rows = (
        q
        .order_by(
            EmployeeTaxDeclaration.admin_id.asc(),
            EmployeeTaxDeclaration.updated_at.desc(),
        )
        .all()
    )
    seen_admin: set[int] = set()
    updated = 0
    skipped = 0
    for row in rows:
        if row.admin_id in seen_admin:
            continue
        seen_admin.add(row.admin_id)
        regime = (row.tax_regime or "").strip()
        if not regime:
            skipped += 1
            continue
        acct = EmployeeAccounts.query.filter_by(admin_id=row.admin_id).first()
        if not acct:
            acct = EmployeeAccounts(admin_id=row.admin_id, tax_regime=regime)
            db.session.add(acct)
            updated += 1
            continue
        if (acct.tax_regime or "").strip() != regime:
            acct.tax_regime = regime
            updated += 1
    db.session.commit()
    return {
        "scanned_approved": len(rows),
        "employees_considered": len(seen_admin),
        "profiles_updated": updated,
        "skipped_no_regime": skipped,
    }


@jwt_required()
def backfill_tax_regime_route():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not _accounts_reviewer(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403
    return jsonify(success=False, message="Payroll reads the approved regime for each tax year directly."), 410


def _sync_items(row: EmployeeTaxDeclaration, items_payload: list | None):
    """Upsert line items; keep existing rows not present in payload (e.g. after doc-only upload)."""
    if not items_payload:
        return

    existing_by_key = {
        (it.section_code.upper(), it.item_code.upper()): it
        for it in row.items.all()
    }

    for raw in items_payload or []:
        section = (raw.get("section_code") or "").strip().upper()
        code = (raw.get("item_code") or "").strip().upper()
        if not section or not code:
            continue
        amount = parse_amount(raw.get("amount"))
        text_value = (raw.get("text_value") or "").strip() or None
        if raw.get("type") == "boolean":
            text_value = "true" if raw.get("value") else "false"

        key = (section, code)
        existing = existing_by_key.get(key)
        meta = None  # review amounts are never writable by the employee
        if existing:
            existing.amount = amount
            existing.text_value = text_value
            existing.meta_json = None
        else:
            row.items.append(
                TaxDeclarationItem(
                    section_code=section,
                    item_code=code,
                    amount=amount,
                    text_value=text_value,
                    meta_json=meta,
                )
            )


def _record_history(row, action, from_status, to_status, actor_id, comment=None, snapshot=None):
    row.approval_history.append(
        TaxDeclarationApprovalHistory(
            approved_snapshot=snapshot if snapshot is not None else (
                _approval_snapshot(row) if action in ("approve", "final_proof_approve") else None),
            action=action,
            from_status=from_status,
            to_status=to_status,
            actor_admin_id=actor_id,
            comment=comment,
        )
    )


def _declaration_upload_dir(declaration_id: int, tenant_id: int) -> tuple[str, str]:
    from .upload_tenancy import tenant_upload_rel

    rel = tenant_upload_rel(f"tax_declarations/{declaration_id}", tenant_id)
    root = current_app.config.get("UPLOADS_ROOT") or os.path.join(
        current_app.root_path, "static", "uploads"
    )
    abs_dir = os.path.join(root, *rel.split("/"))
    os.makedirs(abs_dir, exist_ok=True)
    return rel, abs_dir


@jwt_required()
def get_tax_declaration_form_schema():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401
    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked
    fy = normalize_financial_year(request.args.get("financial_year"))
    schema = enrich_schema_with_caps(load_form_schema(fy), load_tax_rules(fy, "old"))
    return jsonify({
        "success": True,
        "financial_year": fy,
        "schema": schema,
        "rules": {
            "old": load_tax_rules(fy, "old"),
            "new": load_tax_rules(fy, "new"),
        },
    }), 200


@jwt_required()
def get_tax_declaration_self():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    financial_year = normalize_financial_year(request.args.get("financial_year"))
    row = tax_declaration_for_admin(viewer.id, financial_year, lock=request.method != "GET")
    employee = _employee_info(viewer)
    ctc = _ctc_hints(viewer.id, financial_year)
    rules_old = load_tax_rules(financial_year, "old")
    rules_new = load_tax_rules(financial_year, "new")

    decl_payload = None
    if row:
        decl_payload = _declaration_payload(row)
        decl_payload["approval_history"] = [h.to_dict() for h in row.approval_history]

    ctc["payroll_basis"] = _payroll_label(row) if row else "No approved claims"
    return jsonify({
        "success": True,
        "declaration": decl_payload,
        "financial_year": _fy_display(financial_year),
        "employee": employee,
        "ctc": ctc,
        "schema": enrich_schema_with_caps(load_form_schema(financial_year), rules_old),
        "rules": {"old": rules_old, "new": rules_new},
        "profile": {"tax_regime": employee.get("tax_regime"), "pan": employee.get("pan")},
        "submission_deadline": tds_cfg.declaration_deadline_payload(financial_year),
    }), 200


@jwt_required()
def save_tax_declaration_self():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    data = request.get_json(silent=True) or {}
    financial_year = normalize_financial_year(data.get("financial_year"))
    submit = data.get("submit", False)
    if type(submit) is not bool:
        _problem("Invalid submission option.")

    row = tax_declaration_for_admin(viewer.id, financial_year, lock=request.method != "GET")
    if row and row.is_locked():
        return jsonify({
            "success": False,
            "message": "Declaration is locked after submission. Accounts or Finance must return it before you can edit.",
        }), 400

    profile_row = EmployeeAccounts.query.filter_by(admin_id=viewer.id).first()
    tax_regime = (data.get("tax_regime") or "").strip() or (
        profile_row.tax_regime if profile_row else None
    )

    from . import tax_regime_service as regime_svc
    if tax_regime and profile_row:
        prev_regime = (row.tax_regime if row else profile_row.tax_regime) or ""
        if normalize_regime(tax_regime) != normalize_regime(prev_regime):
            allowed, lock_msg = regime_svc.employee_may_change_regime(viewer.id, financial_year)
            if not allowed:
                return jsonify({"success": False, "message": lock_msg}), 400

    regime_norm = normalize_regime(tax_regime)

    if submit:
        if (tax_regime or "").lower() not in ("old", "new", "old regime", "new regime", "old tax regime", "new tax regime"):
            _problem("Select a valid tax regime.")
        deadline_info = tds_cfg.declaration_deadline_payload(financial_year)
        if not deadline_info.get("is_open"):
            return jsonify({
                "success": False,
                "message": (
                    f"Tax declaration submission closed on {deadline_info.get('deadline_display')}. "
                    f"Contact Finance."
                ),
                "submission_deadline": deadline_info,
            }), 400
        if data.get("regime_declaration_accepted") is not True:
            return jsonify({"success": False, "message": "Please accept the tax regime declaration."}), 400
        if regime_norm == "new" and data.get("new_regime_acknowledged") is not True:
            return jsonify({"success": False, "message": "Please acknowledge the New Tax Regime terms."}), 400
        if data.get("final_declaration_accepted") is not True:
            return jsonify({"success": False, "message": "Please accept the final employee declaration."}), 400
        if not (data.get("declaration_place") or "").strip():
            return jsonify({"success": False, "message": "Please enter Place in the employee declaration."}), 400

    ctc = _ctc_hints(viewer.id, financial_year)
    if submit and not ctc.get("has_ctc"):
        return jsonify({"success": False, "message": "CTC breakup is required before submission."}), 400

    if not row:
        row = EmployeeTaxDeclaration(admin_id=viewer.id, financial_year=financial_year)
        db.session.add(row)

    items_payload = data.get("items") or []
    schema = load_form_schema(financial_year)
    rules = load_tax_rules(financial_year, regime_norm)
    epf_annual = float(ctc.get("epf_annual") or 0)
    existing_docs = []
    if row.id:
        archived = _archived_document_ids(row)
        existing_docs = [d.to_dict() for d in row.documents.all() if d.id not in archived]
    items_payload = _checked_items(items_payload, schema)
    for item in items_payload:
        if item["item_code"] in ("EMPLOYER_NPS", "EPF"):
            item["amount"] = ctc.get("nps_annual" if item["item_code"] == "EMPLOYER_NPS" else "epf_annual", 0)
    if submit and regime_norm == "old":
        _validate_interest_claims(viewer.id, financial_year, items_payload)
        _rent_periods(_item_map(items_payload), financial_year, validate=True)
    if submit:
        if rules.get("_fallback"):
            _problem("Install the tax rules for this year before submitting.")
        _check_previous_employment(items_payload, existing_docs)
        # Omitted draft values must not reappear after validation.
        submitted_keys = set(_item_map(items_payload))
        for saved in row.items.all():
            if (saved.section_code, saved.item_code) not in submitted_keys:
                db.session.delete(saved)

    cap_errors = validate_declaration_caps(
        items_payload=items_payload,
        schema=schema,
        rules=rules,
        regime_norm=regime_norm,
        epf_annual=epf_annual,
        documents=existing_docs,
        submit=submit,
    )
    if cap_errors:
        return jsonify({
            "success": False,
            "message": cap_errors[0],
            "errors": cap_errors,
        }), 400

    rollup = rollup_items_to_legacy(items_payload, monthly_epf=float(ctc.get("monthly_epf") or 0))

    row.tax_regime = tax_regime
    row.rent_paid_annual = sum(v["amount"] for v in _rent_periods(_item_map(items_payload), financial_year).values()) if submit and regime_norm == "old" else rollup["rent_paid_annual"]
    row.is_metro = rollup["is_metro"]
    row.section_80c_extra = rollup["section_80c_extra"]
    row.section_80d = rollup["section_80d"]
    row.previous_employer_taxable = rollup["previous_employer_taxable"]
    row.previous_employer_tds = rollup["previous_employer_tds"]
    row.regime_declaration_accepted = bool(data.get("regime_declaration_accepted"))
    row.new_regime_acknowledged = bool(data.get("new_regime_acknowledged"))
    row.final_declaration_accepted = bool(data.get("final_declaration_accepted"))
    row.declaration_place = (data.get("declaration_place") or "").strip() or None

    signed = (data.get("declaration_signed_at") or "").strip()
    if signed:
        try:
            row.declaration_signed_at = date.fromisoformat(signed.split("T")[0])
        except ValueError:
            row.declaration_signed_at = date.today()
    elif submit:
        row.declaration_signed_at = date.today()

    _sync_items(row, items_payload)

    prev_status = row.status or "draft"
    if submit:
        row.status = "submitted"
        row.submitted_at = utc_now()
        _record_history(row, "submit", prev_status, "submitted", viewer.id)
    else:
        row.status = "draft"
        row.submitted_at = None

    row.updated_at = utc_now()
    db.session.commit()


    return jsonify({
        "success": True,
        "message": "Tax declaration submitted." if submit else "Tax declaration saved as draft.",
        "declaration": _declaration_payload(row),
        "rollup": rollup,
        "submission_deadline": tds_cfg.declaration_deadline_payload(financial_year),
    }), 200


@jwt_required()
def upload_tax_declaration_document():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    financial_year = normalize_financial_year(request.form.get("financial_year"))
    doc_type = (request.form.get("doc_type") or "").strip().lower()
    section_code = (request.form.get("section_code") or "").strip().upper() or None
    item_code = (request.form.get("item_code") or "").strip().upper() or None
    upload = request.files.get("file")

    if not doc_type:
        return jsonify({"success": False, "message": "doc_type is required"}), 400
    if not upload or not upload.filename:
        return jsonify({"success": False, "message": "file is required"}), 400

    ext_err = _validate_upload_filename(upload.filename)
    if ext_err:
        return jsonify({"success": False, "message": ext_err}), 400

    upload.seek(0, os.SEEK_END)
    size = upload.tell()
    upload.seek(0)
    if not size:
        _problem("The document is empty.")
    if size > _MAX_DOC_BYTES:
        return jsonify({"success": False, "message": "Max file size is 5 MB"}), 400

    row = tax_declaration_for_admin(viewer.id, financial_year, lock=request.method != "GET")
    if not row:
        row = EmployeeTaxDeclaration(admin_id=viewer.id, financial_year=financial_year)
        db.session.add(row)
        db.session.flush()

    allowed, msg = _document_upload_allowed(row, doc_type)
    if not allowed:
        return jsonify({"success": False, "message": msg}), 400

    if section_code and item_code:
        for old in row.documents.filter_by(
            section_code=section_code,
            item_code=item_code,
            doc_type=doc_type,
        ).all():
            if old.id in _archived_document_ids(row):
                continue
            root = current_app.config.get("UPLOADS_ROOT") or os.path.join(
                current_app.root_path, "static", "uploads"
            )
            abs_path = os.path.join(root, old.file_path)
            if os.path.isfile(abs_path):
                try:
                    os.remove(abs_path)
                except OSError:
                    pass
            db.session.delete(old)

    rel_dir, abs_dir = _declaration_upload_dir(row.id, tenant_id_for_admin(viewer))
    stored = f"{uuid.uuid4().hex}_{secure_filename(upload.filename)}"
    upload.save(os.path.join(abs_dir, stored))

    doc = TaxDeclarationDocument(
        declaration_id=row.id,
        doc_type=doc_type,
        section_code=section_code,
        item_code=item_code,
        file_path=os.path.join(rel_dir, stored).replace("\\", "/"),
        original_name=upload.filename,
        mime_type=upload.mimetype,
        size_bytes=size,
    )
    db.session.add(doc)
    db.session.commit()

    return jsonify({"success": True, "document": doc.to_dict()}), 200


@jwt_required()
def delete_tax_declaration_document(doc_id: int):
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    doc = TaxDeclarationDocument.query.get_or_404(doc_id)
    row = _declaration_in_tenant_or_404(doc.declaration_id)
    if row.admin_id != viewer.id:
        return jsonify({"success": False, "message": "Access denied"}), 403
    if any(doc.id in (event.approved_snapshot or {}).get("documents", [])
           for event in row.approval_history.filter(TaxDeclarationApprovalHistory.approved_snapshot.isnot(None))):
        return jsonify(success=False, message="This document belongs to an approved version."), 409
    allowed, msg = _document_delete_allowed(row, doc)
    if not allowed:
        return jsonify({"success": False, "message": msg}), 400

    root = current_app.config.get("UPLOADS_ROOT") or os.path.join(
        current_app.root_path, "static", "uploads"
    )
    abs_path = os.path.join(root, doc.file_path)
    if os.path.isfile(abs_path):
        try:
            os.remove(abs_path)
        except OSError:
            pass
    db.session.delete(doc)
    db.session.commit()
    return jsonify({"success": True, "message": "Document deleted"}), 200


@jwt_required()
def list_tax_declarations_review():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not _accounts_reviewer(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    status = (request.args.get("status") or "all").strip().lower()
    fy = request.args.get("financial_year")
    page = max(1, request.args.get("page", 1, type=int))
    page_size = 10
    offset = (page - 1) * page_size

    def review_page(query):
        total = query.order_by(None).count()
        return query.offset(offset).limit(page_size).all(), {
            "total": total, "page_size": page_size, "has_more": offset + page_size < total,
        }

    q = EmployeeTaxDeclaration.query.filter(
        EmployeeTaxDeclaration.admin_id.in_(tenant_admin_ids())
    )
    # A duplicate can span different statuses and both stored spellings of a year.
    duplicates = set()
    if fy or status in ("missing", "conflicts"):
        fy = normalize_financial_year(fy)
        q = q.filter(EmployeeTaxDeclaration.financial_year.in_(year_keys(fy)))
        duplicates = {key for key, in q.with_entities(EmployeeTaxDeclaration.admin_id)
                      .group_by(EmployeeTaxDeclaration.admin_id).having(db.func.count() > 1)}
    if status == "missing":
        from .commands.tds_logic import fy_start_end
        start, end = fy_start_end(fy)
        submitted_ids = q.with_entities(EmployeeTaxDeclaration.admin_id)
        employees, paging = review_page(Admin.query.filter(Admin.id.in_(tenant_admin_ids()), ~Admin.id.in_(submitted_ids),
                                        Admin.id.in_(db.select(CTCBreakup.admin_id).where(
                                            db.or_(CTCBreakup.effective_from.is_(None), CTCBreakup.effective_from <= end))),
                                        db.or_(Admin.doj.is_(None), Admin.doj <= end),
                                        db.or_(Admin.exit_date.is_(None), Admin.exit_date >= start))
                     .order_by(Admin.id))
        return jsonify(success=True, **paging, conflict_count=len(duplicates),
                       declarations=[dict(admin_id=emp.id, financial_year=_fy_display(fy), status="missing",
                                          employee={"employee_name": emp.first_name, "employee_id": emp.emp_id,
                                                    "department": emp.emp_type}) for emp in employees])
    if status == "conflicts":
        q = q.filter(EmployeeTaxDeclaration.admin_id.in_(duplicates))
    elif status in ("returned_to_employee", "returned_to_accounts"):
        # A returned proof leaves the initial declaration approved.
        proof_status = "rejected" if status == "returned_to_employee" else "returned"
        q = q.filter(db.or_(
            EmployeeTaxDeclaration.status == status,
            db.and_(EmployeeTaxDeclaration.status == "approved",
                    EmployeeTaxDeclaration.final_proof_status == proof_status),
        ))
    elif status == "reconciliation":
        q = q.filter(EmployeeTaxDeclaration.status == "approved",
                     db.func.coalesce(EmployeeTaxDeclaration.final_proof_status, "") != "approved")
    elif status == "accounts_open":
        q = q.filter(db.or_(EmployeeTaxDeclaration.status.in_(("submitted", "returned_to_accounts")),
                            EmployeeTaxDeclaration.final_proof_status.in_(("submitted", "returned"))))
    elif status == "finance_open":
        q = q.filter(
            db.or_(
                EmployeeTaxDeclaration.status == "verified",
                db.func.lower(db.func.coalesce(EmployeeTaxDeclaration.final_proof_status, "")) == "verified",
            )
        )
    elif status == "final_proof_approved":
        q = q.filter(
            EmployeeTaxDeclaration.status == "approved",
            db.func.lower(db.func.coalesce(EmployeeTaxDeclaration.final_proof_status, "")) == "approved",
        )
    elif status and status != "all":
        q = q.filter(EmployeeTaxDeclaration.status == status)
    rows, paging = review_page(q.order_by(
        EmployeeTaxDeclaration.submitted_at.desc(),
        EmployeeTaxDeclaration.id.desc(),
    ))

    out = []
    for row in rows:
        admin = Admin.query.get(row.admin_id)
        payload = row.to_dict()
        payload["employee"] = _employee_info(admin) if admin else {}
        payload["latest_finance_remark"] = _latest_history_comment(row, ("return_accounts", "return_final_accounts"))
        payload["capabilities"] = _tax_capabilities(viewer, row)
        payload["payroll_basis"] = "Duplicate year - reconcile before payroll" if row.admin_id in duplicates else _payroll_label(row)
        out.append(payload)

    return jsonify({"success": True, "declarations": out, **paging,
                    "conflict_count": len(duplicates)}), 200


@jwt_required()
def review_tax_declaration(decl_id: int):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not _accounts_reviewer(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = _review_request_payload()
    action = _normalize_review_action(
        data.get("action") or data.get("review_action") or data.get("decision")
    )
    comment = (data.get("comment") or data.get("rejection_reason") or "").strip() or None
    if not action and comment:
        action = "return_employee"
    if action == "approve" and _is_accounts_actor(viewer) and not _is_finance_actor(viewer):
        action = "verify"
    if action == "reject" and _is_accounts_actor(viewer) and not _is_finance_actor(viewer):
        action = "return_employee"

    allowed = {
        "verify",
        "return_employee",
        "resubmit_finance",
        "approve",
        "return_accounts",
        "reject",
    }
    if action not in allowed:
        return jsonify({"success": False, "message": "This review action is not allowed."}), 400

    row = _declaration_in_tenant_or_404(decl_id)
    fps = (getattr(row, "final_proof_status", None) or "").lower()
    if (row.status or "").lower() == "approved" and fps in ("submitted", "returned", "verified"):
        return review_final_proof(decl_id)
    caps = _tax_capabilities(viewer, row)
    if viewer.id == row.admin_id:
        return jsonify({"success": False, "message": "You cannot review your own tax declaration."}), 403

    prev = row.status
    if action == "verify":
        if not caps["can_verify"]:
            return jsonify({"success": False, "message": "Accounts can verify only after the employee submits."}), 400
        row.status = "verified"
        row.rejection_reason = None
    elif action in ("return_employee", "reject"):
        if not caps["can_return_employee"]:
            return jsonify({"success": False, "message": "Accounts can return this only while it is in their queue."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Add a remark for the employee."}), 400
        row.status = "returned_to_employee"
        row.rejection_reason = comment
    elif action == "resubmit_finance":
        if not caps["can_resubmit_finance"]:
            return jsonify({"success": False, "message": "Resubmit only after Finance returns the file to Accounts."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Reply to the Finance remark before sending it back."}), 400
        row.status = "verified"
        row.rejection_reason = None
    elif action == "approve":
        if not caps["can_approve"]:
            return jsonify({"success": False, "message": "Finance can approve only after Accounts verifies."}), 400
        row.status = "approved"
        row.declaration_phase = row.declaration_phase or "provisional"
        row.rejection_reason = None
    else:
        if not caps["can_return_accounts"]:
            return jsonify({"success": False, "message": "Finance can return only a verified declaration."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Add a remark for Accounts."}), 400
        row.status = "returned_to_accounts"
        row.rejection_reason = comment

    row.reviewed_by_admin_id = viewer.id
    row.reviewed_at = utc_now()
    _record_history(row, action, prev, row.status, viewer.id, comment)
    updated_drafts = None
    if action == "approve":
        updated_drafts = _commit_with_payroll(row)
    else:
        db.session.commit()
    if action == "approve":
        emp = Admin.query.get(row.admin_id)
        if emp:
            _notify_declaration_tds_impact(emp, row.financial_year, "approved")

    if action in ("verify", "resubmit_finance"):
        success_msg = "Declaration verified and sent to Finance."
    elif action == "approve":
        success_msg = f"Declaration approved. Updated {updated_drafts} eligible payroll drafts."
    elif action == "return_employee":
        success_msg = "Declaration returned to the employee."
    elif action == "return_accounts":
        success_msg = "Declaration returned to Accounts."
    else:
        success_msg = f"Declaration {row.status}."

    return jsonify({
        "success": True,
        "message": success_msg,
        "declaration": _declaration_payload(row),
    }), 200


def _count_amend_unlocks(row: EmployeeTaxDeclaration) -> int:
    return sum(
        1
        for h in row.approval_history.all()
        if (h.action or "").lower() == "amend_unlock"
    )


@jwt_required()
def amend_tax_declaration(decl_id: int):
    """Unlock an approved declaration so the employee can edit and resubmit."""
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not (_is_accounts_actor(viewer) or _is_finance_actor(viewer)):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    comment = (data.get("comment") or data.get("reason") or "").strip()
    if not comment:
        return jsonify({
            "success": False,
            "message": "Reason is required to unlock a declaration for amendment.",
        }), 400

    row = _declaration_in_tenant_or_404(decl_id)
    if row.admin_id == viewer.id:
        return jsonify(success=False, message="You cannot unlock your own declaration."), 403
    if (row.status or "").lower() != "approved":
        return jsonify({
            "success": False,
            "message": "Only approved declarations can be unlocked for amendment.",
        }), 400
    fps = (row.final_proof_status or "").strip().lower()
    if fps in ("submitted", "verified", "returned"):
        return jsonify({
            "success": False,
            "message": "Resolve pending final proof review before unlocking the declaration.",
        }), 400

    from . import tds_settings as tds_cfg
    max_amends = tds_cfg.max_declaration_amendments_per_fy()
    amend_count = _count_amend_unlocks(row)
    if max_amends > 0 and amend_count >= max_amends:
        return jsonify({
            "success": False,
            "message": (
                f"Amendment limit reached for this FY ({amend_count}/{max_amends}). "
                "Contact system admin to increase the limit in TDS settings."
            ),
            "amendments_used": amend_count,
            "amendments_limit": max_amends,
        }), 400

    if viewer.id == row.admin_id:
        return jsonify(success=False, message="Another reviewer must unlock your declaration."), 403
    snapshot = _approval_snapshot(row)
    prev = row.status
    row.status = "draft"
    row.submitted_at = None
    row.reviewed_at = None
    row.reviewed_by_admin_id = None
    row.rejection_reason = None
    row.declaration_phase = "provisional"
    row.final_proof_status = None
    row.final_proof_submitted_at = None
    row.final_proof_reviewed_at = None
    row.final_proof_rejection_reason = None
    row.updated_at = utc_now()
    _record_history(row, "amend_unlock", prev, "draft", viewer.id, comment, snapshot)
    for item in row.items.all():
        item.final_amount = None
        item.meta_json = None
    _commit_with_payroll(row)

    emp = Admin.query.get(row.admin_id)
    if emp:
        try:
            from .email import send_tax_declaration_amendment_unlocked_email
            send_tax_declaration_amendment_unlocked_email(emp, row.financial_year, comment)
        except Exception:
            pass

    return jsonify({
        "success": True,
        "message": "Declaration unlocked for amendment. Employee can edit and resubmit.",
        "declaration": _declaration_payload(row),
        "amendments_used": amend_count + 1,
        "amendments_limit": max_amends,
    }), 200


@jwt_required()
def list_tax_declaration_self_history():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    rows = (
        EmployeeTaxDeclaration.query.filter_by(admin_id=viewer.id)
        .order_by(
            EmployeeTaxDeclaration.financial_year.desc(),
            EmployeeTaxDeclaration.updated_at.desc(),
        )
        .all()
    )

    out = []
    for row in rows:
        items = row.items.all()
        total_amount = sum(float(i.amount or 0) for i in items if i.amount is not None)
        payload = row.to_dict()
        payload["item_count"] = len(items)
        payload["document_count"] = row.documents.count()
        payload["total_declared_amount"] = round(total_amount, 2)
        out.append(payload)

    return jsonify({"success": True, "declarations": out}), 200


@jwt_required()
def get_tax_declaration_detail(decl_id: int):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized"}), 401

    row = _declaration_in_tenant_or_404(decl_id)
    if row.admin_id != viewer.id and not _accounts_reviewer(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    if row.admin_id == viewer.id and not _accounts_reviewer(viewer):
        blocked = _require_employee_sensitive(viewer)
        if blocked:
            return blocked

    admin = Admin.query.get(row.admin_id)
    from . import tds_settings as tds_cfg
    amend_limit = tds_cfg.max_declaration_amendments_per_fy()
    amend_used = _count_amend_unlocks(row)
    try:
        rules_old = load_tax_rules(row.financial_year, "old")
        rules_new = load_tax_rules(row.financial_year, "new")
        schema = enrich_schema_with_caps(load_form_schema(row.financial_year), rules_old)
    except Exception:
        current_app.logger.exception("tax declaration detail schema load failed")
        rules_old, rules_new, schema = {}, {}, {"sections": []}
    return jsonify({
        "success": True,
        "declaration": _declaration_payload(row),
        "employee": _employee_info(admin) if admin else {},
        "schema": schema,
        "rules": {"old": rules_old, "new": rules_new},
        "history": [h.to_dict() for h in row.approval_history],
        "latest_finance_remark": _latest_history_comment(row, ("return_accounts", "return_final_accounts")),
        "capabilities": _tax_capabilities(viewer, row),
        "amendment_policy": {
            "used": amend_used,
            "limit": amend_limit,
            "remaining": max(0, amend_limit - amend_used) if amend_limit > 0 else None,
        },
    }), 200


def _sync_final_amounts(row: EmployeeTaxDeclaration, items_payload: list | None):
    item_map = {
        ((it.section_code or "").upper(), (it.item_code or "").upper()): it
        for it in row.items.all()
    }
    for raw in items_payload or []:
        section = (raw.get("section_code") or "").strip().upper()
        code = (raw.get("item_code") or "").strip().upper()
        if not section or not code:
            continue
        item = item_map.get((section, code))
        if not item:
            continue
        if "final_amount" in raw:
            item.final_amount = parse_amount(raw.get("final_amount"))


def _final_proof_editable(row: EmployeeTaxDeclaration) -> bool:
    if (row.status or "").lower() != "approved":
        return False
    fps = (row.final_proof_status or "").lower()
    return fps in ("", "draft", "rejected") and tds_cfg.proof_deadline_payload(row.financial_year)["is_open"]


def _document_upload_allowed(row: EmployeeTaxDeclaration, doc_type: str) -> tuple[bool, str]:
    dt = (doc_type or "").strip().lower()
    if dt == "final_proof":
        if (row.status or "").lower() != "approved":
            return False, "Final proof uploads require an approved declaration."
        if not _final_proof_editable(row):
            return False, "Final proof documents are locked while under review."
        return True, ""
    if row.is_locked():
        return False, "Cannot upload documents after submission."
    return True, ""


def _document_delete_allowed(row: EmployeeTaxDeclaration, doc: TaxDeclarationDocument) -> tuple[bool, str]:
    if (doc.doc_type or "").strip().lower() == "final_proof":
        if not _final_proof_editable(row):
            return False, "Cannot delete final proof documents while locked."
        return True, ""
    if row.is_locked():
        return False, "Cannot delete documents after submission."
    return True, ""


def _schema_item_def(schema: dict, section_code: str, item_code: str) -> dict | None:
    section_id = (section_code or "").upper()
    code = (item_code or "").upper()
    for sec in schema.get("sections") or []:
        if (sec.get("id") or "").upper() != section_id:
            continue
        for item_def in sec.get("items") or []:
            if (item_def.get("code") or "").upper() == code:
                return item_def
    return None


def _checked_items(items, schema, *, final=False):
    if not isinstance(items, list):
        _problem("Provide a list of declaration items.")
    seen = set()
    field = "final_amount" if final else "amount"
    for item in items:
        if not isinstance(item, dict):
            _problem("Invalid declaration line.")
        key = tuple(str(item.get(k) or "").strip().upper() for k in ("section_code", "item_code"))
        definition = _schema_item_def(schema, *key)
        if not definition or key in seen:
            _problem("Remove duplicate or unknown declaration items.")
        seen.add(key)
        item["section_code"], item["item_code"] = key
        if not isinstance(item.get("text_value") or "", str):
            _problem("Invalid declaration text.")
        if final and (definition.get("readonly") or definition["type"] != "amount"):
            _problem("Only actual claim amounts can be updated.")
        raw = item.get(field)
        if raw in (None, ""):
            continue
        amount = parse_amount(raw)
        if (definition["type"] != "amount" or isinstance(raw, bool) or amount is None
                or not math.isfinite(amount) or not 0 <= amount < 1e12 or amount != round(amount, 2)):
            _problem("Enter a non-negative amount with at most two decimal places.")
        if amount and key[1] == "DEDUCTION_PCT" and amount not in (50, 100):
            _problem("Select a valid donation deduction percentage.")
        if amount and key in {("NEW_REGIME_DED", "OTHER_ELIGIBLE"), ("OTHER_DED", "OTHER")}:
            _problem("Use a specific eligible deduction category instead of Other.")
        item[field] = amount
    return items


def _validate_interest_claims(admin_id, year, items):
    from .commands.tds_logic import age_years, fy_start_end
    from .payroll_tds_service import employee_dob
    values = _item_map(items)
    savings = _amount_from_items(values, "OTHER_DED", "80TTA")
    senior = _amount_from_items(values, "OTHER_DED", "80TTB")
    if not savings and not senior:
        return
    age = age_years(employee_dob(admin_id), fy_start_end(year)[1])
    if age is None or (savings and age >= 60) or (senior and age < 60):
        _problem("Check date of birth and choose the applicable interest deduction.")
    bank = _amount_from_items(values, "OTHER_INCOME", "BANK_INTEREST")
    fixed = _amount_from_items(values, "OTHER_INCOME", "FD_INTEREST")
    if savings > bank or senior > bank + fixed:
        _problem("Interest deductions cannot exceed the corresponding declared interest income.")


def _check_previous_employment(items, documents):
    values = _item_map(items)
    income = _amount_from_items(values, "PREV_EMPLOYER", "GROSS_INCOME")
    credit = _amount_from_items(values, "PREV_EMPLOYER", "TAX_DEDUCTED")
    if credit > income:
        _problem("Previous employer TDS cannot exceed previous salary income.")
    if income:
        if not (values.get(("PREV_EMPLOYER", "EMPLOYER_NAME"), {}).get("text_value") or "").strip():
            _problem("Enter the previous employer name.")
        if not any(d.get("section_code") == "PREV_EMPLOYER" and d.get("item_code") == "GROSS_INCOME"
                   for d in documents):
            _problem("Attach a statement showing previous employment income and TDS.")


def validate_final_proof_submit(*, row, items_payload, schema, regime_norm):
    """Validate the complete replacement, including explicit zeroes, before locking."""
    actual = {(i["section_code"], i["item_code"]): i.get("final_amount") for i in items_payload}
    visible = {s["id"] for s in schema["sections"] if
               s.get("visible_when", {}).get("regime") in (None, regime_norm)}
    docs = [d.to_dict() for d in row.documents.all() if d.doc_type == "final_proof"
            and d.id not in _archived_document_ids(row)]
    keys = {(d["section_code"], d["item_code"]) for d in docs}
    merged = []
    for item in row.items.all():
        key = (item.section_code, item.item_code)
        definition = _schema_item_def(schema, *key)
        if not definition or key[0] not in visible or definition.get("readonly"):
            continue
        line = item.to_dict()
        if definition["type"] == "amount":
            value = actual.pop(key, None)
            if value in (None, ""):
                if item.amount or item.final_amount:
                    return [f"Confirm {definition['label']} or explicitly enter zero."]
                value = 0
            if value and definition.get("proof_required") and key not in keys:
                return [f"Upload final evidence for {definition['label']}."]
            line["amount"] = value
        merged.append(line)
    if actual:
        return ["Only existing declared items may be reconciled. Request an amendment for new claims."]
    _check_previous_employment(merged, docs)
    if regime_norm == "old":
        _validate_interest_claims(row.admin_id, row.financial_year, merged)
        _rent_periods(_item_map(merged), row.financial_year, validate=True)
    return validate_declaration_caps(
        items_payload=merged, schema=schema, rules=load_tax_rules(row.financial_year, regime_norm),
        regime_norm=regime_norm, epf_annual=_ctc_hints(row.admin_id, row.financial_year).get("epf_annual", 0),
        documents=docs, submit=True,
    )


@jwt_required()
def get_final_proof_self():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    financial_year = normalize_financial_year(request.args.get("financial_year"))
    row = tax_declaration_for_admin(viewer.id, financial_year, lock=request.method != "GET")
    if not row or (row.status or "").lower() != "approved":
        return jsonify({
            "success": False,
            "message": "Year-end final proof is available after your declaration is approved.",
        }), 400

    regime_norm = normalize_regime(row.tax_regime)
    rules_old = load_tax_rules(financial_year, regime_norm)
    schema = enrich_schema_with_caps(load_form_schema(financial_year), rules_old)

    return jsonify({
        "success": True,
        "declaration": _declaration_payload(row),
        "schema": schema,
        "regime": regime_norm,
        "editable": _final_proof_editable(row) and tds_cfg.proof_deadline_payload(financial_year)["is_open"],
        "proof_deadline": tds_cfg.proof_deadline_payload(financial_year),
        "financial_year": _fy_display(financial_year),
    }), 200


@jwt_required()
def save_final_proof_self():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer:
        return jsonify({"success": False, "message": "Unauthorized user"}), 401

    blocked = _require_employee_sensitive(viewer)
    if blocked:
        return blocked

    data = request.get_json(silent=True) or {}
    financial_year = normalize_financial_year(data.get("financial_year"))
    submit = data.get("submit", False)
    if type(submit) is not bool:
        _problem("Invalid submission option.")
    row = tax_declaration_for_admin(viewer.id, financial_year, lock=request.method != "GET")

    if not row or (row.status or "").lower() != "approved":
        return jsonify({
            "success": False,
            "message": "Year-end final proof requires an approved declaration.",
        }), 400
    if not tds_cfg.proof_deadline_payload(financial_year)["is_open"]:
        _problem("Final proof submission has closed. Contact Finance.")
    if not _final_proof_editable(row):
        return jsonify({
            "success": False,
            "message": "Final proof is locked while under review or already approved.",
        }), 400

    items_payload = data.get("items") or []
    regime_norm = normalize_regime(row.tax_regime)
    schema = enrich_schema_with_caps(
        load_form_schema(financial_year),
        load_tax_rules(financial_year, regime_norm),
    )

    items_payload = _checked_items(items_payload, schema, final=True)
    if submit:
        proof_errors = validate_final_proof_submit(
            row=row,
            items_payload=items_payload,
            schema=schema,
            regime_norm=regime_norm,
        )
        if proof_errors:
            return jsonify({
                "success": False,
                "message": proof_errors[0],
                "errors": proof_errors,
            }), 400

    for line in row.items.all():
        line.meta_json = None
    _sync_final_amounts(row, items_payload)

    prev_fps = row.final_proof_status
    if submit:
        row.final_proof_status = "submitted"
        row.final_proof_submitted_at = utc_now()
        row.final_proof_rejection_reason = None
        _record_history(row, "final_proof_submit", prev_fps, "submitted", viewer.id)
    else:
        row.final_proof_status = "draft"
        _record_history(row, "final_proof_save", prev_fps, "draft", viewer.id)

    row.updated_at = utc_now()
    db.session.commit()

    return jsonify({
        "success": True,
        "message": "Final proof submitted for Accounts verification." if submit else "Final proof saved.",
        "declaration": _declaration_payload(row),
    }), 200


@jwt_required()
def review_final_proof(decl_id: int):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not _accounts_reviewer(viewer):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = _review_request_payload()
    action = _normalize_review_action(
        data.get("action") or data.get("review_action") or data.get("decision")
    )
    comment = (data.get("comment") or data.get("rejection_reason") or "").strip() or None
    if not action and comment:
        action = "return_employee"
    if action == "approve" and _is_accounts_actor(viewer) and not _is_finance_actor(viewer):
        action = "verify"
    if action == "reject" and _is_accounts_actor(viewer) and not _is_finance_actor(viewer):
        action = "return_employee"

    row = _declaration_in_tenant_or_404(decl_id)
    if viewer.id == row.admin_id:
        return jsonify({"success": False, "message": "You cannot review your own final proof."}), 403
    if (row.status or "").lower() != "approved":
        return jsonify({"success": False, "message": "Declaration must be approved first."}), 400

    caps = _tax_capabilities(viewer, row)
    prev = row.final_proof_status
    history_action = action
    if action == "verify":
        if not caps["can_verify_final_proof"]:
            return jsonify({"success": False, "message": "Accounts can verify only a submitted final proof."}), 400
        history_action = "verify_final_proof"
    elif action in ("return_employee", "reject"):
        if not caps["can_return_final_employee"]:
            return jsonify({"success": False, "message": "Accounts can return this final proof only from their queue."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Add a remark for the employee."}), 400
        row.final_proof_status = "rejected"
        row.final_proof_rejection_reason = comment
        history_action = "return_final_employee"
    elif action == "resubmit_finance":
        if not caps["can_resubmit_final_proof"]:
            return jsonify({"success": False, "message": "Resubmit only after Finance returns the proof to Accounts."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Reply to the Finance remark before sending it back."}), 400
        history_action = "resubmit_final_proof"
    elif action == "approve":
        if not caps["can_approve_final_proof"]:
            return jsonify({"success": False, "message": "Finance can approve only after Accounts verifies the proof."}), 400
        row.declaration_phase = "final"
        row.final_proof_status = "approved"
        row.final_proof_rejection_reason = None
        history_action = "final_proof_approve"
    elif action == "return_accounts":
        if not caps["can_return_final_accounts"]:
            return jsonify({"success": False, "message": "Finance can return only a verified final proof."}), 400
        if not comment:
            return jsonify({"success": False, "message": "Add a remark for Accounts."}), 400
        row.final_proof_status = "returned"
        row.final_proof_rejection_reason = comment
        history_action = "return_final_accounts"
    else:
        return jsonify({"success": False, "message": "This review action is not allowed."}), 400

    if action in ("verify", "resubmit_finance"):
        reductions = data.get("reviewed_amounts", {})
        if not isinstance(reductions, dict):
            _problem("Invalid review amounts.")
        lines = {str(it.id): it for it in row.items.all()}
        changes = []
        for key, raw in reductions.items():
            it = lines.get(key)
            value = parse_amount(raw)
            if (it is None or it.final_amount is None or it.section_code in ("PREV_EMPLOYER", "OTHER_INCOME", "NEW_REGIME_DED")
                    or it.item_code in ("DEDUCTION_PCT", "EPF") or value is None or isinstance(raw, bool)
                    or not math.isfinite(value) or value != round(value, 2) or not 0 <= value <= it.final_amount):
                _problem("Reviewed amounts must be between zero and the actual eligible claim.")
            if value != it.final_amount and not comment:
                _problem("Add a remark explaining the reduced claim.")
            changes.append((it, value))
        for it, value in changes:
            it.meta_json = {"reviewed_amount": value, "reviewed_by": viewer.id, "reason": comment}
        row.final_proof_status = "verified"
        row.final_proof_rejection_reason = None
    row.final_proof_reviewed_at = utc_now()
    _record_history(
        row,
        history_action,
        prev,
        row.final_proof_status,
        viewer.id,
        comment,
    )
    updated_drafts = None
    if action == "approve":
        updated_drafts = _commit_with_payroll(row)
        _notify_declaration_tds_impact(row.admin, row.financial_year, "final proof approved")
    else:
        db.session.commit()

    return jsonify({
        "success": True,
        "message": (
            "Final proof rejected. The employee can amend and resubmit."
            if (row.final_proof_status or "").lower() == "rejected"
            else f"Final proof approved. Updated {updated_drafts} eligible payroll drafts."
            if action == "approve" else f"Final proof {row.final_proof_status}."
        ),
        "declaration": _declaration_payload(row),
    }), 200


@jwt_required()
def set_tax_regime_override_route(admin_id: int):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not admin_id_in_tenant(admin_id):
        return jsonify(success=False, message="Employee not found."), 404
    if not viewer or viewer.id == admin_id or not _accounts_reviewer(viewer) or (
        tds_cfg.load_tds_settings().get("regime_override_hr_only", True)
        and not (_is_accounts_actor(viewer) or _emp_norm(viewer) in ("hr", "human resource", "human resources"))
    ):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    from . import tax_regime_service as regime_svc
    try:
        acct = regime_svc.set_tax_regime_override(
            admin_id,
            data.get("tax_regime") or "",
            data.get("reason") or "",
            viewer.id,
        )
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400

    return jsonify({
        "success": True,
        "message": "Tax regime override saved.",
        "profile": acct.to_dict(),
        "tax_regime_source": regime_svc.effective_tax_regime(acct),
    }), 200


@jwt_required()
def clear_tax_regime_override_route(admin_id: int):
    email = get_jwt().get("email")
    viewer = current_admin()
    if not admin_id_in_tenant(admin_id):
        return jsonify(success=False, message="Employee not found."), 404
    if not viewer or viewer.id == admin_id or not _accounts_reviewer(viewer) or (
        tds_cfg.load_tds_settings().get("regime_override_hr_only", True)
        and not (_is_accounts_actor(viewer) or _emp_norm(viewer) in ("hr", "human resource", "human resources"))
    ):
        return jsonify({"success": False, "message": "Access denied"}), 403

    from . import tax_regime_service as regime_svc
    acct = regime_svc.clear_tax_regime_override(admin_id)
    if not acct:
        return jsonify({"success": False, "message": "Profile not found"}), 404
    return jsonify({
        "success": True,
        "message": "Tax regime override cleared.",
        "profile": acct.to_dict(),
    }), 200


@jwt_required()
def get_declaration_deadline_route():
    blocked = _payslip_feature_required()
    if blocked:
        return blocked

    email = get_jwt().get("email")
    viewer = current_admin()
    if viewer:
        blocked = _require_employee_sensitive(viewer)
        if blocked:
            return blocked

    financial_year = normalize_financial_year(request.args.get("financial_year"))
    deadline = tds_cfg.proof_deadline_payload if request.args.get("stage") == "proof" else tds_cfg.declaration_deadline_payload
    return jsonify({
        "success": True,
        "submission_deadline": deadline(financial_year),
    }), 200


@jwt_required()
def update_declaration_deadline_route():
    email = get_jwt().get("email")
    viewer = current_admin()
    if not viewer or not (_is_accounts_actor(viewer) or _is_finance_actor(viewer)):
        return jsonify({"success": False, "message": "Access denied"}), 403

    data = request.get_json(silent=True) or {}
    financial_year = normalize_financial_year(data.get("financial_year"))
    if not data.get("financial_year"):
        return jsonify({"success": False, "message": "financial_year is required"}), 400

    raw_date = (data.get("deadline_date") or data.get("deadline") or "").strip()
    clear = data.get("clear") is True or raw_date.lower() in ("", "default", "reset")

    if data.get("stage") == "proof":
        dates = dict(tds_cfg.load_tds_settings().get("proof_deadline_overrides") or {})
        if clear:
            dates.pop(financial_year, None)
        else:
            try:
                dates[financial_year] = date.fromisoformat(raw_date).isoformat()
            except ValueError:
                _problem("Select a valid proof deadline.")
        tds_cfg.save_tds_settings({"proof_deadline_overrides": dates}, admin_id=viewer.id)
        return jsonify(success=True, message="Final proof deadline updated.",
                       submission_deadline=tds_cfg.proof_deadline_payload(financial_year)), 200
    if clear:
        tds_cfg.set_declaration_deadline_override(financial_year, None)
        payload = tds_cfg.declaration_deadline_payload(financial_year)
        return jsonify({
            "success": True,
            "message": f"Deadline reset to default ({payload.get('deadline_display')}).",
            "submission_deadline": payload,
        }), 200

    try:
        deadline = date.fromisoformat(raw_date.split("T")[0])
    except ValueError:
        return jsonify({"success": False, "message": "Invalid deadline_date (use YYYY-MM-DD)"}), 400

    tds_cfg.set_declaration_deadline_override(financial_year, deadline)
    payload = tds_cfg.declaration_deadline_payload(financial_year)
    return jsonify({
        "success": True,
        "message": f"Submission deadline updated to {payload.get('deadline_display')}.",
        "submission_deadline": payload,
    }), 200
