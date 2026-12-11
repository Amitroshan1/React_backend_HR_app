"""Durable state for business notification events, independent of inbox read state."""

import os

from flask import current_app
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError

from . import db
from .datetime_utils import utc_now
from .models.notification import Notification, NotificationState


def notification_state_ready():
    return current_app.config.get("NOTIFICATION_STATE_READY", True)


def live_notifications_enabled():
    setting = current_app.config.get("LIVE_NOTIFICATIONS_ENABLED", os.getenv("LIVE_NOTIFICATIONS_ENABLED", "0"))
    return notification_state_ready() and str(setting).strip().lower() in {"1", "true", "yes", "on"}


def _ensure_savepoint_has_outer_transaction():
    connection = db.session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


def record_notification(recipient_id, kind, title, body, entity_id, *, event, reminder=None, entity_type=None):
    """Insert one alert per recipient and business event inside the caller's transaction."""
    notification = Notification(
        recipient_admin_id=recipient_id, notif_type=kind, title=title, body=body,
        entity_type=entity_type or kind, entity_id=entity_id,
    )
    if not notification_state_ready():
        db.session.add(notification)
        return

    key = f"{kind}:{entity_id}:{event}"
    db.session.flush()
    _ensure_savepoint_has_outer_transaction()
    try:
        with db.session.begin_nested():
            db.session.add(NotificationState(
                notification=notification, recipient_admin_id=recipient_id, event_key=key,
                reminder=reminder, published_at=utc_now(),
            ))
    except IntegrityError:
        # A locking read sees the committed winner even under MySQL repeatable read.
        existing = NotificationState.query.filter_by(recipient_admin_id=recipient_id, event_key=key).with_for_update().first()
        if existing is None:
            raise


def resolve_reminders(kind, entity_id, reminders, *, legacy_titles=(), legacy_prefix=None):
    """Resolve task reminders while preserving their history and explicit read state."""
    if not notification_state_ready():
        return
    matches = [NotificationState.reminder.in_(reminders)]
    if legacy_titles:
        matches.append(and_(NotificationState.notification_id.is_(None), Notification.title.in_(legacy_titles)))
    if legacy_prefix:
        matches.append(and_(NotificationState.notification_id.is_(None), Notification.title.startswith(legacy_prefix, autoescape=True)))
    rows = (
        db.session.query(Notification.id, Notification.recipient_admin_id, NotificationState.notification_id)
        .outerjoin(NotificationState, NotificationState.notification_id == Notification.id)
        .filter(Notification.notif_type == kind, Notification.entity_id == entity_id,
                NotificationState.resolved_at.is_(None), or_(*matches))
        .order_by(Notification.id)
        .all()
    )
    now = utc_now()
    for notification_id, recipient_id, state_id in rows:
        if state_id is None:
            _ensure_savepoint_has_outer_transaction()
            try:
                with db.session.begin_nested():
                    db.session.add(NotificationState(
                        notification_id=notification_id, recipient_admin_id=recipient_id, resolved_at=now,
                    ))
                continue
            except IntegrityError:
                existing = NotificationState.query.filter_by(notification_id=notification_id).with_for_update().first()
                if existing is None:
                    raise
        NotificationState.query.filter_by(notification_id=notification_id, resolved_at=None).update({"resolved_at": now})
