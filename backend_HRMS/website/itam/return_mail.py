"""One durable delivery per return event and address, committed alongside the request."""
from datetime import timedelta
from html import escape
from urllib.parse import quote

from flask import current_app

from .. import db, email
from ..company_mailbox import company_mailbox
from ..datetime_utils import format_ist_display, utc_now
from ..manager_utils import find_manager_contact, get_manager_emails
from ..models.it_models import ITAssetReturnRequest, ITReturnMail
from ..models.tenant import Tenant
from ..tenant_context import tenant_scope

MAX_ATTEMPTS = 5


def _message(row, actor, company, role):
    employee = row.requester_admin
    exchange = row.request_type == "replacement"
    kind = "replacement" if exchange else "return"
    status = {"pending": "submitted", "awaiting_stock": "awaiting stock"}.get(row.status, row.status)
    subject = f"[{row.request_code}] Asset {kind} {status}"
    name = employee.first_name or employee.emp_id or "Employee"
    greeting = {"employee": name, "it": "IT Team", "hr": "HR Team", "manager": "Manager"}[role]
    details = [
        ("Employee", f"{name} ({row.requester_emp_id or employee.emp_id})"),
        ("Request", row.request_code),
        ("Original asset", row.original_label or row.asset_name),
        ("Quantity", row.quantity),
        ("Updated", format_ist_display() + " IST"),
    ]
    if row.status == "pending":
        if role == "it":
            details.append(("Reported issue" if exchange else "Reason", row.reason))
        next_step = ("Please review the request in IT Management and coordinate handover with the employee."
                     if role == "it" else "IT will review the request. The current assignment remains active.")
    else:
        details.append(("Processed by", actor.first_name or actor.emp_id or "IT Services"))
        if row.status == "approved":
            next_step = ("Please coordinate the exchange with IT. The original device remains assigned until handover."
                         if exchange else "Please arrange physical handover with IT. The assignment remains active until receipt.")
        elif row.status == "awaiting_stock":
            next_step = "IT will arrange the exchange when a compatible device is available. The original assignment remains active."
        elif row.status == "rejected":
            details.append(("Decision reason", row.rejection_reason))
            next_step = "The assignment is unchanged. Please contact IT with the request reference for clarification."
        elif exchange:
            details.append(("Replacement assigned", row.replacement_label))
            next_step = "IT confirmed receipt of the original device and assigned the replacement. Please verify the new device in My Assets."
        else:
            next_step = "IT confirmed receipt and updated the employee’s assignment. No further action is required."
        if role != "employee" and row.status in ("approved", "completed"):
            next_step = ("The assignment remains active until physical handover." if row.status == "approved"
                         else "IT confirmed the handover and updated the employee’s asset records.")
    rows = "".join(
        f'<tr><th align="left">{label}</th><td>{escape(str(value or "—"))}</td></tr>'
        for label, value in details
    )
    base = (current_app.config.get("BASE_URL") or "").rstrip("/")
    link = ""
    if base.startswith(("https://", "http://")) and role in ("employee", "it"):
        path = "/it/return-requests" if role == "it" else "/it/employee/" + quote(str(row.requester_emp_id), safe="")
        link = f'<p><a href="{escape(base + path)}">{"Return Requests" if role == "it" else "My Assets"}</a></p>'
    outcome = {
        "pending": "has been submitted for IT review",
        "awaiting_stock": "is awaiting a compatible replacement",
        "completed": "has been completed",
        "approved": "has been approved",
        "rejected": "has been declined",
    }[row.status]
    body = (
        f"<p>Dear {escape(greeting)},</p><p>Asset {kind} request <strong>{escape(row.request_code)}</strong> "
        f"{outcome}.</p>"
        f'<table cellpadding="6">{rows}</table><p>{next_step}</p>{link}'
        f"<p>Regards,<br>IT Services<br>{escape(company)}</p>"
    )
    return subject, body


def queue_return_mail(row, actor):
    db.session.flush()
    tid = row.tenant_id or actor.tenant_id
    employee = row.requester_admin
    if employee.tenant_id != tid or actor.tenant_id != tid:
        raise ValueError("Return contacts must belong to the request company.")
    managers = get_manager_emails(find_manager_contact(employee), exclude_email=employee.email)
    recipients = [
        ("it", [company_mailbox("EMAIL_IT", tid)]),
        ("employee", [employee.email]),
        ("manager", managers),
        ("hr", [company_mailbox("EMAIL_HR", tid)]),
    ]
    if row.status != "pending":
        recipients.append(("it", [actor.email]))
    company = db.session.get(Tenant, tid).name or "IT"
    seen = set()
    missing = []
    for role, addresses in recipients:
        valid = {value.strip().lower() for value in addresses
                 if value and "@" in value and len(value.strip()) <= 254}
        if not valid:
            missing.append(role.upper() if role in ("it", "hr") else role)
            current_app.logger.warning("Missing %s contact for tenant %s return %s", role, tid, row.id)
        for address in valid - seen:
            subject, body = _message(row, actor, company, role)
            db.session.add(ITReturnMail(
                tenant_id=tid, request_id=row.id, event=row.status,
                recipient=address, subject=subject, body=body,
            ))
            seen.add(address)
    if missing:
        row.mail_warning = "Missing email for " + ", ".join(sorted(set(missing)))


def deliver_due(limit=30):
    """Claim each message with a lease so concurrent workers skip it and crashes recover."""
    ids = db.session.query(ITReturnMail.id).filter(
        ITReturnMail.next_attempt <= utc_now(), ITReturnMail.sent_at.is_(None),
    ).order_by(ITReturnMail.id).limit(limit).all()
    for (mail_id,) in ids:
        now = utc_now()
        claimed = ITReturnMail.query.filter(
            ITReturnMail.id == mail_id, ITReturnMail.next_attempt <= now,
            ITReturnMail.sent_at.is_(None),
        ).update({ITReturnMail.next_attempt: now + timedelta(minutes=5),
                  ITReturnMail.attempts: ITReturnMail.attempts + 1}, synchronize_session=False)
        db.session.commit()
        if not claimed:
            continue
        mail = db.session.get(ITReturnMail, mail_id)
        sent = False
        try:
            with tenant_scope(mail.tenant_id):
                sent, _ = email.send_email_via_zeptomail(
                    sender_email=current_app.config.get("ZEPTO_SENDER_EMAIL"),
                    subject=mail.subject, body=mail.body, recipient_email=mail.recipient,
                )
        except Exception:
            current_app.logger.exception("Return mail %s delivery failed", mail_id)
        if sent:
            mail.sent_at = utc_now()
            mail.next_attempt = None
            mail.body = ""
        elif mail.attempts >= MAX_ATTEMPTS:
            mail.next_attempt = None
            ITAssetReturnRequest.query.filter_by(id=mail.request_id, tenant_id=mail.tenant_id).update({
                ITAssetReturnRequest.mail_warning: "Email delivery failed. Contact the system administrator."
            })
            current_app.logger.error("Return mail %s exhausted retries for company %s", mail_id, mail.tenant_id)
        else:
            mail.next_attempt = utc_now() + timedelta(minutes=2 ** (mail.attempts - 1))
        db.session.commit()
