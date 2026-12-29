"""Day-use email sending via Zepto outbox rows."""

from __future__ import annotations

from html import escape

from flask import current_app

from ..datetime_utils import utc_now
from ..company_mailbox import company_mailbox
from ..email import send_email_via_zeptomail
from ..models.daily_checkout import DailyCheckoutOutbox, DailyCheckoutRequest
from .pdf_service import _accessory_rows, _admin_name_by_id, _dash, _device_rows, _fmt_dt
from .service import _add_event, _normalize_items, _request_tenant_id

_SIGN_OFF = "<p>Regards,<br>IT Services</p>"
_TABLE_STYLE = (
    'cellpadding="0" cellspacing="0" '
    'style="border-collapse:collapse;margin:12px 0;min-width:320px;"'
)
_CELL_STYLE = 'style="padding:6px 10px;border:1px solid #d0d7de;vertical-align:top;"'


def _e(value):
    return escape(str(value if value not in (None, "") else "—"))


def _detail_table(rows):
    cells = "".join(
        f"<tr><td {_CELL_STYLE}><strong>{_e(label)}</strong></td>"
        f"<td {_CELL_STYLE}>{_e(value)}</td></tr>"
        for label, value in rows
    )
    return f"<table {_TABLE_STYLE}>{cells}</table>"


def _employee_label(row):
    return f"{_dash(row.requester_name_snapshot)} ({_dash(row.requester_emp_id_snapshot)})"


def _requested_items_rows(row, items_summary):
    items = _normalize_items(getattr(row, "items_json", None), fallback_hw=row.requested_hw_type)
    rows = []
    for item in items:
        if item.get("line_type") == "accessory":
            label = item.get("description") or "Accessory"
        else:
            label = item.get("hw_type") or "Device"
        rows.append((label, f"× {item.get('quantity') or 1}"))
    if rows:
        return rows
    return [("Requested items", items_summary or row.requested_hw_type or "—")]


def _request_table(row, items_summary):
    rows = [
        ("Request", row.request_code),
        ("Employee", _employee_label(row)),
        ("Department", _dash(row.requester_dept_snapshot)),
        ("Circle", _dash(row.requester_circle_snapshot)),
        ("Expected return", _fmt_dt(row.expected_return_at)),
    ]
    notes = (row.requested_notes or "").strip()
    if notes:
        rows.append(("Notes", notes))
    return _detail_table(rows) + "<p><strong>Requested items</strong></p>" + _detail_table(
        _requested_items_rows(row, items_summary)
    )


def _device_tables(assignment):
    blocks = []
    for index, device in enumerate(_device_rows(assignment), start=1):
        rows = [
            ("Type", device.get("type")),
            ("Device no", device.get("device_no") or device.get("code")),
            ("Asset name", device.get("asset_name")),
            ("Serial number", device.get("serial")),
            ("Project name", device.get("project")),
            ("IMEI number", device.get("imei")),
        ]
        if device.get("imei2") not in (None, "", "—"):
            rows.append(("IMEI 2", device.get("imei2")))
        blocks.append(f"<p><strong>Device {index}</strong></p>" + _detail_table(rows))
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
        ("Employee", _employee_label(row)),
        ("Department", _dash(row.requester_dept_snapshot)),
        ("Circle", _dash(row.requester_circle_snapshot)),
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
            "<p>Dear IT Team,</p>"
            f"<p>{_e(name)} has submitted a loan assets request that is awaiting approval.</p>"
            f"{_request_table(row, items_summary)}"
            "<p>Please open the IT Loan assets inbox to review and approve this request.</p>"
            f"{_SIGN_OFF}"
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
            f"{_request_table(row, items_summary)}"
            f"<p>Reason: {_e(reason or '—')}</p>"
            f"{_SIGN_OFF}"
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
            f"{_SIGN_OFF}"
        )
    elif event == "RETURN_REQUESTED":
        to_email = it_mailbox or employee
        cc = list(managers)
        if employee and employee.lower() != (to_email or "").lower():
            cc.append(employee)
        subject = f"Loan assets return requested — {code}"
        body = (
            "<p>Dear IT Team,</p>"
            f"<p>{_e(name)} has requested return of the loan assets against request "
            f"<strong>{_e(code)}</strong>.</p>"
            f"{_device_tables(assignment)}"
            f"{_handover_table(row, received_by='Pending IT receipt')}"
            f"<p>Please verify each device in the IT Loan assets inbox and complete the return inspection.</p>"
            f"{_SIGN_OFF}"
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
            f"{_detail_table([('Condition on return', _dash(ret.condition_in) if ret else '—')])}"
            f"<p>No further action is required. Please download the Return PDF from Loan assets if needed.</p>"
            f"{_SIGN_OFF}"
        )
    elif event == "OVERDUE":
        to_email = employee
        cc = list(managers)
        if it_mailbox:
            cc.append(it_mailbox)
        subject = f"Loan asset overdue — {code}"
        body = (
            f"<p>Dear {_e(name)},</p>"
            f"<p>Loan assets request <strong>{_e(code)}</strong> is overdue for return. "
            f"Please return the items to IT today.</p>"
            f"{_device_tables(assignment)}"
            f"{_handover_table(row, received_by=_dash(name))}"
            f"{_SIGN_OFF}"
        )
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
