from datetime import timedelta

import pytest

from it_perf_support import OTHER_TENANT_ADMIN_ID, it_headers, make_app, seed
from website import db
from website.datetime_utils import utc_now
from website.models.notification import Notification, NotificationState
from website.models.query import Query
from website.notification_service import record_notification, resolve_reminders
from website.notifications import notifications


@pytest.fixture()
def app():
    app = make_app()
    app.register_blueprint(notifications, url_prefix="/api/notifications")
    with app.app_context():
        db.create_all()
        seed(n=1)
        timestamp = utc_now() - timedelta(days=45)
        db.session.add(Query(id=401, admin_id=1, title="Own query", department="IT", query_text="Help"))
        db.session.add_all([
            Notification(id=201, recipient_admin_id=1, notif_type="daily_checkout", title="Past loan alert", created_at=timestamp),
            Notification(id=202, recipient_admin_id=1, notif_type="official_email_request", title="Historical email alert", created_at=timestamp),
            Notification(id=203, recipient_admin_id=1, notif_type="query", entity_type="query", entity_id=401, title="Query reply", created_at=timestamp),
            Notification(id=204, recipient_admin_id=OTHER_TENANT_ADMIN_ID, notif_type="daily_checkout", title="Other company", created_at=timestamp),
            Notification(id=205, recipient_admin_id=2, notif_type="daily_checkout", title="Coworker alert", created_at=timestamp),
        ])
        db.session.commit()
    return app


@pytest.mark.parametrize("unread", [False, True])
def test_inbox_default_batches_and_refresh(app, unread):
    from website.db_perf import INBOX_INDEXES, ensure_indexes

    with app.app_context():
        assert ensure_indexes(db.engine, INBOX_INDEXES, app.logger) == ["ix_notifications_recipient_created_id"]
        assert ensure_indexes(db.engine, INBOX_INDEXES, app.logger) == []
        timestamp = utc_now()
        db.session.add_all([
            Notification(id=i, recipient_admin_id=1, notif_type="daily_checkout",
                         title=str(i), created_at=timestamp, is_read=i == 320)
            for i in range(300, 321)
        ])
        db.session.commit()

    client = app.test_client()
    headers = it_headers(app)

    def page(**params):
        response = client.get("/api/notifications/", headers=headers,
                              query_string={"unread": int(unread), **params})
        assert response.status_code == 200
        return response.get_json()

    first = page()
    second = page(before=first["next_cursor"], limit=10)
    last = page(before=second["next_cursor"], limit=10)
    assert [len(p["notifications"]) for p in (first, second, last)] == [10, 10, 3 if unread else 4]
    assert last["next_cursor"] is None
    ids = [row["id"] for p in (first, second, last) for row in p["notifications"]]
    assert ids == list(range(319 if unread else 320, 299, -1)) + [203, 202, 201]
    assert page(limit=10) == first


def test_history_pages_with_equal_timestamps_and_keeps_items_after_read(app):
    client = app.test_client()
    headers = it_headers(app)

    def inbox(query=""):
        response = client.get(f"/api/notifications/{query}", headers=headers)
        assert response.status_code == 200
        return response.get_json()

    first = inbox("?limit=1&unread=1")
    assert [item["id"] for item in first["notifications"]] == [203]
    assert first["notifications"][0]["own_entity"] is True
    assert first["next_cursor"] == 203
    assert inbox()["notifications"][0]["is_read"] is False

    response = client.post("/api/notifications/mark-read", headers=headers, json={"ids": [203]})
    assert response.get_json()["updated"] == 1
    assert client.post("/api/notifications/mark-read", headers=headers, json={"ids": [203]}).get_json()["updated"] == 0

    next_page = inbox("?limit=2&unread=1&before=203")
    assert [item["id"] for item in next_page["notifications"]] == [202, 201]
    assert next_page["next_cursor"] is None
    assert [item["is_read"] for item in inbox()["notifications"]] == [True, False, False]
    assert client.get("/api/notifications/unread-count", headers=headers).get_json()["unread_count"] == 2


def test_inbox_and_mark_read_are_recipient_scoped(app):
    client = app.test_client()
    own = it_headers(app)
    other = it_headers(app, admin_id=OTHER_TENANT_ADMIN_ID, tenant_id=2)
    assert client.get("/api/notifications/").status_code == 401
    assert client.get("/api/notifications/?before=204", headers=own).status_code == 400
    assert client.get("/api/notifications/?before=205", headers=own).status_code == 400
    assert client.get("/api/notifications/?before=invalid", headers=own).status_code == 400
    response = client.post("/api/notifications/mark-read", headers=own, json={"ids": [204, 205]})
    assert response.get_json()["updated"] == 0
    rows = client.get("/api/notifications/", headers=other).get_json()["notifications"]
    assert [(row["id"], row["is_read"]) for row in rows] == [(204, False)]


