"""Tenant-scoped celebration outbox, with an atomic claim before contacting ZeptoMail."""
import base64
from datetime import date, datetime, timedelta, timezone
from html import escape
from io import BytesIO
import json
import re

from flask import current_app
from PIL import Image
from pypdf import PdfReader
from werkzeug.utils import secure_filename

from . import db, email, hr_celebrations
from .datetime_utils import IST, isoformat_api, utc_now
from .document_branding import load_document_branding
from .models.Admin_models import Admin
from .models.celebration_wish import CelebrationWish as Wish
from .models.emp_detail_models import Employee
from .models.tenant import Tenant
from .module_access import describe_access
from .tenant_context import admin_tenant_clause, BLOCKED_TENANT_STATUSES

STYLES = {
    "Classic": ("#e5f7ee", "#006756", "✦"),
    "Modern": ("#122641", "#a7f3d0", "★"),
    "Floral": ("#fff0f3", "#982e56", "✿"),
}


def file_limit():
    return min(5 * 1024 * 1024, int(current_app.config.get("WISH_ATTACHMENT_BYTES", 3 * 1024 * 1024)))


def _encoded(data):
    return base64.b64encode(data).decode("ascii")


def _uploads(files):
    if len(files) > 3:
        raise ValueError("Attach up to three files.")
    remaining = file_limit()
    result = []
    for upload in files:
        name = secure_filename(upload.filename or "")
        content = upload.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0 or not content or len(name) > 150:
            raise ValueError("Check file sizes and names before sending.")
        ext = name.rpartition(".")[2].lower()
        try:
            if ext == "pdf" and content.startswith(b"%PDF-"):
                reader = PdfReader(BytesIO(content), strict=True)
                if reader.is_encrypted or not reader.pages:
                    raise ValueError
                mime = "application/pdf"
            else:
                with Image.open(BytesIO(content)) as image:
                    if (image.format != {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG"}.get(ext)
                            or image.width * image.height > 20000000):
                        raise ValueError
                    mime = Image.MIME[image.format]
                    image.verify()
        except Exception as exc:
            raise ValueError("Use valid PNG, JPG or unencrypted PDF files.") from exc
        result.append(dict(name=name, content=_encoded(content), mime_type=mime))
    return result


def can_send(actor):
    return bool(actor and actor.is_active is not False and not actor.is_exited
                and describe_access(actor)["modules"]["hr"]["effective"] in ("role", "manage"))


def _employee(tid, employee_id, day):
    row = (db.session.query(Admin, Employee.name, Employee.dob)
           .outerjoin(Employee, Employee.admin_id == Admin.id)
           .filter(admin_tenant_clause(tid), Admin.id == employee_id,
                   Admin.is_active.isnot(False), Admin.is_exited.isnot(True)).first())
    if not row:
        return None
    admin, name, dob = row
    address = (admin.email or "").strip()
    if not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", address):
        return None

    def matches(value):
        return bool(value and (value.month, value.day) == (day.month, day.day))

    years = day.year - admin.doj.year if matches(admin.doj) and admin.doj.year < day.year else 0
    if not years and not matches(dob):
        return None
    return dict(employee_id=employee_id, recipient=name or admin.first_name or admin.emp_id or "Team member",
                address=address, occasion=day, birthday=matches(dob), years=years)


def _personalize(text, person):
    years = person["years"]
    milestone = f"{years} year{'s' if years != 1 else ''}"
    event = ("birthday and work anniversary" if years else "birthday") if person["birthday"] else "work anniversary"
    values = dict(name=person["recipient"], occasion=event, years=milestone)
    return re.sub(r"\{(name|occasion|years)\}", lambda m: values[m[1]], text)


def prepare(tid, actor, form, files):
    try:
        targets = json.loads(form.get("recipients", "[]"))
    except ValueError:
        targets = None
    if not isinstance(targets, list) or not 1 <= len(targets) <= 10:
        raise ValueError("Select 1 to 10 celebrations.")
    template = form.get("template", "")
    if template not in STYLES:
        raise ValueError("Select a card design.")
    today = hr_celebrations.today_ist()
    clock = form.get("time", "")
    now = utc_now()
    items = []
    for target in targets:
        if not isinstance(target, dict) or type(target.get("id")) is not int:
            raise ValueError("Invalid recipient.")
        try:
            day = date.fromisoformat(str(target.get("date")))
            due = (datetime.combine(day, datetime.strptime(clock, "%H:%M").time(), tzinfo=IST)
                   .astimezone(timezone.utc).replace(tzinfo=None)) if clock else now
        except ValueError as exc:
            raise ValueError("Invalid celebration date or time.") from exc
        if not today <= day <= today + timedelta(days=7) or (not clock and day != today) or due < now:
            raise ValueError("Select a future time on the celebration date (IST).")
        person = _employee(tid, target["id"], day)
        if not person or person["address"] != target.get("email"):
            raise ValueError("Recipient or celebration changed. Refresh the list.")
        subject = _personalize(form.get("subject", "").strip(), person)
        body = _personalize(form.get("message", "").strip(), person)
        if not subject or len(subject) > 180 or not subject.isprintable() or not body or len(body) > 2000:
            raise ValueError("Check the subject (180 characters) and message (2,000 characters).")
        items.append(Wish(**person, tenant_id=tid, sender_id=actor.id, sender=actor.first_name or actor.email,
                          subject=subject, message=body, template=template, due_at=due, reserved=True,
                          status="scheduled" if clock else "queued"))
    attachments = _uploads(files)
    payload = json.dumps(attachments) if attachments else None
    for item in items:
        item.filenames = [a["name"] for a in attachments]
        item.attachments = payload
    return items


def summary(row):
    return dict(id=row.id, employee_id=row.employee_id, name=row.recipient, date=row.occasion.isoformat(),
                email=row.address, birthday=row.birthday, years=row.years, status=row.status,
                sender=row.sender, subject=row.subject, message=row.message, template=row.template,
                filenames=row.filenames, due=isoformat_api(row.due_at), updated=isoformat_api(row.updated_at))


def add_status(tid, items):
    if not items:
        return
    rows = Wish.query.filter(Wish.tenant_id == tid, Wish.reserved.is_(True),
                             Wish.employee_id.in_([p["id"] for p in items]),
                             Wish.occasion.in_([date.fromisoformat(p["date"]) for p in items]))
    lookup = {(row.employee_id, row.occasion.isoformat()): summary(row) for row in rows}
    for person in items:
        wish = lookup.get((person["id"], person["date"]))
        if wish:
            person["wish"] = wish


def branding(tid):
    brand = load_document_branding(tid)
    return dict(company=brand.company_name, logo=_encoded(brand.logo) if brand.logo else None)


def _send(row):
    brand = branding(row.tenant_id)
    bg, ink, mark = STYLES[row.template]
    logo = '<img src="cid:company-logo" alt="" width="88"><br>' if brand["logo"] else ""
    inline = [dict(cid="company-logo", content=brand["logo"], mime_type="image/png")] if logo else None
    message = escape(row.message).replace("\n", "<br>")
    html = f"""<div style="max-width:560px;margin:auto;text-align:center;font-family:Arial,sans-serif;
        border:1px solid #dce8e5;border-radius:18px;background:white;color:#14253a">
        <div style="padding:28px;background:{bg};color:{ink};border-radius:18px 18px 0 0">
        <div style="font-size:32px">{mark}</div><h1 style="font-size:24px">{escape(row.subject)}</h1>
        <strong>{escape(row.recipient)}</strong></div>
        <p style="text-align:left;line-height:1.6;padding:8px 24px">{message}</p>
        <div style="padding:16px">{logo}{escape(brand["company"])}</div></div>"""
    return email.send_email_via_zeptomail(
        current_app.config.get("ZEPTO_SENDER_EMAIL"), row.subject, html, row.address,
        attachments=json.loads(row.attachments or "[]"), inline_images=inline,
        text_body=row.message + "\n\n" + brand["company"])


def deliver(tid, wish_id):
    now = utc_now()
    claim = Wish.query.filter(Wish.tenant_id == tid, Wish.id == wish_id,
                              Wish.status.in_(["scheduled", "queued"]), Wish.due_at <= now)
    if not claim.update(dict(status="sending", updated_at=now), synchronize_session=False):
        db.session.rollback()
        return
    db.session.commit()
    row = Wish.query.filter_by(tenant_id=tid, id=wish_id).one()
    state = "failed"
    try:
        actor = Admin.query.filter(admin_tenant_clause(tid), Admin.id == row.sender_id).first()
        person = _employee(tid, row.employee_id, row.occasion)
        tenant = db.session.get(Tenant, tid)
        if (tenant and tenant.status.lower() not in BLOCKED_TENANT_STATUSES and can_send(actor)
                and row.occasion == hr_celebrations.today_ist() and person
                and all(getattr(row, k) == v for k, v in person.items())):
            state = "unknown"
            ok, reason = _send(row)
            if ok:
                state = "sent"
            elif reason != "Unexpected error while sending email":
                state = "failed"
    except Exception:
        current_app.logger.exception("Celebration delivery failed for wish %s", wish_id)
        db.session.rollback()
    row.status = state
    row.updated_at = utc_now()
    row.attachments = None
    if state == "failed":
        row.reserved = None
    db.session.commit()


def deliver_due(tid):
    # Never retry an ambiguous provider response automatically.
    now = utc_now()
    Wish.query.filter(Wish.tenant_id == tid, Wish.status == "sending",
                      Wish.updated_at < now - timedelta(minutes=10)).update(
        dict(status="unknown", attachments=None, updated_at=now), synchronize_session=False)
    ids = (db.session.query(Wish.id).filter(Wish.tenant_id == tid,
           Wish.status.in_(["scheduled", "queued"]), Wish.due_at <= now)
           .order_by(Wish.due_at, Wish.id).limit(50).all())
    db.session.commit()
    for (wish_id,) in ids:
        deliver(tid, wish_id)
    return len(ids)
