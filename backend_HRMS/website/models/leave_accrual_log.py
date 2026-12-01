from ..datetime_utils import utc_now
from .. import db


class LeaveAccrualLog(db.Model):
    __tablename__ = "leave_accrual_log"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(
        db.Integer,
        db.ForeignKey("admins.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_key = db.Column(db.String(100), nullable=False)
    run_date = db.Column(db.Date, nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    # Additive outcome ledger (null on rows written before this feature).
    status = db.Column(db.String(32), nullable=True, index=True)
    reason_code = db.Column(db.String(40), nullable=True, index=True)
    reason_text = db.Column(db.String(255), nullable=True)
    amount = db.Column(db.Float, nullable=True)
    notified = db.Column(db.Boolean, nullable=True, default=False)

    __table_args__ = (
        db.UniqueConstraint("admin_id", "event_key", name="uq_leave_accrual_admin_event"),
    )
