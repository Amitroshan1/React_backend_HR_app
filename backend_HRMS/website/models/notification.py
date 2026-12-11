from sqlalchemy.dialects.mysql import DATETIME

from .. import db
from ..datetime_utils import utc_now


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    recipient_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    notif_type = db.Column(db.String(50), nullable=False, default="query", index=True)
    title = db.Column(db.String(255), nullable=False)
    body = db.Column(db.Text, nullable=True)
    entity_type = db.Column(db.String(50), nullable=True)
    entity_id = db.Column(db.Integer, nullable=True, index=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)


class NotificationState(db.Model):
    __tablename__ = "notification_states"
    __table_args__ = (
        db.UniqueConstraint("recipient_admin_id", "event_key", name="uq_notification_recipient_event"),
        db.Index("ix_notification_recipient_published", "recipient_admin_id", "published_at", "notification_id"),
    )

    notification_id = db.Column(db.Integer, db.ForeignKey("notifications.id", ondelete="CASCADE"), primary_key=True)
    recipient_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False)
    event_key = db.Column(db.String(191), nullable=True)
    reminder = db.Column(db.String(32), nullable=True)
    published_at = db.Column(db.DateTime().with_variant(DATETIME(fsp=6), "mysql", "mariadb"), nullable=True)
    toasted_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    notification = db.relationship("Notification")
