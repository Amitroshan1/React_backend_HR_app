"""Tenant-owned branding and private assets for issued documents."""
from __future__ import annotations

import json
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from . import company_settings, db
from .models.Admin_models import AuditLog
from .models.company_setting import CompanySetting, DocumentBrandingAsset
from .models.tenant import Tenant
from .tenant_context import DEFAULT_TENANT_ID

NAMESPACE = "document_branding"
MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_FIELDS = ("logo", "signature")
TEXT_LIMITS = {
    "company_name": 120,
    "address": 244,
    "registration": 90,
    "footer": 120,
    "watermark_text": 48,
    "signatory_name": 80,
    "signatory_title": 80,
}


@dataclass(frozen=True)
class DocumentBranding:
    company_name: str
    address: str = ""
    registration: str = ""
    footer: str = ""
    watermark_mode: str = "off"
    watermark_text: str = ""
    signatory_name: str = ""
    signatory_title: str = ""
    logo: bytes | None = None
    signature: bytes | None = None


def _defaults(tenant_id, registered_name):
    settings = {field: "" for field in TEXT_LIMITS}
    settings.update(company_name=registered_name, watermark_mode="off", version=0)
    if tenant_id == DEFAULT_TENANT_ID and registered_name.casefold() == "saffo solution technology":
        settings.update(
            address="405, A Wing, 4th Floor\nTechnocity TTC Indl Area, Mhape\nNavi Mumbai",
            registration="CIN: AAP-6504",
            watermark_mode="text",
            watermark_text="SAFFO",
        )
    return settings


def _public(settings):
    return {
        **{field: settings[field] for field in (*TEXT_LIMITS, "version", "watermark_mode")},
        **{f"has_{kind}": bool(settings.get(f"{kind}_id")) for kind in IMAGE_FIELDS},
    }


def get_branding_settings(tenant):
    return _public({**_defaults(tenant.id, tenant.name), **(company_settings.stored_settings(NAMESPACE, tenant.id) or {})})


def _read_assets(tenant_id, settings):
    asset_ids = {kind: settings.get(f"{kind}_id") for kind in IMAGE_FIELDS}
    ids = [value for value in asset_ids.values() if value is not None]
    if not ids:
        return {}
    assets = {row.kind: row for row in DocumentBrandingAsset.query.filter(
        DocumentBrandingAsset.tenant_id == tenant_id,
        DocumentBrandingAsset.id.in_(ids),
    )}
    return {kind: row.png for kind, row in assets.items() if row.id == asset_ids.get(kind)}


def _branding(settings, images):
    return DocumentBranding(
        **{field: settings[field] for field in TEXT_LIMITS},
        watermark_mode=settings["watermark_mode"], **images,
    )


def load_document_branding(tenant_id, *, include_assets=True):
    if tenant_id is None or not company_settings.available():
        return DocumentBranding("Employer")
    name = company_settings.company_name(tenant_id) or "Employer"
    settings = {**_defaults(tenant_id, name), **(company_settings.stored_settings(NAMESPACE, tenant_id) or {})}
    images = _read_assets(tenant_id, settings) if include_assets or settings["watermark_mode"] == "logo" else {}
    return _branding(settings, images)


def _validated_image(upload, kind):
    data = upload.stream.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError(f"The {kind} image must be 2 MB or smaller.")
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in {"PNG", "JPEG"} or image.width * image.height > 4_194_304:
                raise ValueError
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError
            clean = ImageOps.exif_transpose(image).convert("RGBA")
            clean.thumbnail((640, 320))
            clean.info.clear()
            buf = BytesIO()
            clean.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError(f"Upload a valid PNG or JPEG {kind} image of up to 4 megapixels.") from exc


def prepare_branding(tenant, current, changes, files):
    if not isinstance(changes, dict):
        raise ValueError("Provide document branding settings.")
    settings = dict(current)
    for field, limit in TEXT_LIMITS.items():
        value = changes.get(field, current[field])
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be {limit} characters or fewer.")
        settings[field] = "\n".join(" ".join(line.split()) for line in value.strip().splitlines()) if field == "address" else " ".join(value.split())
    settings["company_name"] = settings["company_name"] or tenant.name
    if len(settings["address"].splitlines()) > 3:
        raise ValueError("Use up to three address lines.")
    mode = changes.get("watermark_mode", current["watermark_mode"])
    if mode not in ("off", "text", "logo"):
        raise ValueError("Choose a watermark mode.")
    if mode == "text" and not settings["watermark_text"]:
        raise ValueError("Enter the watermark text.")
    settings["watermark_mode"] = mode

    uploads = {}
    for kind in IMAGE_FIELDS:
        upload = files.get(kind)
        if upload and upload.filename:
            uploads[kind] = _validated_image(upload, kind)
        elif changes.get(f"remove_{kind}") is True:
            settings.pop(f"{kind}_id", None)
    images = {**_read_assets(tenant.id, settings), **uploads}
    if mode == "logo" and not images.get("logo"):
        raise ValueError("Upload a logo to use it as a watermark.")
    if images.get("signature") and not settings["signatory_name"]:
        raise ValueError("Enter the payslip signatory name before using a signature image.")
    return settings, uploads, _branding(settings, images)


