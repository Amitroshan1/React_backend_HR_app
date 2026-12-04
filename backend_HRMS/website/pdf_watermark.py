"""Watermark newly rendered PDFs and serve existing downloads unchanged."""
from __future__ import annotations

import mimetypes
import os
from io import BytesIO

from flask import send_file
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader


def install_page_watermark(c, pagesize=A4, *, tenant_id=None, branding=None) -> None:
    """Place one tenant watermark behind the content on each generated page."""
    if getattr(c, "_tenant_watermark_installed", False):
        return
    if branding is None:
        from .document_branding import load_document_branding
        from .tenant_context import get_current_tenant_id

        if tenant_id is None:
            tenant_id = get_current_tenant_id(default=None)
        branding = load_document_branding(tenant_id, include_assets=False)
    if branding.watermark_mode == "off":
        return
    if branding.watermark_mode == "text" and not branding.watermark_text:
        return
    if branding.watermark_mode == "logo" and not branding.logo:
        return

    width, height = pagesize
    form = "CompanyDocumentWatermark"
    c.beginForm(form, 0, 0, width, height)
    c.saveState()
    c.setFillAlpha(0.11)
    if branding.watermark_mode == "logo":
        c.drawImage(ImageReader(BytesIO(branding.logo)), width * .2, height * .35,
                    width * .6, height * .3, preserveAspectRatio=True, mask="auto")
    else:
        c.setFillColorRGB(0.14, 0.26, 0.32)
        text = branding.watermark_text
        measured = c.stringWidth(text, "Helvetica-Bold", 46)
        c.setFont("Helvetica-Bold", min(46, width * .8 * 46 / max(measured, 1)))
        c.translate(width / 2, height / 2)
        c.rotate(35)
        c.drawCentredString(0, 0, text)
    c.restoreState()
    c.endForm()

    original_show = c.showPage

    def show_page():
        # A form emits one page command. Move it behind the document content.
        c.doForm(form)
        c._code.insert(0, c._code.pop())
        original_show()

    c.showPage = show_page
    c._tenant_watermark_installed = True


def install_employee_watermark(c, admin_id, pagesize=A4):
    from . import db
    from .models.Admin_models import Admin
    from .tenant_context import tenant_id_for_admin

    owner = db.session.get(Admin, admin_id)
    if owner is not None:
        install_page_watermark(c, pagesize, tenant_id=tenant_id_for_admin(owner))


def is_pdf_bytes(data: bytes) -> bool:
    return bool(data) and data[:5] == b"%PDF-"


def is_pdf_download(name: str = "", mimetype: str = "") -> bool:
    if (mimetype or "").lower() == "application/pdf":
        return True
    return (name or "").lower().endswith(".pdf")


# Backward-compatible alias used by older download routes
is_pdf_filename = is_pdf_download


def send_download_file(
    *,
    path: str | None = None,
    data: bytes | None = None,
    buffer: BytesIO | None = None,
    download_name: str = "download",
    mimetype: str | None = None,
    as_attachment: bool = True,
):
    """Serve the original bytes of an already-issued or uploaded file."""
    if buffer is not None:
        buffer.seek(0)
        payload = buffer.read()
    elif data is not None:
        payload = data
    elif path:
        with open(path, "rb") as fh:
            payload = fh.read()
        if not download_name or download_name == "download":
            download_name = os.path.basename(path)
    else:
        raise ValueError("path, data, or buffer is required")

    mime = mimetype or ("application/pdf" if is_pdf_bytes(payload) else mimetypes.guess_type(download_name)[0])
    mime = mime or "application/octet-stream"
    return send_file(
        BytesIO(payload),
        mimetype=mime,
        as_attachment=as_attachment,
        download_name=download_name,
    )
