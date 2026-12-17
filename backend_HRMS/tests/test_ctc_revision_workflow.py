"""Accounts submission, Finance publication, and effective-dated CTC history."""
import importlib
import pkgutil
from datetime import date

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

import website.models as models_pkg
from website import db, money_vault
from website.models.Admin_models import Admin
from website.ctc_revision_service import resolve_ctc_snapshot_for_month
from website.models.ctc_change_request import CTCChangeRequest
from website.models.tenant import Tenant
from website.pii_crypto import decrypt_bytes
from website.tenant_context import register_tenant_guards


@pytest.fixture(params=[False, True], ids=["plaintext", "encrypted"])
def workflow(request, monkeypatch):
    monkeypatch.setattr("website.payroll_batch_service._today_ist", lambda: date(2027, 1, 1))
    from website.Accounts import Accounts
    from website.finance import finance_bp

    for module in pkgutil.iter_modules(models_pkg.__path__):
        if module.name != "confirmation_request":
            importlib.import_module(f"website.models.{module.name}")

    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        JWT_SECRET_KEY="ctc-revision-workflow-test-secret",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    app.register_blueprint(finance_bp, url_prefix="/api/finance")
    money_vault.register_money_vault_hooks(db)

    key = AESGCM.generate_key(bit_length=256)
    monkeypatch.setattr(money_vault, "kek_is_ready", lambda: request.param)
    monkeypatch.setattr(money_vault, "get_or_create_dek", lambda _tenant_id: key)
    monkeypatch.setattr("website.payroll_finance_facts.get_or_create_dek", lambda _tenant_id: key if request.param else None)
    monkeypatch.setattr("website.pii_crypto.tenant_crypto_revoked", lambda _tenant_id: False)
    monkeypatch.setattr(
        money_vault, "decrypt_with_tenant_deks",
        lambda _tenant_id, blob, aad: decrypt_bytes(key, blob, aad),
    )

    roles = {1: "Accounts", 2: "Finance", 3: "Engineering"}
    headers = {}
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        for admin_id, role in roles.items():
            email = f"{role.lower()}@example.test"
            db.session.add(Admin(
                id=admin_id, tenant_id=1, emp_id=f"EMP{admin_id}", email=email,
                first_name=role, emp_type=role, circle="NHQ", is_active=True,
                doj=date(2024, 1, 1),
            ))
            token = create_access_token(
                identity=str(admin_id),
                additional_claims={"email": email, "emp_type": role, "tenant_id": 1},
            )
            headers[role] = {"Authorization": f"Bearer {token}"}
        db.session.commit()
    yield app, headers["Accounts"], headers["Finance"]
    with app.app_context():
        db.drop_all()


def _revision(effective_from, basic_salary=30_000, special_allowance=5_000):
    return {
        "admin_id": 3,
        "effective_from": effective_from,
        "basic_salary": basic_salary,
        "dearness_allowance": 0,
        "hra_pct": 40,
        "special_allowance": special_allowance,
        "conveyance_allowance": 0,
        "medical_allowance": 0,
        "lta_allowance": 0,
        "variable_ctc_annual": 12_000,
        "revision_note": "Reviewed salary revision",
    }


def _stage(client, headers, revision):
    response = client.put("/api/accounts/ctc-breakup", json=revision, headers=headers)
    body = response.get_json()
    assert response.status_code == 200, body
    assert body["applied"] is False
    assert body["pending_request"]["status"] == "pending_finance"
    assert body["pending_request"]["payload"]["gross_salary"] > 0
    return body["pending_request"]["id"]


def _approve(client, headers, request_id):
    rows = client.get("/api/finance/ctc-approvals", headers=headers).get_json()["items"]
    version = next((r["review_version"] for r in rows if r["id"] == request_id), None)
    return client.post(
        f"/api/finance/ctc-approvals/{request_id}/decide", json={"action": "approve", "review_version": version}, headers=headers,
    )


