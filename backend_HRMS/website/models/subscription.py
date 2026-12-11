from .. import db


class SubscriptionCatalog(db.Model):
    __tablename__ = "subscription_catalog"

    id = db.Column(db.Integer, primary_key=True)
    version = db.Column(db.Integer, nullable=False)
    settings = db.Column(db.JSON, nullable=False)


class CompanySubscription(db.Model):
    __tablename__ = "company_subscriptions"

    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id"), primary_key=True)
    setup_admin_id = db.Column(db.Integer, nullable=True)
    currency = db.Column(db.String(3), nullable=False)
    monthly_amount = db.Column(db.Numeric(14, 2), nullable=False)
    paid_seats = db.Column(db.Integer, nullable=False)
    trial_seats = db.Column(db.Integer, nullable=False)
    trial_days = db.Column(db.Integer, nullable=False)
    setup_days = db.Column(db.Integer, nullable=False)
    launch_mode = db.Column(db.String(8), nullable=False)
    setup_due_at = db.Column(db.DateTime, nullable=True)
    trial_ends_at = db.Column(db.DateTime, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)
