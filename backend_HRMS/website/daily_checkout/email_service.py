"""Day-use email sending via Zepto outbox rows."""

from __future__ import annotations

from html import escape

from flask import current_app

from ..datetime_utils import utc_now
from ..company_mailbox import company_mailbox
from ..email import send_email_via_zeptomail
from ..models.daily_checkout import DailyCheckoutOutbox, DailyCheckoutRequest
from .pdf_service import _accessory_rows, _admin_name_by_id, _dash, _device_rows, _fmt_dt
from .service import _add_event, _request_tenant_id


def _e(value):
    return escape(str(value if value not in (None, "") else "—"))


def _detail_table(rows):
    cells = "".join(
        f'<tr><th align="left">{_e(label)}</th><td>{_e(value)}</td></tr>'
        for label, value in rows
    )
    return f'<table cellpadding="6">{cells}</table>'


def _device_tables(assignment):
    blocks = []
    for index, device in enumerate(_device_rows(assignment), start=1):
        blocks.append(
            f"<p><strong>Device {index}</strong></p>"
            + _detail_table([
                ("Project name", device["project"]),
                ("Code", device["code"]),
                ("IMEI number", device["imei"]),
            ])
        )
    accessories = _accessory_rows(assignment)
    if accessories:
        items = "".join(
            f"<li>{_e(acc['description'])} × {_e(acc['quantity'])}"
            f"{(' — ' + _e(acc['comment'])) if acc['comment'] != '—' else ''}</li>"
            for acc in accessories
        )
        blocks.append(f"<p><strong>Accessories</strong></p><ul>{items}</ul>")
    return "".join(blocks) or "<p>Device details are not available for this request.</p>"


def _handover_table(row, *, received_by):
    assignment = row.assignment
    return _detail_table([
        ("Request", row.request_code),
        ("Employee", f"{_dash(row.requester_name_snapshot)} ({_dash(row.requester_emp_id_snapshot)})"),
        ("Assigned by", _admin_name_by_id(assignment.assigned_by_admin_id if assignment else None)),
        ("Received by", received_by),
        ("Assigned on", _fmt_dt(assignment.assigned_at) if assignment else "—"),
        ("Expected return", _fmt_dt(row.expected_return_at)),
    ])


def send_outbox_row(item: DailyCheckoutOutbox):
    row = DailyCheckoutRequest.query.get(item.request_id)
    item.attempts = int(item.attempts or 0) + 1
    if not row:
        item.status = "failed"
        item.last_error = "Request missing"
        return

    employee = (row.requester_email_snapshot or "").strip()
    managers = [e for e in (row.manager_emails_snapshot or []) if e]
    request_tenant = _request_tenant_id(row.id)
    it_mailbox = (
        company_mailbox("ZEPTO_CC_IT", request_tenant)
        or company_mailbox("EMAIL_IT", request_tenant)
        or ""
    ).strip()
    sender = current_app.config.get("ZEPTO_SENDER_EMAIL")
    code = row.request_code
    hw = row.requested_hw_type
    items_summary = (item.payload_json or {}).get("items_summary") or hw
    name = row.requester_name_snapshot or "Employee"
    event = item.event_code
    assignment = row.assignment
    ret = row.return_row

    if event == "REQUEST_CREATED":
        to_email = it_mailbox or employee
        cc = list(managers)
        if employee and employee.lower() != (to_email or "").lower():
            cc.append(employee)
        subject = f"Loan assets request {code}"
        body = (
            f"<p>{_e(name)} requested loan assets: <strong>{_e(items_summary)}</strong> ({_e(code)}).</p>"
            f"<p>Open the IT Loan assets inbox to approve.</p>"
        )
    elif event == "REJECTED":
        to_email = employee
        cc = list(managers)
        if it_mailbox:
            cc.append(it_mailbox)
        reason = (row.rejection_reason or (item.payload_json or {}).get("reason") or "").strip()
        subject = f"Loan assets request {code} rejected"
        body = (
            f"<p>Dear {_e(name)},</p>"
            f"<p>Your loan assets request <strong>{_e(code)}</strong> was rejected.</p>"
            f"<p>Reason: {_e(reason or '—')}</p>"
        )
    elif event == "ASSIGNED":
        to_email = employee
        cc = list(managers)
        if it_mailbox:
            cc.append(it_mailbox)
        subject = f"Loan assets assigned — {code}"
        body = (
            f"<p>Dear {_e(name)},</p>"
            f"<p>The loan assets listed below have been issued to you against request "
            f"<strong>{_e(code)}</strong>.</p>"
            f"{_device_tables(assignment)}"
            f"{_handover_table(row, received_by=_dash(name))}"
            f"<p>Please collect the device(s), open Loan assets, and acknowledge receipt "
            f"to download the Acceptance PDF. Return the items by the expected return time.</p>"
            f"<p>Regards,<br>IT Services</p>"
        )
    elif event == "RETURN_REQUESTED":
        to_email = it_mailbox or employee
        cc = list(managers)
        if employee and employee.lower() != (to_email or "").lower():
            cc.append(employee)
        subject = f"Loan assets return requested — {code}"
        body = (
            f"<p>{_e(name)} has requested return of the loan assets against request "
            f"<strong>{_e(code)}</strong>.</p>"
            f"{_device_tables(assignment)}"
            f"{_handover_table(row, received_by='Pending IT receipt')}"
            f"<p>Please verify each device in the IT Loan assets inbox and complete the return inspection.</p>"
            f"<p>Regards,<br>IT Services</p>"
        )
    elif event == "RETURNED":
        to_email = employee
        cc = list(managers)
        if it_mailbox:
            cc.append(it_mailbox)
        received_by = _admin_name_by_id(ret.received_by_admin_id if ret else None)
        subject = f"Loan assets returned — {code}"
        body = (
            f"<p>Dear {_e(name)},</p>"
            f"<p>The loan assets issued against request <strong>{_e(code)}</strong> "
            f"have been received and the return is complete.</p>"
            f"{_device_tables(assignment)}"
            f"{_handover_table(row, received_by=received_by)}"
            f"<p>Condition on return: {_e(_dash(ret.condition_in) if ret else '—')}</p>"
            f"<p>No further action is required. Please download the Return PDF from Loan assets if needed.</p>"
            f"<p>Regards,<br>IT Services</p>"
        )
    elif event == "OVERDUE":
        to_email = employee
        cc = list(managers)
        if it_mailbox:
            cc.append(it_mailbox)
        subject = f"Loan asset overdue — {code}"
        body = f"<p>Dear {_e(name)},</p><p>Loan assets request <strong>{_e(code)}</strong> is overdue for return. Please return the asset to IT today.</p>"
    else:
        item.status = "failed"
        item.last_error = f"Unknown event {event}"
        return

    if not to_email:
        item.status = "failed"
        item.last_error = "No recipient"
        return

    ok, msg = send_email_via_zeptomail(
        sender_email=sender,
        subject=subject,
        body=body,
        recipient_email=to_email,
        cc_emails=cc or None,
        from_name="Loan assets",
    )
    if ok:
        item.status = "sent"
        item.sent_at = utc_now()
        item.last_error = None
        _add_event(row.id, "EMAIL_SENT", role="system", payload={"event_code": event, "to": to_email})
    else:
        item.status = "failed" if item.attempts >= 5 else "pending"
        item.last_error = str(msg)[:500]
        current_app.logger.warning("Day-use email failed %s %s: %s", code, event, msg)
