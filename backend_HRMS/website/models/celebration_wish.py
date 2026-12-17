"""One private message per recipient. Keep history when an HR user cancels a send."""
from sqlalchemy.dialects.mysql import MEDIUMTEXT

from .. import db
from ..datetime_utils import utc_now


class CelebrationWish(db.Model):
    __tablename__ = "celebration_wishes"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "employee_id", "occasion", "reserved", name="uq_wish_event"),
        db.Index("ix_wish_due", "tenant_id", "status", "due_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False)
    sender_id = db.Column(db.Integer, nullable=False)
    sender = db.Column(db.String(255), nullable=False)
    employee_id = db.Column(db.Integer, nullable=False)
    recipient = db.Column(db.String(255), nullable=False)
    address = db.Column(db.String(320), nullable=False)
    occasion = db.Column(db.Date, nullable=False)
    birthday = db.Column(db.Boolean, nullable=False)
    years = db.Column(db.Integer, nullable=False)
    # NULL releases the occurrence after a cancellation or confirmed failure.
    reserved = db.Column(db.Boolean, nullable=True)
    subject = db.Column(db.String(180), nullable=False)
    message = db.Column(db.Text, nullable=False)
    template = db.Column(db.String(20), nullable=False)
    filenames = db.Column(db.JSON, nullable=False)
    attachments = db.deferred(db.Column(db.Text().with_variant(MEDIUMTEXT(), "mysql", "mariadb")))
    status = db.Column(db.String(20), nullable=False)
    due_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now)