def _history(client, headers):
    response = client.get("/api/accounts/ctc-breakup/history/3", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["history"]


def test_finance_publishes_calculated_amounts_and_marks_latest_publication(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    for effective, basic, allowance in (
        ("2026-01-01", 30_000, 5_000),
        ("2026-03-01", 34_000, 3_000),
        ("2026-02-01", 32_000, 0),
    ):
        payload = _revision(effective, basic, allowance)
        payload.update(hra=0, gross_salary=0, net_salary=0, annual_ctc_computed=0)
        request_id = _stage(client, accounts, payload)
        assert all(item["effective_from"] != effective for item in _history(client, accounts))
        approved = _approve(client, finance, request_id)
        assert approved.status_code == 200, approved.get_json()
        assert approved.get_json()["request"]["status"] == "approved"
        latest = next(item for item in _history(client, accounts) if item["is_latest_published"])
        assert latest["effective_from"] == effective
        assert latest["note"] == payload["revision_note"]
        snapshot = latest["snapshot"]
        assert snapshot["basic_salary"] > 0
        assert snapshot["hra"] == pytest.approx(snapshot["basic_salary"] * 0.4, abs=0.01)
        assert snapshot["special_allowance"] == snapshot["other_allowance"] == allowance
        assert snapshot["gross_salary"] == pytest.approx(snapshot["basic_salary"] + snapshot["hra"] + allowance, abs=0.01)
        assert snapshot["total_ctc_annual"] == pytest.approx(snapshot["annual_ctc_computed"] + 12_000)
        live = client.get("/api/accounts/ctc-breakup/3", headers=accounts).get_json()["ctc_breakup"]
        assert live["gross_salary"] == snapshot["gross_salary"]

    history = _history(client, accounts)
    assert [item["effective_from"] for item in history] == ["2026-03-01", "2026-02-01", "2026-01-01"]
    assert [item["is_latest_published"] for item in history] == [False, True, False]
    duplicate = _approve(client, finance, request_id)
    assert duplicate.status_code == 400, duplicate.get_json()
    assert _history(client, accounts) == history
    with app.app_context():
        assert resolve_ctc_snapshot_for_month(3, 2026, 3)["effective_from"] == "2026-03-01"


def test_invalid_ctc_leaves_prior_salary_and_history_intact(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    approved = _approve(client, finance, _stage(client, accounts, _revision("2026-01-01")))
    assert approved.status_code == 200, approved.get_json()
    original = _history(client, accounts)

    for override in ({"basic_salary": 0}, {"basic_salary": -1}, {"basic_salary": "NaN"},
                     {"effective_from": "2026-02-30"}, {"hra_pct": 999}, {"variable_ctc_annual": 10**12}):
        response = client.put(
            "/api/accounts/ctc-breakup", json={**_revision("2026-02-01"), **override}, headers=accounts,
        )
        assert response.status_code == 400, response.get_json()

    with app.app_context():
        row = CTCChangeRequest(
            tenant_id=1, admin_id=3, kind="employee_ctc", status="pending_finance",
            payload=_revision("2026-02-01", basic_salary=0), effective_from=date(2026, 2, 1),
        )
        db.session.add(row)
        db.session.flush()
        request_id = row.id
        db.session.commit()
    invalid = _approve(client, finance, request_id)
    assert invalid.status_code == 400, invalid.get_json()
    assert "greater than zero" in invalid.get_json()["message"]
    with app.app_context():
        assert db.session.get(CTCChangeRequest, request_id).status == "pending_finance"
    assert _history(client, accounts) == original
    live = client.get("/api/accounts/ctc-breakup/3", headers=accounts).get_json()["ctc_breakup"]
    assert live["gross_salary"] == original[0]["snapshot"]["gross_salary"]


def test_immediate_publish_uses_same_validation_and_snapshot(workflow, monkeypatch):
    app, accounts, _finance = workflow
    monkeypatch.setattr("website.ctc_approval_service.approval_settings", lambda: {
        "require_finance_approve_ctc": False,
    })
    client = app.test_client()
    invalid = client.put("/api/accounts/ctc-breakup", json=_revision("2026-01-01", 0), headers=accounts)
    assert invalid.status_code == 400
    assert not _history(client, accounts)
    response = client.put("/api/accounts/ctc-breakup", json=_revision("2026-01-01"), headers=accounts)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["applied"] is True
    snapshot = _history(client, accounts)[0]["snapshot"]
    assert response.get_json()["ctc_breakup"]["gross_salary"] == snapshot["gross_salary"] > 0


def test_payroll_earned_slices_and_cap():
    from website.commands.payroll_earnings import earned_amounts
    from website.ctc_revision_service import calendar_from_terms

    low = dict(gross_salary=90000, basic_salary=60000, epf_mode="min")
    high = dict(low, gross_salary=120000)
    terms = calendar_from_terms(date(2026, 11, 30),
                                {date(2026, 10, 1): low, date(2026, 11, 16): high})
    days = [{"date": day, "payable": 1} for day in list(terms)[6:]]
    actual = earned_amounts(terms, days)
    assert actual["gross"] == 87000
    assert actual["epf"] == 3000
    with pytest.raises(ValueError, match="Correct attendance"):
        earned_amounts(terms, days, 23)
    old = calendar_from_terms(date(2026, 6, 30), {date(2026, 6, 1): low})
    assert earned_amounts(old, [], 24)["epf"] == 1800
    assert earned_amounts(old, [], 0)["gross"] == 0
    transition = calendar_from_terms(date(2026, 9, 30), {date(2026, 6, 1): low})
    assert earned_amounts(transition, [], 30)["epf"] == 2360


def test_paid_and_projected_salary_do_not_overlap(workflow):
    from website.models.monthly_payroll import MonthlyPayroll
    from website.payroll_tax_basis import annual_basis
    from website.payroll_tds_service import recalculate_payroll_tds_for_financial_year
    from website.form16_service import build_quarterly_tds_schedule

    app, accounts, finance = workflow
    client = app.test_client()
    req = _stage(client, accounts, _revision("2026-04-01", 105000, 50000))
    assert _approve(client, finance, req).status_code == 200
    gross = _history(client, accounts)[0]["snapshot"]["gross_salary"]
    with app.app_context():
        for m in range(4, 13):
            db.session.add(MonthlyPayroll(admin_id=3, month_num=m, month=str(m), year="2026",
                status="paid", gross_salary_for_month=gross, tds_final=12000,
                statutory_bonus_final=10000 if m == 12 else 0))
        draft = MonthlyPayroll(admin_id=3, month_num=1, month="January", year="2027",
            status="draft", gross_salary_for_month=100000, arrears_gross_final=15000,
            leave_encashment_final=5000, reimbursement_final=7000, tds_final=99999)
        db.session.add(draft)
        db.session.commit()
        ledger = annual_basis(3, "2026-27", date(2026, 12, 20))
        assert ledger["gross"] == pytest.approx(gross * 12 + 10000)
        assert ledger["deducted"] == 108000
        assert ledger["remaining"] == ["2027-01", "2027-02", "2027-03"]
        assert annual_basis(3, "2026-27", date(2027, 1, 31), current=draft)["gross"] == pytest.approx(
            gross * 11 + 130000)
        assert recalculate_payroll_tds_for_financial_year(3, "2026-27") == 1
        assert draft.tds_final == 99999 and draft.tds_computed is not None
        assert build_quarterly_tds_schedule(3, "2026-27")[2]["gross_salary"] == pytest.approx(gross * 3 + 10000)
    res = client.post("/api/accounts/tds/projection", headers=accounts, json=dict(
        admin_id=3, financial_year="2026-27", as_of="2026-12-20", projection_mode="payroll_ready"))
    assert res.status_code == 200, res.get_json()
    projection = res.get_json()["projection"]
    assert projection["income"]["projected_annual_gross"] == pytest.approx(12 * gross + 10000)
    assert projection["tds"]["remaining_months"] == 3


def _open_prior_months(client, accounts, finance, until, gross, tds=0):
    for number in range(4, until):
        payload = dict(emp_id="EMP3", period=f"2026-{number:02}", gross=gross,
                       pf=3000, pt=200, tds=tds, reason="Verified payroll register")
        res = client.post("/api/accounts/payroll/openings", headers=accounts, json=payload)
        assert res.status_code == 200, res.get_json()
        queue = "/api/finance/payroll/openings"
        item = client.get(queue, headers=finance).get_json()["items"][0]
        decision = dict(action="approve", id=item["id"], review_version=item["review_version"])
        res = client.post(queue, headers=finance, json=decision)
        assert res.status_code == 200, res.get_json()


def test_saved_days_recalculate_and_draft_save_never_collects_loans(workflow, monkeypatch):
    from website.models.employee_salary_loan import EmployeeSalaryLoan
    app, accounts, finance = workflow
    client = app.test_client()
    for eff, basic in [("2026-04-01", 100000), ("2027-02-01", 140000)]:
        req = _stage(client, accounts, _revision(eff, basic, 50000))
        assert _approve(client, finance, req).status_code == 200
    with app.app_context():
        gross = resolve_ctc_snapshot_for_month(3, 2026, 12)["gross_salary"]
        db.session.add(EmployeeSalaryLoan(admin_id=3, principal_amount=1000, emi_monthly=100, balance_remaining=1000))
        db.session.commit()
    url = "/api/accounts/payroll/"
    period = dict(month="December", year="2026")
    res = client.post(url+"list", headers=accounts, json=dict(period, admin_ids=[3]))
    assert res.status_code == 200, res.get_json()
    for _ in range(2):
        res = client.put(url+"deductions-update", headers=accounts, json=dict(period,
            admin_id=3, actual_working_days=25, apply_loan_balance=True, reimbursement_final=500,
            loan_recovery_final=100, leave_encashment_final=3000, arrears_gross_final=2000))
        assert res.status_code == 200, res.get_json()
        row = res.get_json()["payroll"]
        assert row["gross_salary_for_month"] == pytest.approx(gross * 25/31, abs=0.01)
        assert row["epf_final"] == 3000
        assert row["lwf_final"] == 25
        assert row["net_salary_final"] == pytest.approx(row["gross_salary_for_month"] + 5500
            - 3000 - 25 - 100 - row["ptax_final"] - row["tds_final"])
    with app.app_context():
        assert EmployeeSalaryLoan.query.first().balance_remaining == 1000
    denied = client.put(url+"deductions-update", headers=accounts, json=dict(period, admin_id=3, epf_final=99))
    assert denied.status_code == 400
    from website.models.payroll_batch import PayrollBatch, PayrollBatchMember
    from website.models.monthly_payroll import MonthlyPayroll
    from website import payroll_batch_service
    from website.payroll_tds_service import recalculate_payroll_tds_for_financial_year, settled_rows
    with app.app_context():
        payroll = MonthlyPayroll.query.filter_by(admin_id=3).one()
        batch = PayrollBatch(tenant_id=1, circle="NHQ", emp_type="Engineering", month_num=12,
                             status="pending_finance", submitted_by_admin_id=1, **period)
        batch.members.append(PayrollBatchMember(payroll_id=payroll.id, admin_id=3))
        db.session.add(batch)
        db.session.commit()
        bid = batch.id
        assert not payroll_batch_service.employee_paid_payroll_query(3).all()
        assert not settled_rows(3, "2026-27")
        assert recalculate_payroll_tds_for_financial_year(3, "2026-27") == 0
    monkeypatch.setattr(payroll_batch_service, "write_generated_payslip_pdf", lambda *_: "test-only.pdf")
    monkeypatch.setattr("website.Accounts.send_payslip_uploaded_email", lambda *_: (True, None))
    path = f"/api/accounts/payroll-batches/{bid}/generate-payslips"
    assert client.post(path, headers=accounts, json={"confirm_salary_credited": True}).status_code == 409
    with app.app_context():
        from website.models.employee_accounts import EmployeeAccounts
        db.session.add(EmployeeAccounts(admin_id=3, pan="ABCDE1234F"))
        db.session.commit()
    queue = f"/api/finance/payroll-batches/{bid}"
    version = client.get(queue, headers=finance).get_json()["review_version"]
    decision = {"action":"approve", "review_version":version}
    monkeypatch.setattr("website.email.send_payroll_batch_decision_email", lambda **kw: None)
    assert client.post(queue+"/decide", headers=finance, json={}).status_code == 409
    assert client.post(queue+"/decide", headers=finance, json=dict(decision,review_version="stale")).status_code == 409
    missing = client.post(queue+"/decide", headers=finance, json=decision)
    assert missing.status_code == 409 and "missing payroll" in missing.get_json()["message"]
    _open_prior_months(client, accounts, finance, 12, gross)
    approval = client.post(queue+"/decide", headers=finance, json=decision)
    assert approval.status_code == 200, approval.get_json()
    assert client.post(queue+"/decide", headers=finance, json=decision).status_code == 409
    missing_ref = client.post(path, headers=accounts, json={"confirm_salary_credited": True})
    assert missing_ref.status_code == 409 and "reference" in missing_ref.get_json()["message"]
    from datetime import datetime
    monkeypatch.setattr("website.finance_controls.utc_now", lambda: datetime(2027,1,2))
    invalid = client.post(path, headers=accounts, json={"confirm_salary_credited": True,
        "payment_reference": "TEST-2026", "payment_date": "2020-01-01"})
    assert invalid.status_code == 409 and "before" in invalid.get_json()["message"]
    response = client.post(path, headers=accounts, json={"confirm_salary_credited": True,
        "payment_reference": "TEST-2026", "payment_date": "2027-01-01"})
    assert response.status_code == 200, response.get_json()
    assert client.post(path, headers=accounts, json={"confirm_salary_credited": True}).status_code == 409
    report = client.get("/api/finance/payroll/reconciliation?month=2026-12", headers=finance)
    assert report.status_code == 200, report.get_json()
    line = report.get_json()["items"][0]
    assert line["credited"] and line["ytd_tds"] == pytest.approx(line["payroll_tds"])
    assert "warning" not in line and line["annual_tax"] > 0 and "pan" not in line
    assert client.post(f"/api/accounts/payroll-batches/{bid}/return", headers=accounts,
                       json={"reason":"Too late"}).status_code == 409
    with app.app_context():
        assert EmployeeSalaryLoan.query.first().balance_remaining == 900
        assert len(settled_rows(3, "2026-27")) == 9
        assert payroll_batch_service.employee_paid_payroll_query(3).one().admin_id == 3
        assert not payroll_batch_service.employee_paid_payroll_query(2).all()


def test_employee_cannot_manage_company_salary_rules(workflow):
    app, _, _ = workflow
    with app.app_context():
        token = create_access_token(identity="3", additional_claims={
            "email": "engineering@example.test", "emp_type": "Engineering", "tenant_id": 1})
    headers = {"Authorization": f"Bearer {token}"}
    client = app.test_client()
    for verb, resource in (("GET", ""), ("PUT", ""), ("GET", "/recalc-candidates"), ("POST", "/adopt-pack")):
        response = client.open("/api/accounts/ctc-policy" + resource, method=verb, headers=headers)
        assert response.status_code == 403


def test_automatic_structure_can_be_reviewed_and_published(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    payload = dict(admin_id=3, automatic=True, annual_ctc=600000, hra_pct=40, variable_ctc_annual=50000,
                   effective_from="2026-12-01", month="2026-12", ptax_state="MH")
    res = client.post("/api/accounts/ctc-breakup/reverse-calculate", json=payload, headers=accounts)
    assert res.status_code == 200, res.get_json()
    data = res.get_json()["data"]
    assert data["computed"]["fixed_ctc_annual"] == pytest.approx(600000, abs=1)
    changed = {**payload, **data["inputs"], "annual_ctc": 650000}
    assert client.put("/api/accounts/ctc-breakup", json=changed, headers=accounts).status_code == 400
    request_id = _stage(client, accounts, {**payload, **data["inputs"]})
    assert _approve(client, finance, request_id).status_code == 200
    snapshot = _history(client, accounts)[0]["snapshot"]
    assert snapshot["total_ctc_annual"] == pytest.approx(650000, abs=1)
    path = "/api/accounts/ctc-policy/recalc-candidates"
    impact = client.get(path + "?summary=1", headers=accounts).get_json()
    assert impact == {"success": True, "count": len(client.get(path, headers=accounts).get_json()["candidates"])}
    policy_path = "/api/accounts/ctc-policy"
    pack = client.get(policy_path, headers=accounts).get_json()["policy"]["statutory"]["active_pack"]
    adopt = policy_path + "/adopt-pack"
    assert client.post(adopt, headers=accounts, json={"pack_id": "outdated"}).status_code == 409
    response = client.post(adopt, headers=accounts, json={"pack_id": pack["id"], "include_recalc": True})
    assert response.status_code == 200, response.get_json()
    assert not response.get_json()["applied"]
    with app.app_context():
        pending = CTCChangeRequest.query.filter_by(kind="statutory_adopt").one()
        assert len(pending.to_dict()["payload"]["recalc_admin_ids"]) == impact["count"]

def test_approved_declaration_sync_and_final_proof(workflow, monkeypatch):
    from website import tax_declaration_service as declarations
    from website import payroll_tds_service as tax
    from website.models.employee_tax_declaration import EmployeeTaxDeclaration
    from website.models.monthly_payroll import MonthlyPayroll
    app, accounts, finance = workflow
    client = app.test_client()
    monkeypatch.setattr(declarations, "_require_employee_sensitive", lambda _: None)
    monkeypatch.setattr(declarations, "_notify_declaration_tds_impact", lambda *_: None)
    monkeypatch.setattr(declarations.tds_cfg, "declaration_deadline_payload", lambda *_: {"is_open": True})
    with app.app_context():
        token = create_access_token(identity="3", additional_claims={
            "email": "engineering@example.test", "emp_type": "Engineering", "tenant_id": 1})
    employee = {"Authorization": f"Bearer {token}"}
    request_id = _stage(client, accounts, _revision("2026-04-01", 100000, 50000))
    assert _approve(client, finance, request_id).status_code == 200
    base = "/api/accounts/"
    period = dict(month="December", year="2026")
    assert client.post(base+"payroll/list", headers=accounts, json=dict(period, admin_ids=[3])).status_code == 200
    res = client.put(base+"payroll/deductions-update", headers=accounts, json=dict(period, admin_id=3, actual_working_days=28))
    assert res.status_code == 200, res.get_json()
    before = res.get_json()["payroll"]["tds_computed"]
    path = base + "tax-declaration/self"
    payload = dict(financial_year="2026-2027", tax_regime="New Tax Regime", submit=True,
                   regime_declaration_accepted=True, new_regime_acknowledged=True,
                   final_declaration_accepted=True, declaration_place="Pune")
    line = dict(section_code="OTHER_INCOME", item_code="BANK_INTEREST")
    for amount in (-1, "Infinity", "NaN", "bad"):
        bad = dict(payload, items=[dict(line, amount=amount)])
        assert client.post(path, headers=employee, json=bad).status_code == 400
    res = client.post(path, headers=employee, json=dict(payload, items=[dict(line, amount=100000)]))
    assert res.status_code == 200, res.get_json()
    did = res.get_json()["declaration"]["id"]
    review = base + f"tax-declarations/{did}/review"
    assert client.post(review, headers=accounts, json={"action": "verify"}).status_code == 200
    with app.app_context():
        assert EmployeeTaxDeclaration.query.one().financial_year == "2026-27"
        assert tax.resolved_tds_inputs_for_payroll(3, "2026-27")["other_income"] == 0
    with monkeypatch.context() as failure:
        failure.setattr(tax, "recalculate_payroll_tds_for_financial_year", lambda *_: 1 / 0)
        assert client.post(review, headers=finance, json={"action": "approve"}).status_code == 409
    with app.app_context():
        assert EmployeeTaxDeclaration.query.one().status == "verified"
    res = client.post(review, headers=finance, json={"action": "approve"})
    assert res.status_code == 200, res.get_json()
    with app.app_context():
        assert tax.resolved_tds_inputs_for_payroll(3, "2026-2027")["other_income"] == 100000
        assert MonthlyPayroll.query.one().tds_computed > before
    final = path + "/final-proof"
    for actual in (None, -10, "bad"):
        bad = dict(payload, items=[dict(line, final_amount=actual)])
        assert client.post(final, headers=employee, json=bad).status_code == 400
    res = client.post(final, headers=employee, json=dict(payload, items=[dict(line, final_amount=0)]))
    assert res.status_code == 200, res.get_json()
    for actor, action in ((accounts, "verify"), (finance, "approve")):
        response = client.post(review.replace("/review", "/final-proof-review"), headers=actor, json={"action": action})
        assert response.status_code == 200, response.get_json()
    with app.app_context():
        assert MonthlyPayroll.query.one().tds_computed == before
        assert tax.resolved_tds_inputs_for_payroll(3, "2026-27")["declaration_source"]["tds_basis"] == "final"
    req = _stage(client, accounts, _revision("2026-12-01", 120000, 50000))
    changed = _approve(client, finance, req)
    assert changed.status_code == 200, changed.get_json()
    with app.app_context():
        payroll = MonthlyPayroll.query.one()
        assert payroll.actual_working_days == 28
        assert payroll.ctc_gross_salary == resolve_ctc_snapshot_for_month(3, 2026, 12)["gross_salary"]
        assert payroll.tds_computed > before


def test_legacy_year_and_conflicts(workflow):
    from website.models.employee_tax_declaration import EmployeeTaxDeclaration
    from website.payroll_tds_service import resolved_tds_inputs_for_payroll
    app, accounts, _ = workflow
    with app.app_context():
        db.session.add(EmployeeTaxDeclaration(admin_id=3, financial_year="2026-2027", status="approved",
                       tax_regime="old", section_80c_extra=90000, previous_employer_tds=18000,
                       previous_employer_taxable=320000))
        db.session.commit()
        inputs = resolved_tds_inputs_for_payroll(3, "2026-27")
        assert inputs["section_80c_extra"] == 90000
        assert inputs["previous_employer_tds"] == 18000
        assert inputs["previous_employer_taxable"] == 320000
        db.session.add(EmployeeTaxDeclaration(admin_id=3, financial_year="2026-27", status="draft"))
        db.session.commit()
        with pytest.raises(ValueError, match="Duplicate"):
            resolved_tds_inputs_for_payroll(3, "2026-2027")
    res = app.test_client().get("/api/accounts/tax-declarations?financial_year=2026-2027", headers=accounts)
    assert len(res.get_json()["declarations"]) == 2


def test_hr_override_indian_tax_year_boundary():
    from website.tax_regime_service import override_for_year

    profile = {"tax_regime_override": "old", "tax_regime_override_at": "2026-03-31T18:30:00Z"}
    assert override_for_year(profile, "2025-26") is None
    assert override_for_year(profile, "2026-2027") == "old"
    assert override_for_year(profile, "2027-28") is None
    profile["tax_regime_override_at"] = None
    assert override_for_year(profile, "2026-27") is None



def test_finance_payment_separation_history_and_replay(workflow, monkeypatch):
    from website.models.expense import ExpenseClaimHeader, ExpenseLineItem
    from website.models.fnf_settlement import FnfSettlement
    from website.models.finance_event import FinanceEvent
    from website.secure_file_service import authorize_upload_access

    app, accounts, finance = workflow
    client = app.test_client()
    today = date.today()
    with app.app_context():
        for owner in (2, 3):
            claim = ExpenseClaimHeader(id=owner, admin_id=owner, employee_name="Test", emp_id=str(owner),
                email="employee@example.test", designation="Staff", project_name="Project",
                country_state="MH", travel_from_date=today, travel_to_date=today)
            claim.expenses.append(ExpenseLineItem(sr_no=1, date=today, purpose="Rail", amount=200,
                currency="INR", status="Approved", Attach_file=f"expenses/{owner}.pdf"))
            db.session.add(claim)
        db.session.add(FnfSettlement(id=1, admin_id=3, snapshot={"earnings":{"total":7000},"deductions":{"total":0}}, net_payable=7000,
            separation_date=today, last_working_day=today, created_by_admin_id=1))
        db.session.add(FinanceEvent(kind="claim", record_id=3, action="verified", tenant_id=2, actor_id=7))
        db.session.commit()
    receipt = dict(action="paid", payment_date=today.isoformat(), payment_reference="TEST-REF-1")
    payout = "/api/finance/expense-claims/{}/payout"
    verify = "/api/accounts/expense-claims/3/verify"
    assert client.post(payout.format(2), headers=finance, json=receipt).status_code == 409
    assert client.post(payout.format(3), headers=finance, json=receipt).status_code == 409
    assert client.post(verify, headers=finance).status_code == 403
    assert client.post(verify, headers=accounts).status_code == 200
    assert client.post(verify, headers=accounts).status_code == 409
    page = client.get("/api/accounts/expense-claims?page=1&q=Project&month_year="+today.strftime("%Y-%m"), headers=finance).get_json()
    assert not page["has_more"]
    assert next(c for c in page["claims"] if c["id"] == 3)["accounts_verified"]
    assert client.post(payout.format(3), headers=finance, json={"action":"hold"}).status_code == 409
    assert client.post(payout.format(3), headers=finance, json={"action":"hold","reason":"Check bill"}).status_code == 200
    assert client.post(payout.format(3), headers=finance, json=receipt).status_code == 200
    assert client.post(payout.format(3), headers=finance, json=receipt).status_code == 409
    pay = "/api/finance/fnf/1/paid"
    state = "/api/accounts/payroll/fnf-settlements/1"
    assert client.post(pay, headers=finance, json=receipt).status_code == 400
    assert client.patch(state, headers=accounts, json={"status":"paid"}).status_code == 403
    assert client.patch(state, headers=accounts, json={"status":"finalized"}).status_code == 200
    assert client.post(pay, headers=finance, json=receipt).status_code == 400
    with app.app_context():
        assert db.session.get(FnfSettlement, 1).status == "finalized"
    monkeypatch.setattr(importlib.import_module("website.exit_interview_service"),
                        "send_fnf_paid_documents_to_employee", lambda *a, **kw: True)
    assert client.post(pay, headers=finance, json=dict(receipt, payment_reference="TEST-REF-2")).status_code == 200
    assert client.patch(state, headers=accounts, json={"status":"draft"}).status_code == 403
    assert client.post(pay, headers=finance, json=receipt).status_code == 409
    history = client.get("/api/finance/history", headers=finance).get_json()["items"]
    assert [r["action"] for r in history] == ["paid", "finalized", "paid", "hold", "verified"]
    assert client.get("/api/finance/history", headers=accounts).status_code == 403
    with app.test_request_context():
        worker = db.session.get(Admin, 3)
        assert not authorize_upload_access(worker, "expenses/2.pdf", {})[0]
        assert authorize_upload_access(worker, "expenses/3.pdf", {})[0]


def test_finance_stale_ctc_and_missing_decision(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    rid = _stage(client, accounts, _revision("2026-04-01"))
    url = f"/api/finance/ctc-approvals/{rid}/decide"
    row = client.get("/api/finance/ctc-approvals", headers=finance).get_json()["items"][0]
    assert client.post(url, headers=finance, json={}).status_code == 400
    assert client.post(url, headers=finance, json={"action":"reject","review_version":row["review_version"]}).status_code == 400
    assert rid == _stage(client, accounts, _revision("2026-04-01", 50000))
    stale = client.post(url, headers=finance, json={"action":"approve","review_version":row["review_version"]})
    assert stale.status_code == 400
    assert "out of date" in stale.get_json()["message"]
    assert _approve(client, finance, rid).status_code == 200



def test_finance_settlement_filters_and_pdf(workflow):
    from io import BytesIO
    from pypdf import PdfReader
    from website.models.fnf_settlement import FnfSettlement
    from website.models.finance_event import FinanceEvent
    app, accounts, finance = workflow
    client = app.test_client()
    with app.app_context():
        db.session.add(Tenant(id=2, name="Other", slug="other", plan="enterprise", status="active"))
        db.session.add(Admin(id=4, tenant_id=2, emp_id="EMP4", first_name="Other", email="other@example.test"))
        for i in range(1, 18):
            day = date(2026, 3 if i == 16 else 4, 1)
            db.session.add(FnfSettlement(
                id=i, admin_id=4 if i == 17 else 3, last_working_day=day, separation_date=day,
                status={12:"draft", 13:"paid", 14:"superseded"}.get(i, "finalized"),
                net_payable=0 if i in (1, 15) else 100,
                snapshot={"earnings": {"total": 0 if i == 1 else 100, "pending_salary": 0 if i == 1 else 80,
                                       "leave_encashment": {"total_encashment": 0 if i == 1 else 20}},
                          "deductions": {"total": 150 if i == 15 else 0, "loan_recovery": 150 if i == 15 else 0}}))
        db.session.add(FinanceEvent(kind="settlement", record_id=13, tenant_id=1, actor_id=2,
                                    action="paid", reference="REF123", payment_date=date(2026,4,2)))
        db.session.commit()
    def listing(queue, **filters):
        res = client.get("/api/finance/fnf", headers=finance,
                         query_string=dict(queue=queue, financial_year="2026-2027", **filters))
        assert res.status_code == 200, res.get_json()
        return res.get_json()

    first = listing("pending", q="engine")
    assert first["has_more"] and [r["id"] for r in first["settlements"]] == list(range(11, 1, -1))
    second = listing("pending", page=2, q="EMP3")
    assert not second["has_more"] and [r["id"] for r in second["settlements"]] == [1]
    assert listing("pending", q="%")["settlements"] == []
    assert [r["id"] for r in listing("drafts")["settlements"]] == [12]
    assert [r["recovery"] for r in listing("recovery")["settlements"]] == [50]
    assert listing("history")["settlements"][0]["payment"]["reference"] == "REF123"
    assert client.get("/api/finance/fnf/13/pdf", headers=finance).data.startswith(b"%PDF")
    pdf = client.get("/api/finance/fnf/15/pdf", headers=finance)
    text = PdfReader(BytesIO(pdf.data)).pages[0].extract_text()
    for label in ("Pending salary", "80.00", "Leave encashment", "20.00", "Loan recovery", "Recovery due: Rs. 50.00"):
        assert label in text
    assert client.get("/api/finance/fnf/17/pdf", headers=finance).status_code == 404
    assert client.get("/api/finance/fnf/13/pdf").status_code == 401
    assert client.get("/api/finance/fnf?queue=bad", headers=finance).status_code == 400
    assert client.get("/api/finance/fnf?financial_year=bad", headers=finance).status_code == 400


def test_finance_settlement_preview_integrity_and_duplicate_exit(workflow):
    app, accounts, finance = workflow
    client = app.test_client()
    assert _approve(client, finance, _stage(client, accounts, _revision("2026-04-01"))).status_code == 200
    prefix = "/api/accounts/payroll/fnf-"
    fields = dict(admin_id=3, separation_date="2026-11-30", last_working_day="2026-11-30",
                  notice_recovery_days=1, include_cl_encashment=True)
    preview = client.post(prefix+"preview", headers=accounts, json=fields)
    assert preview.status_code == 200, preview.get_json()
    original = preview.get_json()["preview"]["settlement"]
    assert original["net_payable"] > 0
    path = prefix+"settlements"
    changed = dict(original, net_payable=1)
    assert client.post(path, headers=accounts, json=dict(fields, settlement=changed)).status_code == 409
    assert client.post(path, headers=accounts, json=dict(fields, pending_salary_days=-1)).status_code == 400
    saved = client.post(path, headers=accounts, json=dict(fields, settlement=original))
    assert saved.status_code == 201, saved.get_json()
    result = client.patch(path+"/"+str(saved.get_json()["settlement"]["id"]),
                      headers=accounts, json=dict(status="finalized"))
    assert result.status_code == 200
    assert client.get(path+"?queue=drafts", headers=accounts).get_json()["settlements"] == []
    assert client.get("/api/finance/fnf?page=1", headers=finance).get_json()["settlements"][0]["status"] == "finalized"
    # Simulate another draft that was already present before finalization.
    from website.models.fnf_settlement import FnfSettlement
    with app.app_context():
        db.session.add(FnfSettlement(admin_id=3, snapshot=original, net_payable=original["net_payable"],
            separation_date=date(2026,11,30), last_working_day=date(2026,11,30)))
        db.session.commit()
        duplicate = FnfSettlement.query.filter_by(status="draft").one().id
    assert client.get(path+"?queue=drafts", headers=accounts).get_json()["settlements"][0]["id"] == duplicate
    assert client.patch(path+"/"+str(duplicate), headers=accounts, json=dict(status="finalized")).status_code == 409
    assert client.post(path, headers=accounts, json=fields).status_code == 409

def test_opening_correction_and_history_gap(workflow):
    app, ac, fi = workflow
    client = app.test_client()
    submit = "/api/accounts/payroll/openings"
    queue = "/api/finance/payroll/openings"
    data = dict(period="2026-04", emp_id="EMP3", gross=100000, pf=1800, pt=200, tds=10000, reason="Register")
    for changes in [dict(tds=-1), dict(tds=100000), dict(pt="NaN"), dict(reason=""), dict(period="2028-01")]:
        assert client.post(submit, headers=ac, json=dict(data, **changes)).status_code == 409
    assert client.post(submit, headers=ac, json=data).status_code == 200
    assert client.post(submit, headers=ac, json=data).status_code == 409
    def decision():
        row = client.get(queue, headers=fi).get_json()["items"][0]
        return dict(id=row["id"], review_version=row["review_version"], action="approve")
    stale = decision()
    assert client.post(queue, headers=fi, json=dict(stale, action="reject")).status_code == 409
    assert client.post(queue, headers=fi, json=dict(stale, action="reject", reason="Check tax")).status_code == 200
    assert client.post(submit, headers=ac, json=dict(data, tds=9000)).status_code == 200
    assert client.post(queue, headers=fi, json=stale).status_code == 409
    corrected = decision()
    assert client.post(queue, headers=fi, json=corrected).status_code == 200
    assert client.post(queue, headers=fi, json=corrected).status_code == 409
    assert client.get(submit, headers=ac).get_json()["items"][0]["tds"] == 9000
    assert not client.get(queue, headers=fi).get_json()["items"]
    with app.app_context():
        db.session.add(Admin(id=4, tenant_id=1, emp_id="EMP4", first_name="New", emp_type="Engineering",
                             email="new@example.test", circle="NHQ", is_active=True, doj=date(2026,4,1)))
        db.session.commit()
    selection = dict(month="April", year="2026", admin_ids=[3, 4], circle="NHQ", emp_type="Engineering")
    rows = client.post("/api/accounts/payroll/list", headers=ac, json=selection).get_json()
    assert rows["opening_status"] == {"3": "approved"}
    assert [item["admin_id"] for item in rows["payrolls"]] == [4]
    assert client.get(queue, headers=ac).status_code == 403
    assert client.post(submit, headers=fi, json=data).status_code == 403
    if money_vault.kek_is_ready():
        from website.compensation_key_rotation import reencrypt_tenant_payloads
        from website.models.payroll_opening import PayrollOpening
        with app.app_context():
            row = PayrollOpening.query.one()
            assert row.snapshot.get("_sealed") and row.json_blob
            before = bytes(row.json_blob)
            assert reencrypt_tenant_payloads(1)["payroll_openings"] == 1
            db.session.commit()
            assert row.json_blob != before and row.snapshot.get("_sealed")
            assert row.amounts()["tds"] == 9000


def test_pay_review_and_exit_salary(workflow, monkeypatch):
    from website.models.employee_accounts import EmployeeAccounts
    from website import payroll_batch_service as service
    monkeypatch.setattr(service, "finance_mailbox_or_error", lambda: ("test@example.invalid", None))
    monkeypatch.setattr(service, "write_generated_payslip_pdf", lambda *_: "fake.pdf")
    monkeypatch.setattr("website.Accounts.send_payroll_batch_finance_request_email", lambda **kw: None)
    monkeypatch.setattr("website.email.send_payroll_batch_decision_email", lambda **kw: None)
    monkeypatch.setattr("website.Accounts.send_payslip_uploaded_email", lambda *args: (True, None))
    app, ac, fi = workflow
    client = app.test_client()
    with app.app_context():
        db.session.add(EmployeeAccounts(admin_id=3, pan="ABCDE1234F"))
        db.session.commit()
    a, f = "/api/accounts/", "/api/finance/"
    def post(path, data, status=200):
        res = client.post(path, headers=fi if path.startswith(f) else ac, json=data)
        assert res.status_code == status, res.get_json()
        return res.get_json()
    req = _stage(client, ac, _revision("2026-04-01", 100000, 50000))
    assert _approve(client, fi, req).status_code == 200
    period = dict(month="April", year="2026")
    selection = dict(period, admin_ids=[3], circle="NHQ", emp_type="Engineering")
    assert client.post(a+"payroll/list", headers=ac, json=dict(selection, emp_type="Sales")).status_code in (400,409)
    batch = post(a+"payroll/list", selection)["batch"]
    path = "payroll-batches/"+str(batch["id"])
    def edit(**values):
        return client.put(a+"payroll/deductions-update", headers=ac, json=dict(period, admin_id=3, **values))
    assert edit(actual_working_days=31).status_code == 400
    assert edit(actual_working_days=28).status_code == 200
    assert edit(tds_final=0).status_code == 400
    assert edit(tds_final=0, override_reason="Register correction").status_code == 200
    exit_data = dict(admin_id=3, separation_date="2026-04-30", last_working_day="2026-04-30")
    settlements = a+"payroll/fnf-settlements"
    stale = post(settlements, exit_data, 201)["settlement"]
    assert stale["snapshot"]["earnings"]["pending_salary"] > 0
    for ids in ([], None, [3,3], [999]):
        post(a+path+"/submit", dict(include_admin_ids=ids), 409)
    post(a+path+"/submit", dict(include_admin_ids=[3]))
    def finalize(item):
        return client.patch(settlements+"/"+str(item["id"]), headers=ac, json=dict(status="finalized"))
    assert finalize(stale).status_code == 409
    detail = client.get(f+path, headers=fi).get_json()
    assert detail["members"][0]["exceptions"]
    decision = dict(action="approve", review_version=detail["review_version"])
    post(f+path+"/decide", dict(decision, reason="Checked"), 409)
    decision["acknowledge_overrides"] = True
    post(f+path+"/decide", decision, 409)
    post(f+path+"/decide", dict(decision, reason="Checked register"))
    receipt = dict(confirm_salary_credited=True, payment_reference="PAY-APR-01", payment_date="2026-04-29")
    post(a+path+"/generate-payslips", receipt, 409)
    post(a+path+"/generate-payslips", dict(receipt, payment_date="2026-04-30"))
    assert finalize(stale).status_code == 409
    fresh = post(settlements, dict(exit_data, pending_salary_days=30), 201)["settlement"]
    assert fresh["snapshot"]["earnings"]["pending_salary"] == 0
    assert finalize(fresh).status_code == 200
    assert not client.get(settlements+"?queue=drafts", headers=ac).get_json()["settlements"]
    assert fresh["net_payable"] == 0
    close = f+"fnf/"+str(fresh["id"])+"/paid"
    post(close, {}, 400)
    post(close, dict(reason="Salary already credited"))
    post(close, dict(reason="Replay"), 409)


def test_midmonth_revision_and_finalized_salary_block_stale_pay(workflow, monkeypatch):
    app, ac, fi = workflow
    client = app.test_client()
    monkeypatch.setattr("website.payroll_batch_service.finance_mailbox_or_error",
                        lambda: ("test@example.invalid", None))
    a = "/api/accounts/payroll/"
    req = _stage(client, ac, _revision("2026-04-01", 100000, 50000))
    assert _approve(client, fi, req).status_code == 200
    period = dict(year="2026", month="April")
    payload = dict(period, admin_ids=[3], circle="NHQ", emp_type="Engineering")
    batch = client.post(a+"list", headers=ac, json=payload).get_json()["batch"]
    submit = "/api/accounts/payroll-batches/"+str(batch["id"])+"/submit"
    assert client.put(a+"deductions-update", headers=ac,
                      json=dict(period, admin_id=3, actual_working_days=28)).status_code == 200
    req = _stage(client, ac, _revision("2026-04-16", 120000, 50000))
    assert _approve(client, fi, req).status_code == 200
    blocked = client.post(submit, headers=ac, json={})
    assert blocked.status_code == 409 and "attendance" in blocked.get_json()["message"]
    fields = dict(admin_id=3, separation_date="2026-04-30", last_working_day="2026-04-30")
    path = a+"fnf-settlements"
    saved = client.post(path, headers=ac, json=fields).get_json()["settlement"]
    assert client.patch(path+"/"+str(saved["id"]), headers=ac, json=dict(status="finalized")).status_code == 200
    blocked = client.post(submit, headers=ac, json={})
    assert blocked.status_code == 409 and "settlement" in blocked.get_json()["message"]