def test_loan_request_link_filters_the_existing_inbox_within_the_company(app):
    from website.models.daily_checkout import DailyCheckoutRequest

    with app.app_context():
        for request_id, admin_id in ((501, 1), (502, OTHER_TENANT_ADMIN_ID)):
            db.session.add(DailyCheckoutRequest(
                id=request_id, request_code=f"LOAN-{request_id}", requester_admin_id=admin_id,
                requested_hw_type="Laptop", status="overdue", expected_return_at=utc_now() - timedelta(days=1),
            ))
        db.session.commit()
    client = app.test_client()
    headers = it_headers(app)
    path = "/api/it/daily-checkout/inbox?laptops=1&page=1&request_id="
    own = client.get(path + "501", headers=headers)
    assert own.status_code == 200
    assert [entry["id"] for entry in own.get_json()["requests"]] == [501]
    assert client.get(path + "502", headers=headers).get_json()["requests"] == []


def test_live_delivery_ignores_history_and_claims_each_unread_event_once(app, monkeypatch):
    now = utc_now()
    clock = [now]
    monkeypatch.setattr("website.notifications.utc_now", lambda: clock[0])
    monkeypatch.setattr("website.notification_service.utc_now", lambda: clock[0])
    app.config["LIVE_NOTIFICATIONS_ENABLED"] = True
    first = app.test_client()
    second = app.test_client()
    headers = it_headers(app)
    path = "/api/notifications/live"

    def poll(client, window=None, auth=headers):
        response = client.post(path, headers=auth, json={"window": window} if window else {})
        assert response.status_code == 200, response.get_json()
        return response.get_json()

    with app.app_context():
        record_notification(1, "daily_checkout", "Before opening the app", None, 311, event="requested")
        db.session.commit()
    a, b = poll(first), poll(second)
    assert a["notifications"] == b["notifications"] == []

    clock[0] += timedelta(seconds=1)
    with app.app_context():
        for _ in range(2):
            record_notification(1, "daily_checkout", "A new loan event", None, 311, event="overdue")
        record_notification(1, "official_email_request", "A new email", None, 312, event="generated")
        record_notification(1, "daily_checkout", "Reminder resolved before polling", None, 313,
                            event="overdue", reminder="overdue")
        record_notification(1, "query", "Query reply is badge only", None, 401, event="reply:123")
        record_notification(OTHER_TENANT_ADMIN_ID, "daily_checkout", "Other company event", None, 314, event="overdue")
        resolve_reminders("daily_checkout", 313, ("overdue",))
        db.session.commit()

    auth_other = it_headers(app, admin_id=OTHER_TENANT_ADMIN_ID, tenant_id=2)
    assert poll(second, a["window"], auth_other)["notifications"] == []
    first_delivery = poll(first, a["window"])["notifications"]
    assert [row["title"] for row in first_delivery] == ["A new loan event", "A new email"]
    assert poll(second, b["window"])["notifications"] == []
    assert poll(first, a["window"])["notifications"] == []

    history = first.get("/api/notifications/", headers=headers).get_json()["notifications"]
    assert all(not row["is_read"] for row in history)
    assert next(row for row in history if row["title"] == "Reminder resolved before polling")["resolved_at"]
    unread = first.get("/api/notifications/?unread=1", headers=headers).get_json()["notifications"]
    assert "Reminder resolved before polling" not in {row["title"] for row in unread}
    with app.app_context():
        assert Notification.query.filter_by(title="A new loan event").count() == 1
        assert NotificationState.query.filter(NotificationState.toasted_at.isnot(None)).count() == 2

    clock[0] += timedelta(seconds=1)
    with app.app_context():
        record_notification(1, "daily_checkout", "Arrived while away", None, 315, event="requested")
        db.session.commit()
    clock[0] += timedelta(seconds=1)
    reconnected = poll(first)
    assert poll(first, reconnected["window"])["notifications"] == []
    clock[0] += timedelta(seconds=46)
    assert poll(first, a["window"])["notifications"] == []


def test_rollout_can_disable_live_delivery_and_business_rollback_keeps_history_consistent(app):
    app.config["LIVE_NOTIFICATIONS_ENABLED"] = False
    with app.app_context():
        record_notification(1, "official_email_request", "Will roll back", None, 901, event="generated")
        db.session.rollback()
        assert Notification.query.filter_by(title="Will roll back").count() == 0
        assert NotificationState.query.filter_by(event_key="official_email_request:901:generated").count() == 0

    client = app.test_client()
    response = client.post("/api/notifications/live", headers=it_headers(app), json={})
    assert response.get_json() == {"success": True, "enabled": False, "notifications": []}
    assert len(client.get("/api/notifications/", headers=it_headers(app)).get_json()["notifications"]) == 3