def publish_branding(tenant, actor, changes, files):
    # The tenant row also serializes the first publish before a settings row exists.
    db.session.query(Tenant.id).filter_by(id=tenant.id).with_for_update().one()
    row = CompanySetting.query.filter_by(tenant_id=tenant.id, namespace=NAMESPACE).first()
    current = {**_defaults(tenant.id, tenant.name), **(json.loads(row.data) if row else {})}
    if not isinstance(changes, dict) or changes.get("version") != current["version"]:
        raise BrandingVersionConflict("Branding changed since you opened this page. Reload before publishing.")
    settings, uploads, _ = prepare_branding(tenant, current, changes, files)
    for kind, png in uploads.items():
        asset = DocumentBrandingAsset(tenant_id=tenant.id, kind=kind, png=png)
        db.session.add(asset)
        db.session.flush()
        settings[f"{kind}_id"] = asset.id
    settings["version"] += 1
    db.session.add(AuditLog(
        action=f"DOCUMENT_BRANDING_PUBLISHED v{settings['version']}",
        performed_by=actor.email,
        target_email=f"tenant:{tenant.id}",
    ))
    company_settings.save_settings(NAMESPACE, tenant.id, settings, admin_id=actor.id)
    return _public(settings)


class BrandingVersionConflict(ValueError):
    pass


def preview_branding(tenant, changes, files, kind):
    if kind not in ("payslip", "acknowledgement"):
        raise ValueError("Choose a document type to preview.")
    current = {**_defaults(tenant.id, tenant.name), **(company_settings.stored_settings(NAMESPACE, tenant.id) or {})}
    _, _, branding = prepare_branding(tenant, current, changes, files)
    from .pdf_watermark import install_page_watermark

    buf = BytesIO()
    pdf = canvas.Canvas(buf, pagesize=A4)
    pdf.setTitle("Document branding preview")
    install_page_watermark(pdf, A4, branding=branding)
    width, height = A4
    y = draw_document_header(pdf, width, height - 38, branding) - 28
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawCentredString(width / 2, y, "Sample payslip" if kind == "payslip" else "Sample asset acknowledgement")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(48, y - 30, "Preview only. This sample contains no employee data.")
    if kind == "payslip":
        draw_payslip_signatory(pdf, width - 48, y - 116, branding)
    else:
        pdf.drawString(48, y - 116, "Employee signature")
        pdf.drawRightString(width - 48, y - 116, "IT department signature")
    draw_document_footer(pdf, width, branding)
    pdf.save()
    buf.seek(0)
    return buf


def _fit_font(pdf, text, font, size, width):
    text_width = pdf.stringWidth(text, font, size)
    pdf.setFont(font, size if text_width <= width else size * width / text_width)


def draw_document_header(pdf, width, y, branding, *, extra_lines=()):
    pdf.saveState()
    if branding.logo:
        pdf.drawImage(ImageReader(BytesIO(branding.logo)), 36, y - 35, 70, 48, preserveAspectRatio=True, mask="auto")
    max_width = width - (224 if branding.logo else 88)
    _fit_font(pdf, branding.company_name, "Helvetica-Bold", 16, max_width)
    pdf.drawCentredString(width / 2, y, branding.company_name)
    for line in (*branding.address.splitlines(), branding.registration, *extra_lines):
        if line:
            y -= 12
            _fit_font(pdf, line, "Helvetica", 9, max_width)
            pdf.drawCentredString(width / 2, y, line)
    pdf.restoreState()
    return y - 14


def draw_document_footer(pdf, width, branding, *, y=16):
    if branding.footer:
        pdf.saveState()
        _fit_font(pdf, branding.footer, "Helvetica", 8, width - 88)
        pdf.drawCentredString(width / 2, y, branding.footer)
        pdf.restoreState()


def draw_payslip_signatory(pdf, right, y, branding):
    pdf.saveState()
    name = f"For {branding.company_name}"
    _fit_font(pdf, name, "Helvetica-Bold", 10, 238)
    pdf.drawRightString(right, y, name)
    if branding.signatory_name:
        y -= 13
        _fit_font(pdf, branding.signatory_name, "Helvetica", 10, 238)
        pdf.drawRightString(right, y, branding.signatory_name)
        y -= 12
        title = branding.signatory_title or "Authorised Signatory"
        _fit_font(pdf, title, "Helvetica", 9, 238)
        pdf.drawRightString(right, y, title)
        if branding.signature:
            pdf.drawImage(ImageReader(BytesIO(branding.signature)), right - 120, y + 31, 120, 32,
                          preserveAspectRatio=True, anchor="e", mask="auto")
    pdf.restoreState()
