"""Tenant-scoped financial action history."""
from .. import db
from ..datetime_utils import isoformat_api, utc_now


class FinanceEvent(db.Model):
    __tablename__ = "finance_events"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    record_id = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(28), nullable=False)
    actor_id = db.Column(db.Integer, nullable=False)
    review_version = db.Column(db.String(64))
    reason = db.Column(db.String(500))
    reference = db.Column(db.String(80))
    payment_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "reference", name="uq_finance_payment_ref"),
        db.Index("ix_finance_history", "tenant_id", "kind", "record_id"),
    )

    def public(self):
        return dict(kind=self.kind, record_id=self.record_id, action=self.action,
                    actor_id=self.actor_id, reason=self.reason, reference=self.reference,
                    payment_date=isoformat_api(self.payment_date), created_at=isoformat_api(self.created_at))
