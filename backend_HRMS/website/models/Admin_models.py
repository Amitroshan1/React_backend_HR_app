from .. import db
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from ..datetime_utils import utc_now
from sqlalchemy import text
from website.models.family_models import FamilyDetails
from website.models.emp_detail_models import Employee,Asset
from website.models.prev_com import PreviousCompany
from website.models.education import Education, UploadDoc
from website.models.attendance import LeaveApplication, Punch,WorkFromHomeApplication,Punch,LeaveBalance,Location,AttendanceRegularization
from website.models.news_feed import PaySlip, Form16
from website.models.query import Query, QueryReply  
from website.models.seperation import Resignation,Noc,Noc_Upload,NocDepartmentRequest,NocApplicationRequest
from website.models.expense import ExpenseClaimHeader   
from website.models.Performance import EmployeePerformance



def _default_tenant_id():
    """Caller's JWT tenant; default tenant outside a request (scripts / CLI)."""
    from ..tenant_context import get_current_tenant_id

    return get_current_tenant_id()


class Admin(db.Model, UserMixin):
    """Aligned with MySQL `admins` table (DESCRIBE)."""

    __tablename__ = 'admins'
    # Identifiers are unique per company, not across the shared database.
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "email", name="uq_admins_tenant_email"),
        db.UniqueConstraint("tenant_id", "user_name", name="uq_admins_tenant_user_name"),
        db.UniqueConstraint("tenant_id", "mobile", name="uq_admins_tenant_mobile"),
        db.UniqueConstraint("tenant_id", "emp_id", name="uq_admins_tenant_emp_id"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    tenant_id = db.Column(
        db.Integer,
        db.ForeignKey("tenants.id"),
        nullable=False,
        default=_default_tenant_id,
        index=True,
    )

    email = db.Column(db.String(120), nullable=True)
    first_name = db.Column(db.String(150), nullable=True)
    user_name = db.Column(db.String(120), nullable=True)
    mobile = db.Column(db.String(15), nullable=True)
    emp_id = db.Column(db.String(10), nullable=True)
    doj = db.Column(db.Date, nullable=True)
    emp_type = db.Column(db.String(50), nullable=True)
    circle = db.Column(db.String(50), nullable=True)

    # Employment lifecycle (not department — department is emp_type)
    employment_status = db.Column(db.String(20), nullable=True, index=True)
    employment_status_effective_from = db.Column(db.Date, nullable=True)
    probation_start_date = db.Column(db.Date, nullable=True)
    probation_end_date = db.Column(db.Date, nullable=True)
    notice_period_days = db.Column(db.Integer, nullable=True)
    probation_duration_months = db.Column(db.Integer, nullable=True)

    password = db.Column(db.String(350), nullable=True)
    password_reset_token = db.Column(db.String(255), nullable=True)
    password_reset_expiry = db.Column(db.DateTime, nullable=True)

    is_active = db.Column(
        db.Boolean,
        nullable=True,
        default=True,
        server_default=text("1"),
    )
    is_exited = db.Column(
        db.Boolean,
        nullable=True,
        default=False,
        server_default=text("0"),
    )

    exit_date = db.Column(db.Date, nullable=True)
    exit_reason = db.Column(db.Text, nullable=True)
    exit_type = db.Column(db.String(30), nullable=True)
    # Login allowed until this date after exit (future last working day).
    exit_login_until = db.Column(db.Date, nullable=True)

    created_at = db.Column(
        db.DateTime,
        nullable=True,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    # --- Relationships (UNCHANGED) ---
    employee_details = db.relationship('Employee', back_populates='admin', uselist=False, cascade="all, delete-orphan")
    family_details = db.relationship('FamilyDetails', back_populates='admin', cascade="all, delete-orphan")
    previous_companies = db.relationship('PreviousCompany', back_populates='admin', lazy=True, cascade="all, delete-orphan")
    education_details = db.relationship('Education', back_populates='admin', lazy='dynamic', cascade="all, delete-orphan")
    document_details = db.relationship('UploadDoc', back_populates='admin', lazy='dynamic', cascade="all, delete-orphan")
    leave_applications = db.relationship(
        'LeaveApplication',
        foreign_keys='LeaveApplication.admin_id',
        back_populates='admin',
        lazy='dynamic',
        cascade="all, delete-orphan",
    )
    leaves_applied_on_behalf = db.relationship(
        'LeaveApplication',
        foreign_keys='LeaveApplication.applied_by_admin_id',
        back_populates='applied_by',
        lazy='dynamic',
    )
    attendance_regularizations = db.relationship(
        'AttendanceRegularization',
        foreign_keys='AttendanceRegularization.admin_id',
        back_populates='admin',
        lazy='dynamic',
        cascade="all, delete-orphan",
    )
    punch_records = db.relationship('Punch', back_populates='admin', lazy='dynamic', cascade="all, delete-orphan")
    assets = db.relationship('Asset', back_populates='admin', cascade="all, delete-orphan")
    payslips = db.relationship('PaySlip', back_populates='admin', cascade="all, delete-orphan")
    form16_docs = db.relationship('Form16', back_populates='admin', cascade="all, delete-orphan")
    queries = db.relationship('Query', back_populates='admin', cascade="all, delete-orphan")
    query_replies = db.relationship('QueryReply', back_populates='admin', cascade="all, delete-orphan")
    work_from_home_applications = db.relationship('WorkFromHomeApplication', back_populates='admin', cascade='all, delete-orphan')
    resignations = db.relationship('Resignation', back_populates='admin', lazy='dynamic', cascade="all, delete-orphan")
    expense_claim_header = db.relationship('ExpenseClaimHeader', back_populates='admin', cascade='all, delete-orphan')
    noc_emp = db.relationship('Noc', back_populates='admin', cascade='all, delete-orphan')
    noc_upload = db.relationship('Noc_Upload', back_populates='admin', cascade='all, delete-orphan')
    performances = db.relationship('EmployeePerformance', back_populates='admin', cascade='all, delete-orphan')

    leave_balance = db.relationship(
        'LeaveBalance',
        back_populates='admin',
        uselist=False,
        cascade="all, delete-orphan"
    )
    comp_off_gains = db.relationship(
        'CompOffGain',
        back_populates='admin',
        lazy='dynamic',
        cascade="all, delete-orphan"
    )
    employee_accounts_record = db.relationship(
        'EmployeeAccounts',
        back_populates='admin',
        uselist=False,
        cascade='all, delete-orphan',
        foreign_keys='EmployeeAccounts.admin_id',
    )

    # Single CTC breakup row per Admin.
    ctc_breakup_record = db.relationship(
        "CTCBreakup",
        back_populates="admin",
        uselist=False,
        cascade="all, delete-orphan",
    )

    # One payroll row per employee per month (generated by Accounts)
    payroll_records = db.relationship(
        "MonthlyPayroll",
        foreign_keys="MonthlyPayroll.admin_id",
        back_populates="admin",
        uselist=True,
        cascade="all, delete-orphan",
    )

    def is_onboarded(self) -> bool:
        """True when this is a real employee record (OTP login), not an email-only stub."""
        return bool((self.emp_id or "").strip() or self.password)

    # --- Password helpers (legacy hashes; login is email OTP) ---
    def set_password(self, password):
        self.password = generate_password_hash(password)

    def check_password(self, password):
        # werkzeug.security.check_password_hash expects (pwhash, password)
        return check_password_hash(self.password, password)





class EmployeeArchive(db.Model):
    __tablename__ = "employee_archive"

    id = db.Column(db.Integer, primary_key=True)

    # Original admin reference (optional)
    admin_id = db.Column(db.Integer, nullable=True)

    # Basic identity
    full_name = db.Column(db.String(150), nullable=False)
    emp_id = db.Column(db.String(20), nullable=True)

    # Contact (personal, not official)
    personal_email = db.Column(db.String(120), nullable=True)
    mobile = db.Column(db.String(15), nullable=True)

    # Employment details
    circle = db.Column(db.String(50))
    emp_type = db.Column(db.String(50))
    doj = db.Column(db.Date)
    dol = db.Column(db.Date)  # Date of leaving

    # Exit info
    exit_reason = db.Column(db.Text)
    exit_type = db.Column(db.String(30))  # Resigned / Terminated / Absconded
    exit_initiated_by = db.Column(db.String(50))  # HR / System

    rehire_eligible = db.Column(db.Boolean, nullable=True, default=True)
    rehire_cooldown_until = db.Column(db.Date, nullable=True)
    rehire_notes = db.Column(db.Text, nullable=True)

    # Metadata
    archived_at = db.Column(db.DateTime, default=db.func.now())



class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(100))
    performed_by = db.Column(db.String(120))   # HR email
    target_email = db.Column(db.String(120))   # Employee email
    created_at = db.Column(db.DateTime, default=utc_now)


class EmployeeExitHistory(db.Model):
    __tablename__ = "employee_exit_history"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    exit_date = db.Column(db.Date, nullable=False)
    exit_type = db.Column(db.String(30), nullable=True)
    exit_reason = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.String(120), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    last_working_day = db.Column(db.Date, nullable=True)
    notice_shortfall_days = db.Column(db.Integer, nullable=True, default=0)
    resignation_date_snapshot = db.Column(db.Date, nullable=True)
    force_override = db.Column(db.Boolean, nullable=True, default=False)
    force_override_reason = db.Column(db.Text, nullable=True)

    admin = db.relationship("Admin", backref=db.backref("exit_history", lazy="dynamic"))