def test_inbox_still_works_without_the_delivery_state_table(app):
    from website.tenant_kyb_service import _resolve_kyb_notifications

    app.config.update(LIVE_NOTIFICATIONS_ENABLED=True, NOTIFICATION_STATE_READY=False)
    with app.app_context():
        NotificationState.__table__.drop(bind=db.engine)
        record_notification(1, "tenant_kyb", "KYB submitted: One", None, 1, event="submitted", entity_type="tenant")
        db.session.commit()
        _resolve_kyb_notifications(1)
        db.session.commit()

    client = app.test_client()
    headers = it_headers(app)
    history = client.get("/api/notifications/?type=tenant_kyb", headers=headers).get_json()["notifications"]
    assert [(row["title"], row["is_read"]) for row in history] == [("KYB submitted: One", True)]
    assert client.post("/api/notifications/live", headers=headers, json={}).get_json()["enabled"] is False


def test_resolving_legacy_reminders_preserves_result_messages_and_read_flags(app):
    with app.app_context():
        db.session.add_all([
            Notification(recipient_admin_id=1, notif_type="official_email_request", entity_id=811,
                         title="New generate email ID request"),
            Notification(recipient_admin_id=1, notif_type="official_email_request", entity_id=811,
                         title="Email ID generated"),
        ])
        db.session.commit()
        resolve_reminders("official_email_request", 811, ("pending",), legacy_titles=("New generate email ID request",))
        db.session.commit()
    client = app.test_client()
    headers = it_headers(app)
    history = client.get("/api/notifications/?type=official_email_request", headers=headers).get_json()["notifications"]
    status = {row["title"]: (row["is_read"], bool(row["resolved_at"])) for row in history}
    assert status["New generate email ID request"] == (False, True)
    assert status["Email ID generated"] == (False, False)


def test_overdue_job_retry_and_return_resolve_the_original_reminders(app, monkeypatch):
    from flask_jwt_extended import create_access_token

    from website.daily_checkout import service
    from website.models.daily_checkout import DailyCheckoutRequest

    monkeypatch.setattr(service, "flush_outbox", lambda **kwargs: None)
    monkeypatch.setattr("website.daily_checkout.pdf_service.generate_document", lambda *args, **kwargs: None)
    with app.app_context():
        db.session.add(DailyCheckoutRequest(
            id=901, request_code="LOAN-OVERDUE", requester_admin_id=2, requested_hw_type="Laptop",
            status="assigned", expected_return_at=utc_now() - timedelta(days=1),
        ))
        db.session.commit()
        from website.models.daily_checkout import DailyCheckoutAssignment, DailyCheckoutDocument, DailyUnitHold, EmployeeSignature
        from website.models.it_models import ITAssetUnit
        unit = ITAssetUnit.query.filter_by(inventory_item_id=10, hw_type="Laptop").filter(
            db.func.lower(ITAssetUnit.status) == "available",
            ~ITAssetUnit.id.in_(db.select(DailyUnitHold.asset_unit_id))).first()
        unit.status = "daily_out"
        unit_id = unit.id
        db.session.add_all([
            EmployeeSignature(admin_id=1, version=1, file_path="test.png"),
            DailyCheckoutAssignment(request_id=901, asset_unit_id=unit_id, assigned_by_admin_id=1),
            DailyCheckoutDocument(request_id=901, doc_type="acceptance", file_path="test.pdf"),
            DailyUnitHold(request_id=901, asset_unit_id=unit_id),
        ])
        db.session.commit()
        assert service.mark_overdue_and_notify() >= 1
        assert service.mark_overdue_and_notify() == 0
        assert Notification.query.filter_by(entity_id=901, notif_type="daily_checkout").count() == 1
        employee_token = create_access_token(identity="2", additional_claims={"emp_type": "Engineering", "tenant_id": 1})

    client = app.test_client()
    staff = it_headers(app)
    path = "/api/it/daily-checkout/requests/901"
    response = client.post(path + "/return", headers={"Authorization": f"Bearer {employee_token}"}, json={})
    assert response.status_code == 200, response.get_json()
    pending = client.get("/api/notifications/?type=daily_checkout", headers=staff).get_json()["notifications"]
    outstanding = [row for row in pending if row["entity_id"] == 901]
    assert len(outstanding) == 2 and all(not row["resolved_at"] for row in outstanding)
    response = client.post(path + "/complete-return", headers=staff,
                           json={"inspections": {str(unit_id): "ok"}, "remarks": "Checked"})
    assert response.status_code == 200, response.get_json()
    read_model = client.get("/api/notifications/?type=daily_checkout", headers=staff).get_json()["notifications"]
    loan_reminders = [row for row in read_model if row["entity_id"] == 901]
    assert [row["title"] for row in loan_reminders] == ["Loan assets return", "Loan assets overdue"]
    assert all(row["resolved_at"] and not row["is_read"] for row in loan_reminders)
