"""Independent extension and incident decisions. Custody remains on DailyUnitHold."""
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from .. import db
from ..datetime_utils import utc_now


class LoanCase(db.Model):
    __tablename__ = "asset_loan_cases"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False, index=True)
    request_id = db.Column(db.Integer, db.ForeignKey("daily_checkout_requests.id"), nullable=False, index=True)
    unit_id = db.Column(db.Integer, nullable=True)
    kind = db.Column(db.String(24), nullable=False)
    status = db.Column(db.String(24), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}
    opened_by = db.Column(db.Integer, nullable=False)
    proposed_by = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    reason = db.Column(db.Text, nullable=False)
    prior_due = db.Column(db.DateTime)
    requested_due = db.Column(db.DateTime)
    recovery = db.Column(db.Numeric(12, 2))
    history = db.Column(db.JSON, nullable=False, default=list)
    has_evidence = db.Column(db.Boolean, nullable=False, default=False)
    evidence = db.deferred(db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql")))
    confirmation = db.deferred(db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql")))
    loan = db.relationship("DailyCheckoutRequest", backref=db.backref("cases", order_by="LoanCase.id"))
