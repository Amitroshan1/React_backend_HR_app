"""Per-company settings documents (leave policy, TDS / payroll, CTC structuring)."""
from __future__ import annotations

from sqlalchemy.dialects.mysql import MEDIUMBLOB

from .. import db
from ..datetime_utils import utc_now


class CompanySetting(db.Model):
    __tablename__ = "company_settings"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "namespace", name="uq_company_settings_tenant_namespace"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    tenant_id = db.Column(db.Integer, nullable=False, index=True)
    namespace = db.Column(db.String(40), nullable=False)
    data = db.Column(db.Text, nullable=False, default="{}")
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)
    updated_by_admin_id = db.Column(db.Integer, nullable=True)


class DocumentBrandingAsset(db.Model):
    """Validated private image referenced by a company's published branding."""

    __tablename__ = "document_branding_assets"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False, index=True)
    kind = db.Column(db.String(24), nullable=False)
    png = db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql", "mariadb"), nullable=False)


class EmployeeModuleAccess(db.Model):
    __tablename__ = "employee_module_access"

    tenant_id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id", ondelete="CASCADE"), primary_key=True)
    version = db.Column(db.Integer, nullable=False, default=0)
    overrides = db.Column(db.JSON, nullable=False, default=dict)


class EmployeeModuleAccessAudit(db.Model):
    __tablename__ = "employee_module_access_audit"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=False, index=True)
    admin_id = db.Column(db.Integer, nullable=False, index=True)
    actor_admin_id = db.Column(db.Integer, nullable=False)
    actor_name = db.Column(db.String(150), nullable=False)
    changes = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
