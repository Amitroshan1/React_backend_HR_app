"""Accounts verifies tax declarations; Finance approves. No skip, no self-review."""
import importlib
import pkgutil
from datetime import date
from unittest.mock import patch

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.Accounts import Accounts  # noqa: E402
from website.models.Admin_models import Admin  # noqa: E402
from website.models.employee_tax_declaration import EmployeeTaxDeclaration  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402


@pytest.fixture()
def app():
    app = Flask("tax_two_step")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="tax-two-step-secret-key-32bytes!",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        db.session.add(Admin(
            id=20, tenant_id=1, email="emp@one.com", emp_id="E1", first_name="Emp",
            emp_type="IT", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=21, tenant_id=1, email="acc@one.com", emp_id="A1", first_name="Acc",
            emp_type="Accounts", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.add(Admin(
            id=22, tenant_id=1, email="fin@one.com", emp_id="F1", first_name="Fin",
            emp_type="Finance", circle="NHQ", is_active=True, is_exited=False, doj=date(2024, 1, 1),
        ))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _headers(app, identity, email, emp_type):
    with app.app_context():
        token = create_access_token(
            identity=str(identity),
            additional_claims={"email": email, "emp_type": emp_type, "tenant_id": 1},
        )
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _seed(app):
    with app.app_context():
        row = EmployeeTaxDeclaration(
            admin_id=20,
            financial_year="2025-26",
            status="submitted",
            tax_regime="new",
        )
        db.session.add(row)
        db.session.commit()
        return row.id


def _review(client, app, decl_id, headers, action, comment=""):
    with patch("website.plan_features.can_access_accounts_panel", return_value=True), \
         patch("website.plan_features.can_access_finance_panel", return_value=True), \
         patch("website.payroll_tds_service.recalculate_payroll_tds_for_financial_year"):
        return client.post(
            f"/api/accounts/tax-declarations/{decl_id}/review",
            json={"action": action, "comment": comment},
            headers=headers,
        )


@pytest.mark.parametrize("role", ["Finance", "Accounts"])
def test_review_filters(app, role):
    from website.models.ctc_breakup import CTCBreakup

    client = app.test_client()
    headers = (_headers(app, 22, "fin@one.com", role) if role == "Finance"
               else _headers(app, 21, "acc@one.com", role))
    statuses = [
        ("submitted", None), ("verified", None), ("returned_to_accounts", None),
        ("returned_to_employee", None), ("draft", None), ("approved", None),
        ("approved", "submitted"), ("approved", "verified"), ("approved", "returned"),
        ("approved", "approved"), ("approved", "rejected"),
    ]
    for i, (status, proof) in enumerate(statuses, 1):
        db.session.add(Admin(id=30+i, tenant_id=1, email=f"e{i}@one.com", emp_id=f"E{30+i}",
                             first_name=f"Test {i}", emp_type="IT", doj=date(2024, 1, 1)))
        db.session.add(EmployeeTaxDeclaration(id=i, admin_id=30+i, financial_year="2026-27",
                                              status=status, final_proof_status=proof))
    db.session.add(EmployeeTaxDeclaration(id=12, admin_id=31, financial_year="2026-2027", status="draft"))
    db.session.add(EmployeeTaxDeclaration(id=13, admin_id=32, financial_year="2025-26", status="verified"))
    db.session.add(CTCBreakup(admin_id=20))
    db.session.commit()
    cases = {
        "all": list(range(1, 13)), "accounts_open": [1, 3, 7, 9], "finance_open": [2, 8],
        "submitted": [1], "verified": [2], "returned_to_employee": [4, 11],
        "returned_to_accounts": [3, 9], "approved": [6, 7, 8, 9, 10, 11],
        "final_proof_approved": [10], "reconciliation": [6, 7, 8, 9, 11],
        "draft": [5, 12], "conflicts": [1, 12], "missing": [20],
    }
    for status, expected in cases.items():
        res = client.get("/api/accounts/tax-declarations", headers=headers,
                         query_string={"status": status, "financial_year": "2026-2027"})
        assert res.status_code == 200, (status, res.get_json())
        rows = res.json["declarations"]
        assert res.json["total"] == len(expected)
        assert len(rows) == min(10, len(expected))
        assert res.json["has_more"] == (len(expected) > 10)
        if res.json["has_more"]:
            second = client.get("/api/accounts/tax-declarations", headers=headers,
                                query_string={"status": status, "financial_year": "2026-2027", "page": 2})
            assert second.json["has_more"] is False
            rows.extend(second.json["declarations"])
        assert sorted(r.get("id", r["admin_id"]) for r in rows) == expected, status
        assert res.json["conflict_count"] == 1, status
        for row in rows:
            if row.get("id") == 2:
                assert row["capabilities"]["can_approve"] == (role == "Finance")
            if row.get("id") == 8:
                assert row["capabilities"]["can_approve_final_proof"] == (role == "Finance")


def test_missing_declarations_pagination(app):
    from website.models.ctc_breakup import CTCBreakup

    for i in range(30, 50):
        db.session.add(Admin(id=i, tenant_id=1, email=f"emp{i}@one.com", emp_id=f"E{i}",
                             first_name=f"Test {i}", emp_type="IT", doj=date(2024, 1, 1)))
        db.session.add(CTCBreakup(admin_id=i))
    db.session.commit()
    client = app.test_client()
    headers = _headers(app, 22, "fin@one.com", "Finance")
    for page in (1, 2, 1, 3):
        res = client.get("/api/accounts/tax-declarations", headers=headers,
                         query_string={"status": "missing", "financial_year": "2026-2027", "page": page})
        assert res.status_code == 200
        assert res.json["total"] == 20
        assert res.json["has_more"] == (page == 1)
        assert [r["admin_id"] for r in res.json["declarations"]] == list(range(30, 50))[(page-1)*10:page*10]


def test_finance_cannot_unlock_own_declaration(app):
    row = EmployeeTaxDeclaration(admin_id=22, financial_year="2026-27", status="approved")
    db.session.add(row)
    db.session.commit()
    client = app.test_client()
    headers = _headers(app, 22, "fin@one.com", "Finance")
    url = "/api/accounts/tax-declarations"
    listing = client.get(url, headers=headers, query_string={"status": "approved"})
    assert listing.json["declarations"][0]["capabilities"]["can_amend_unlock"] is False
    response = client.post(f"{url}/{row.id}/amend", headers=headers, json={"comment": "Change"})
    assert response.status_code == 403
    assert db.session.get(EmployeeTaxDeclaration, row.id).status == "approved"


def test_accounts_return_to_employee(app):
    client = app.test_client()
    decl_id = _seed(app)
    acc = _headers(app, 21, "acc@one.com", "Accounts")
    acc.pop("Content-Type", None)

    with patch("website.plan_features.can_access_accounts_panel", return_value=True), \
         patch("website.payroll_tds_service.recalculate_payroll_tds_for_financial_year"):
        res = client.post(
            f"/api/accounts/tax-declarations/{decl_id}/review",
            data='{"action":"return_employee","comment":"Need PAN copy"}',
            headers=acc,
        )
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["success"] is True
    assert "returned" in (body.get("message") or "").lower()
    assert body["declaration"]["status"] == "returned_to_employee"


def test_finance_cannot_skip_accounts(app):
    client = app.test_client()
    decl_id = _seed(app)
    fin = _headers(app, 22, "fin@one.com", "Finance")
    acc = _headers(app, 21, "acc@one.com", "Accounts")

    skipped = _review(client, app, decl_id, fin, "approve")
    assert skipped.status_code == 400, skipped.get_json()

    verified = _review(client, app, decl_id, acc, "verify")
    assert verified.status_code == 200, verified.get_json()
    assert verified.get_json()["declaration"]["status"] == "verified"

    approved = _review(client, app, decl_id, fin, "approve")
    assert approved.status_code == 200
    assert approved.get_json()["declaration"]["status"] == "approved"


def test_finance_remarks_return_to_accounts(app):
    client = app.test_client()
    decl_id = _seed(app)
    acc = _headers(app, 21, "acc@one.com", "Accounts")
    fin = _headers(app, 22, "fin@one.com", "Finance")
    _review(client, app, decl_id, acc, "verify")

    no_remark = _review(client, app, decl_id, fin, "return_accounts")
    assert no_remark.status_code == 400

    returned = _review(client, app, decl_id, fin, "return_accounts", "Cut 80C to the proof amount.")
    assert returned.status_code == 200
    body = returned.get_json()["declaration"]
    assert body["status"] == "returned_to_accounts"
    assert "80C" in (body.get("rejection_reason") or "")

    resent = _review(client, app, decl_id, acc, "resubmit_finance", "Considered 80C reduced.")
    assert resent.status_code == 200
    assert resent.get_json()["declaration"]["status"] == "verified"


def test_accounts_cannot_final_approve_and_cannot_self_review(app):
    client = app.test_client()
    decl_id = _seed(app)
    acc = _headers(app, 21, "acc@one.com", "Accounts")
    with app.app_context():
        own = EmployeeTaxDeclaration(admin_id=21, financial_year="2024-25", status="submitted")
        db.session.add(own)
        db.session.commit()
        own_id = own.id

    mapped = _review(client, app, decl_id, acc, "approve")
    assert mapped.status_code == 200
    assert mapped.get_json()["declaration"]["status"] == "verified"

    self_review = _review(client, app, own_id, acc, "verify")
    assert self_review.status_code == 403


def test_accounts_reject_final_proof_sets_rejected(app):
    client = app.test_client()
    with app.app_context():
        row = EmployeeTaxDeclaration(
            admin_id=20,
            financial_year="2025-26",
            status="approved",
            tax_regime="new",
            final_proof_status="submitted",
        )
        db.session.add(row)
        db.session.commit()
        decl_id = row.id

    acc = _headers(app, 21, "acc@one.com", "Accounts")
    with patch("website.plan_features.can_access_accounts_panel", return_value=True), \
         patch("website.payroll_tds_service.recalculate_payroll_tds_for_financial_year"):
        via_review = client.post(
            f"/api/accounts/tax-declarations/{decl_id}/review",
            json={"action": "reject", "comment": "Proof does not match declared 80C."},
            headers=acc,
        )
        assert via_review.status_code == 200, via_review.get_json()
        assert via_review.get_json()["declaration"]["final_proof_status"] == "rejected"

        row = EmployeeTaxDeclaration.query.get(decl_id)
        row.final_proof_status = "submitted"
        db.session.commit()

        direct = client.post(
            f"/api/accounts/tax-declarations/{decl_id}/final-proof-review",
            json={"action": "reject", "comment": "Receipts are incomplete."},
            headers=acc,
        )
    assert direct.status_code == 200, direct.get_json()
    body = direct.get_json()
    assert body["success"] is True
    assert "rejected" in (body.get("message") or "").lower()
    assert body["declaration"]["final_proof_status"] == "rejected"
    assert "incomplete" in (body["declaration"].get("final_proof_rejection_reason") or "").lower()


def test_accounts_amend_unlocks_final_proof_approved_and_recalculates_tds(app):
    client = app.test_client()
    with app.app_context():
        row = EmployeeTaxDeclaration(
            admin_id=20,
            financial_year="2025-26",
            status="approved",
            tax_regime="new",
            final_proof_status="approved",
            declaration_phase="final",
        )
        db.session.add(row)
        db.session.commit()
        decl_id = row.id

    acc = _headers(app, 21, "acc@one.com", "Accounts")
    with patch("website.plan_features.can_access_accounts_panel", return_value=True), \
         patch("website.plan_features.can_access_finance_panel", return_value=True), \
         patch(
             "website.payroll_tds_service.recalculate_payroll_tds_for_financial_year",
             return_value=1,
         ) as recalc:
        listed = client.get(
            "/api/accounts/tax-declarations?status=final_proof_approved&financial_year=2025-26",
            headers=acc,
        )
        assert listed.status_code == 200, listed.get_json()
        ids = [d["id"] for d in (listed.get_json() or {}).get("declarations") or []]
        assert decl_id in ids

        detail = client.get(f"/api/accounts/tax-declarations/{decl_id}", headers=acc)
        assert detail.status_code == 200, detail.get_json()
        caps = (detail.get_json() or {}).get("capabilities") or {}
        assert caps.get("can_amend_unlock") is True

        unlocked = client.post(
            f"/api/accounts/tax-declarations/{decl_id}/amend",
            json={"comment": "80C proof was for the wrong FY. Employee must resubmit."},
            headers=acc,
        )
    assert unlocked.status_code == 200, unlocked.get_json()
    body = unlocked.get_json()
    assert body["success"] is True
    assert body["declaration"]["status"] == "draft"
    assert not body["declaration"].get("final_proof_status")
    assert recalc.called

    from website.tds_settings import payroll_declaration_statuses
    from website.payroll_tds_service import resolved_tds_inputs_for_payroll

    with app.app_context():
        row = EmployeeTaxDeclaration.query.get(decl_id)
        assert row.status == "draft"
        assert (row.status or "").lower() not in payroll_declaration_statuses()
        source = resolved_tds_inputs_for_payroll(20, "2025-26")["declaration_source"]
        assert source["found"] and source["payroll_ready"]
        assert source["amendment_status"] == "draft"


def test_amend_blocked_while_final_proof_is_pending(app):
    client = app.test_client()
    with app.app_context():
        row = EmployeeTaxDeclaration(
            admin_id=20,
            financial_year="2025-26",
            status="approved",
            tax_regime="new",
            final_proof_status="submitted",
        )
        db.session.add(row)
        db.session.commit()
        decl_id = row.id

    acc = _headers(app, 21, "acc@one.com", "Accounts")
    with patch("website.plan_features.can_access_accounts_panel", return_value=True):
        blocked = client.post(
            f"/api/accounts/tax-declarations/{decl_id}/amend",
            json={"comment": "Unlock anyway"},
            headers=acc,
        )
    assert blocked.status_code == 400
    assert "final proof" in ((blocked.get_json() or {}).get("message") or "").lower()


def test_partial_proof_and_distinct_reviewers(app, monkeypatch):
    from website import tax_declaration_service as svc
    from website.models.employee_tax_declaration import TaxDeclarationItem, TaxDeclarationDocument
    from website.payroll_tds_service import resolved_tds_inputs_for_payroll
    monkeypatch.setattr(svc, "_notify_declaration_tds_impact", lambda *_: None)
    monkeypatch.setattr(svc, "_require_employee_sensitive", lambda _: None)
    client = app.test_client()
    employee = _headers(app, 20, "emp@one.com", "IT")
    accounts = _headers(app, 21, "acc@one.com", "Accounts")
    finance = _headers(app, 22, "fin@one.com", "Finance")
    with app.app_context():
        row = EmployeeTaxDeclaration(admin_id=20, financial_year="2026-27", status="approved", tax_regime="old")
        item = TaxDeclarationItem(section_code="80C", item_code="PPF", amount=50000)
        row.items.append(item)
        row.documents.append(TaxDeclarationDocument(section_code="80C", item_code="PPF", doc_type="ppf", file_path="initial.pdf"))
        db.session.add(row)
        db.session.commit()
        did, iid = row.id, item.id
    proof = "/api/accounts/tax-declaration/self/final-proof"
    review = f"/api/accounts/tax-declarations/{did}/final-proof-review"
    body = dict(financial_year="2026-2027", submit=True, items=[dict(section_code="80C", item_code="PPF", final_amount=40000)])
    assert client.post(proof, headers=employee, json=body).status_code == 400
    with app.app_context():
        db.session.add(TaxDeclarationDocument(declaration_id=did, section_code="80C", item_code="PPF",
                                             doc_type="final_proof", file_path="actual.pdf"))
        db.session.commit()
    response = client.post(proof, headers=employee, json=body)
    assert response.status_code == 200, response.get_json()
    data = dict(action="verify", reviewed_amounts={str(iid): 60000}, comment="Partly eligible")
    assert client.post(review, headers=accounts, json=data).status_code == 400
    data["reviewed_amounts"][str(iid)] = 30000
    result = client.post(review, headers=accounts, json=data)
    assert result.status_code == 200, result.get_json()
    with app.app_context():
        assert resolved_tds_inputs_for_payroll(20, "2026-27")["section_80c_extra"] == 50000
    with patch.object(svc, "_is_finance_actor", return_value=True):
        assert client.post(review, headers=accounts, json=dict(action="approve")).status_code == 400
    assert client.post(review, headers=finance, json=dict(action="approve")).status_code == 200
    with app.app_context():
        assert resolved_tds_inputs_for_payroll(20, "2026-27")["section_80c_extra"] == 30000
    with patch("website.email.send_tax_declaration_amendment_unlocked_email"):
        response = client.post(f"/api/accounts/tax-declarations/{did}/amend", headers=accounts, json=dict(comment="Correction"))
        assert response.status_code == 200, response.get_json()
    with app.app_context():
        assert resolved_tds_inputs_for_payroll(20, "2026-27")["section_80c_extra"] == 30000


def test_period_rent_and_nps_limits():
    from website.tax_declaration_service import _rent_periods
    from website.commands.tds_logic import run_tds_projection
    lines = {("HRA", "RENT_MONTHLY"): {"amount": 40000}, ("HRA", "CITY"): {"text_value": "Pune"},
             ("HRA", "RENT_TO"): {"text_value": "2026-09"}, ("HRA_2", "RENT_MONTHLY"): {"amount": 20000},
             ("HRA_2", "CITY"): {"text_value": "Nagpur"}, ("HRA_2", "RENT_FROM"): {"text_value": "2026-10"}}
    rents = _rent_periods(lines, "2026-2027")
    assert len(rents) == 12 and rents["2026-04"]["metro"] and not rents["2026-12"]["metro"]
    lines["HRA_2", "RENT_FROM"]["text_value"] = "2026-09"
    with pytest.raises(ValueError, match="overlap"):
        _rent_periods(lines, "2026-27")
    basis = dict(gross=1500000, basic=600000, hra=360000, da=0, epf=0, ytd=0, pt=0,
                 deducted=0, missing=[], remaining=["2027-03"], employer_nps=48000,
                 hra_months={key: dict(basic=50000, hra=30000) for key in rents})
    args = dict(monthly_gross=125000, monthly_basic=50000, monthly_hra=30000, monthly_epf=0,
                financial_year="2026-27", as_of=date(2026, 12, 1), payroll_basis=basis)
    old = run_tds_projection(**args, tax_regime="old", rent_periods=rents)
    assert old["deductions"]["hra_exemption"] == 240000
    new = run_tds_projection(**args, tax_regime="new", new_regime_deductions=300000)
    assert new["deductions"]["new_regime_deductions"] == 48000
