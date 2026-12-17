import json
from datetime import date, datetime
from io import BytesIO

import pytest
from PIL import Image

from test_hr_celebrations import app, client, add_person, LIST
from test_shared_db_multitenancy_hr_module import _hr
from website import db, celebration_mail as mail
from website.models.Admin_models import Admin

URL = LIST + "/wishes"
TODAY = date(2026, 12, 31)
TOMORROW = date(2027, 1, 1)


def form(*ids, day=TODAY, **changes):
    data = dict(recipients=json.dumps([dict(id=i, date=str(day), email=f"person{i}@example.com") for i in ids]),
                subject="Happy {occasion}!", message="Hi {name} <b>hello</b>", template="Classic")
    data.update(changes)
    return data


@pytest.fixture
def sent(app, monkeypatch):
    app.config["ZEPTO_SENDER_EMAIL"] = "hr@example.com"
    out = []
    monkeypatch.setattr(mail.email, "_zeptomail_post_payload", lambda p: (out.append(p) is None, "OK"))
    monkeypatch.setattr(mail, "utc_now", lambda: datetime(2026, 12, 31, 4))
    add_person(10, date(1994, 12, 31))
    add_person(11, doj=date(2022, 12, 31))
    add_person(12, date(1993, 12, 31), tenant=2)
    add_person(13, date(1990, 1, 1))
    db.session.commit()
    return out


def test_send_and_history(client, sent, app, monkeypatch):
    assert client.get(URL).json["can_send"]
    monkeypatch.setattr(mail, "branding", lambda tid: dict(company="One", logo="AA=="))
    image = BytesIO()
    Image.new("RGB", (8, 8)).save(image, format="PNG")
    image.seek(0)
    response = client.post(URL, data=form(10, files=(image, "card.png")))
    assert response.status_code == 201, response.json
    assert response.json["items"][0]["status"] == "sent"
    assert len(sent) == 1
    payload = sent[0]
    assert payload["attachments"][0]["mime_type"] == "image/png"
    assert payload["inline_images"][0]["cid"] == "company-logo"
    assert "Member 10 &lt;b&gt;" in payload["htmlbody"]
    assert mail.Wish.query.one().attachments is None
    assert client.post(URL, data=form(10)).status_code == 409
    assert client.get(LIST).json["items"][0]["wish"]["status"] == "sent"
    assert client.get(URL + "?history=1", headers=_hr(app, 2)).json["total"] == 0
    assert len(sent) == 1


def test_reject_invalid_and_cross_company(client, sent, app):
    for bad in (form(12), form(10, 12), form(10, day=TOMORROW, time="09:00"), form(10, time="01:00"),
                form(10, subject="hi\nwrong"), form(10, files=(BytesIO(b"invalid"), "fake.png")),
                form(10, recipients='[{"id":10,"date":"2026-12-31","email":"else@example.com"}]')):
        assert client.post(URL, data=bad).status_code == 400
    assert app.test_client().post(URL, data=form(10)).status_code == 401
    assert mail.Wish.query.count() == 0
    assert not sent


def test_bulk_private_and_dedup(client, sent):
    assert client.post(URL, data=form(10, 11)).status_code == 201
    assert not sent
    assert mail.deliver_due(1) == 2
    assert mail.deliver_due(1) == 0
    assert [p["subject"] for p in sent] == ["Happy birthday!", "Happy work anniversary!"]
    for i, payload in enumerate(sent, 10):
        assert payload["to"] == [{"email_address": {"address": f"person{i}@example.com"}}]
        assert f"Member {i}" in payload["textbody"] and "bcc" not in payload
    mail.deliver(1, mail.Wish.query.first().id)
    assert len(sent) == 2


def test_cancel_reschedule_and_due_time(client, sent, app, monkeypatch):
    data = form(13, day=TOMORROW, time="09:00")
    first = client.post(URL, data=data).json["items"][0]
    assert first["status"] == "scheduled"
    cancel = f"{URL}/{first['id']}/cancel"
    assert client.post(cancel, headers=_hr(app, 2)).status_code == 409
    assert client.post(cancel).status_code == 200
    assert client.post(URL, data=data).status_code == 201
    assert mail.deliver_due(1) == 0
    monkeypatch.setattr(mail.hr_celebrations, "today_ist", lambda: TOMORROW)
    monkeypatch.setattr(mail, "utc_now", lambda: datetime(2027, 1, 1, 3, 30))
    assert mail.deliver_due(1) == 1 and len(sent) == 1


def test_recheck_before_send(client, sent):
    client.post(URL, data=form(10, 11))
    db.session.get(Admin, 10).email = "changed@example.com"
    db.session.get(Admin, 11).is_exited = True
    db.session.commit()
    mail.deliver_due(1)
    assert not sent
    assert [w.status for w in mail.Wish.query.all()] == ["failed", "failed"]


def test_provider_rejection_and_uncertain_delivery(client, sent, monkeypatch):
    monkeypatch.setattr(mail.email, "_zeptomail_post_payload", lambda p: (False, "provider error"))
    assert client.post(URL, data=form(10)).json["items"][0]["status"] == "failed"
    monkeypatch.setattr(mail.email, "_zeptomail_post_payload", lambda p: (False, "Unexpected error while sending email"))
    assert client.post(URL, data=form(10)).json["items"][0]["status"] == "unknown"
    assert client.post(URL, data=form(10)).status_code == 409
