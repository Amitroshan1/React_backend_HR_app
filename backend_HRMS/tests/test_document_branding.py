"""Company branding settings and original PDF bytes, across two tenants."""
import importlib
import json
import pkgutil
from datetime import date
from io import BytesIO
from types import SimpleNamespace

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from website import db, models as models_pkg
from website.datetime_utils import utc_now
from website.models.Admin_models import Admin, AuditLog
from website.models.company_setting import CompanySetting
from website.models.daily_checkout import DailyCheckoutRequest, EmployeeSignature
from website.models.tenant import Tenant
from website.tenant_context import register_tenant_guards, tenant_scope


@pytest.fixture()
def branding_app(tmp_path):
    from website.Admin import admin_bp

    for module in pkgutil.iter_modules(models_pkg.__path__):
        if module.name != "confirmation_request":
            importlib.import_module(f"website.models.{module.name}")
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        JWT_SECRET_KEY="document-branding-test-secret-32chars",
        UPLOADS_ROOT=str(tmp_path),
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(admin_bp, url_prefix="/api/admin")

    headers = {}
    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, name="Saffo Solution Technology", slug="default", plan="enterprise", status="active"),
            Tenant(id=2, name="Nimbus Ltd", slug="nimbus", plan="enterprise", status="active"),
        ])
        for admin_id, tenant_id, role in ((1, 1, "Admin"), (2, 2, "Admin"), (3, 2, "Engineering")):
            email = f"sample{admin_id}@example.test"
            db.session.add(Admin(id=admin_id, tenant_id=tenant_id, email=email, emp_type=role,
                                 emp_id=f"EMP{admin_id}", first_name=f"Sample {admin_id}",
                                 circle="NHQ", is_active=True, doj=date(2024, 1, 1)))
            token = create_access_token(identity=str(admin_id), additional_claims={
                "tenant_id": tenant_id, "email": email, "emp_type": role,
            })
            headers[admin_id] = {"Authorization": f"Bearer {token}"}
        db.session.commit()
    yield app, headers
    with app.app_context():
        db.drop_all()


URL = "/api/admin/document-branding"


def _image():
    blob = BytesIO()
    Image.new("RGBA", (120, 36), (24, 73, 105, 255)).save(blob, "PNG")
    blob.seek(0)
    return blob


def _form(client, headers, changes, *, preview=None, **files):
    body = {"settings": json.dumps(changes), **files}
    if preview:
        return client.post(f"{URL}/preview", headers=headers, data={**body, "kind": preview})
    return client.put(URL, headers=headers, data=body)


def _text(data):
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


def test_admin_previews_and_publishes_only_own_company(branding_app):
    app, headers = branding_app
    client = app.test_client()
    assert client.get(URL, headers=headers[3]).status_code == 403
    assert client.get(URL, headers=headers[1]).get_json()["branding"]["watermark_text"] == "SAFFO"
    defaults = client.get(URL, headers=headers[2]).get_json()["branding"]
    assert defaults["company_name"] == "Nimbus Ltd"
    assert defaults["watermark_mode"] == "off"

    changes = {
        "version": 0, "tenant_id": 1, "company_name": "Nimbus Payroll", "watermark_mode": "text",
        "watermark_text": "NIMBUS PRIVATE", "footer": "Nimbus payroll office", "signatory_name": "N. Manager",
    }
    preview = _form(client, headers[2], changes, preview="payslip", logo=(_image(), "logo.png"))
    assert preview.status_code == 200, preview.get_json()
    assert preview.headers["Cache-Control"] == "private, no-store"
    assert "Sample payslip" in _text(preview.data)
    assert "Nimbus Payroll" in _text(preview.data)
    assert client.get(URL, headers=headers[2]).get_json()["branding"]["version"] == 0

    bad = _form(client, headers[2], changes, logo=(BytesIO(b"not an image"), "logo.png"))
    assert bad.status_code == 400
    published = _form(client, headers[2], changes, logo=(_image(), "logo.png"), signature=(_image(), "sign.png"))
    assert published.status_code == 200, published.get_json()
    saved = published.get_json()["branding"]
    assert saved["version"] == 1 and saved["has_logo"] and saved["has_signature"]
    assert "signature_id" not in saved
    assert client.get(URL, headers=headers[1]).get_json()["branding"]["version"] == 0
    assert _form(client, headers[2], changes).status_code == 409
    assert _form(client, headers[2], {"version": 1, "watermark_mode": "logo", "remove_logo": True}).status_code == 400
    with app.app_context():
        row = CompanySetting.query.filter_by(tenant_id=2).one()
        assert row.updated_by_admin_id == 2 and row.updated_at is not None
        assert AuditLog.query.filter_by(action="DOCUMENT_BRANDING_PUBLISHED v1", target_email="tenant:2").count() == 1


