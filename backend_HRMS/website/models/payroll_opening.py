"""One reviewed prior payroll month per employee, independent of live payroll."""
from .. import db
from ..datetime_utils import utc_now


class PayrollOpening(db.Model):
    __tablename__ = "payroll_openings"
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False, index=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False)
    period = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pending")
    submitted_by = db.Column(db.Integer, nullable=False)
    submitted_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    json_blob = db.Column(db.LargeBinary)
    __table_args__ = (db.UniqueConstraint("admin_id", "period", name="uq_opening_employee_month"),)

    def amounts(self):
        from ..money_vault import unpack_json_attr
        if self.json_blob:
            unpack_json_attr(self, "snapshot")
        if "gross" not in self.snapshot:
            raise ValueError("Opening payroll is unavailable. Check compensation encryption.")
        return self.snapshot