def test_payslip_and_acknowledgement_use_document_owner_and_keep_issued_bytes(branding_app, tmp_path):
    from website.daily_checkout.pdf_service import generate_document
    from website.daily_checkout.service import DOC_ACCEPTANCE
    from website.payroll_batch_service import write_generated_payslip_pdf

    app, headers = branding_app
    client = app.test_client()
    saved = _form(client, headers[2], {
        "version": 0, "company_name": "Nimbus Payroll", "address": "14 North Street",
        "registration": "Registration N-12", "footer": "Nimbus footer", "watermark_mode": "text",
        "watermark_text": "NIMBUS PRIVATE", "signatory_name": "N. Manager", "signatory_title": "Accounts Lead",
    }, logo=(_image(), "logo.png"), signature=(_image(), "sign.png"))
    assert saved.status_code == 200, saved.get_json()

    payroll = SimpleNamespace(month="November", year="2026", actual_working_days=22,
                              gross_salary_for_month=50_000, arrears_gross_final=0, statutory_bonus_final=0,
                              epf_final=0, ptax_final=0, esic_final=0, lwf_final=0, tds_final=0,
                              net_salary_final=50_000)
    with app.app_context(), tenant_scope(1):
        owner = db.session.get(Admin, 3)
        slip_path = tmp_path / write_generated_payslip_pdf(payroll, owner)
        slip = slip_path.read_bytes()
        for expected in ("Nimbus Payroll", "14 North Street", "NIMBUS PRIVATE", "N. Manager", "Accounts Lead", "Nimbus footer"):
            assert expected in _text(slip)
        assert len(PdfReader(BytesIO(slip)).pages) == 1
        assert len(PdfReader(BytesIO(slip)).pages[0].images) >= 1
        assert "SAFFO" not in _text(slip)

        signature_file = "sample-signature.png"
        (tmp_path / signature_file).write_bytes(_image().getvalue())
        request = DailyCheckoutRequest(request_code="DC-NIMBUS", requester_admin_id=3,
                                       requester_emp_id_snapshot="EMP3", requester_name_snapshot="Example Employee",
                                       requested_hw_type="Laptop", expected_return_at=utc_now())
        from website.models.daily_checkout import DailyCheckoutAssignment
        borrower = EmployeeSignature(admin_id=3, version=1, file_path=signature_file)
        issuer = EmployeeSignature(admin_id=2, version=1, file_path=signature_file)
        db.session.add_all([request, borrower, issuer])
        db.session.flush()
        request.assignment = DailyCheckoutAssignment(asset_unit_id=1, assigned_by_admin_id=2,
            fulfillment_json=dict(issuer_signature_id=issuer.id, borrower_signature_id=borrower.id,
                                  accepted_at=utc_now().isoformat()))
        db.session.commit()
        request_id = request.id
        document = generate_document(request_id, DOC_ACCEPTANCE)
        acknowledgement_path = tmp_path / document.file_path
        acknowledgement = acknowledgement_path.read_bytes()
        assert "Nimbus Payroll" in _text(acknowledgement)
        assert "NIMBUS PRIVATE" in _text(acknowledgement)
        assert "Example Employee" in _text(acknowledgement)
        assert "N. Manager" not in _text(acknowledgement)

    assert _form(client, headers[2], {"version": 1, "company_name": "Nimbus Updated"}).status_code == 200
    with app.app_context():
        assert (tmp_path / generate_document(request_id, DOC_ACCEPTANCE).file_path).read_bytes() == acknowledgement
        assert slip_path.read_bytes() == slip
        replacement = tmp_path / write_generated_payslip_pdf(payroll, db.session.get(Admin, 3))
        assert "Nimbus Updated" in _text(replacement.read_bytes())


def test_pdf_watermark_applies_once_per_rendered_page_and_leaves_download_unchanged(branding_app):
    from website.document_branding import DocumentBranding
    from website.pdf_watermark import install_page_watermark, send_download_file

    app, _headers = branding_app
    buf = BytesIO()
    pdf = canvas.Canvas(buf)
    branding = DocumentBranding("Example", watermark_mode="text", watermark_text="EXAMPLE ORIGINAL")
    install_page_watermark(pdf, branding=branding)
    install_page_watermark(pdf, branding=branding)
    for content in ("First page", "Second page"):
        pdf.drawString(50, 700, content)
        pdf.showPage()
    pdf.save()
    payload = buf.getvalue()
    pages = PdfReader(BytesIO(payload)).pages
    assert len(pages) == 2
    assert all(page.extract_text().count("EXAMPLE ORIGINAL") == 1 for page in pages)

    with app.test_request_context():
        response = send_download_file(data=payload, download_name="original.pdf")
        response.direct_passthrough = False
        assert response.get_data() == payload
