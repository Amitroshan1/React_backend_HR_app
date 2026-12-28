from flask import Flask, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_bcrypt import Bcrypt
from flask_migrate import Migrate
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from dotenv import load_dotenv
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
import os

# Load .env
base_dir = os.path.abspath(os.path.dirname(__file__))
dotenv_path = os.path.join(base_dir, '..', '.env')
_platform_allowlist_from_process = 'PLATFORM_SUPER_ADMIN_IDS' in os.environ
load_dotenv(dotenv_path)
# File-backed operator assignments are read on demand, rather than frozen in the process environment.
if not _platform_allowlist_from_process:
    os.environ.pop('PLATFORM_SUPER_ADMIN_IDS', None)

# ---------------------------
# Initialize extensions
# ---------------------------
db = SQLAlchemy()
bcrypt = Bcrypt()
migrate = Migrate()
jwt = JWTManager()
login_manager = LoginManager()   # ✅ ADD THIS


def create_app():
    app = Flask(__name__)
    app.url_map.strict_slashes = False

    # ---------------------------
    # Config
    # ---------------------------
    app.config['SECRET_KEY'] = os.getenv("SECRET_KEY")
    app.config['SQLALCHEMY_DATABASE_URI'] = os.getenv("DATABASE_URI")
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config["NOTIFICATION_STATE_READY"] = False

    from .db_perf import engine_options_from_env, env_flag

    _engine_options = engine_options_from_env(app.config['SQLALCHEMY_DATABASE_URI'])
    if _engine_options:
        app.config['SQLALCHEMY_ENGINE_OPTIONS'] = _engine_options
    # Set only after confirming text columns use a case-insensitive (_ci) collation on MySQL.
    app.config["IT_REPLACEMENTS_ENABLED"] = env_flag("IT_REPLACEMENTS_ENABLED", default=True)
    app.config['DB_CI_COLLATION'] = env_flag("DB_CI_COLLATION")
    # Off: list endpoints ignore page/per_page/q/sort/fields and return full lists as before.
    app.config['API_PAGINATION_V1'] = env_flag("API_PAGINATION_V1")
    from .cache import configure_app as _configure_cache
    from .jobs import configure_app as _configure_jobs

    _configure_cache(app)
    _configure_jobs(app)

    # JWT configuration
    _jwt_secret = (os.getenv("JWT_SECRET_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if len(_jwt_secret.encode("utf-8")) < 32:
        import hashlib

        _jwt_secret = hashlib.sha256((_jwt_secret or "hrms-jwt").encode("utf-8")).hexdigest()
    app.config["JWT_SECRET_KEY"] = _jwt_secret
    # Default JWT lifetime; login/refresh override via session_timeout by emp_type.
    from datetime import timedelta

    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(minutes=15)
    # Cookie + Authorization header. Cookie is HttpOnly; the SPA must not persist JWT in localStorage.
    app.config["JWT_TOKEN_LOCATION"] = ["headers", "cookies"]
    app.config["JWT_HEADER_NAME"] = "Authorization"
    app.config["JWT_HEADER_TYPE"] = "Bearer"
    app.config["JWT_ACCESS_COOKIE_NAME"] = "hrms_access"
    app.config["JWT_COOKIE_HTTPONLY"] = True
    app.config["JWT_COOKIE_SAMESITE"] = "Lax"
    app.config["JWT_COOKIE_CSRF_PROTECT"] = False
    app.config["JWT_SESSION_COOKIE"] = False
    app.config["JWT_COOKIE_PATH"] = "/"
    # Do not infer Secure from BASE_URL: that URL is the live site even when
    # developers log in over http://localhost, and Secure cookies never stick.
    _secure_cookie = os.getenv("JWT_COOKIE_SECURE")
    if _secure_cookie is None or str(_secure_cookie).strip() == "":
        app.config["JWT_COOKIE_SECURE"] = False
    else:
        app.config["JWT_COOKIE_SECURE"] = str(_secure_cookie).strip().lower() in {
            "1", "true", "yes", "on",
        }

    from .compensation_security import apply_compensation_platform

    app.config["BASE_URL"] = os.getenv(
        "BASE_URL",
        "https://www.saffopeople.com"
    )
    app.config["KYB_PUBLIC_BASE_URL"] = (
        os.getenv("KYB_PUBLIC_BASE_URL") or os.getenv("PUBLIC_APP_URL") or ""
    ).strip()
    apply_compensation_platform(app)

    app.config["ZEPTO_API_KEY"] = os.getenv("ZEPTO_API_KEY")
    app.config["ZEPTO_SENDER_EMAIL"] = os.getenv("ZEPTO_SENDER_EMAIL")
    app.config["WISH_ATTACHMENT_BYTES"] = int(os.getenv("WISH_ATTACHMENT_BYTES", "3145728"))
    app.config["ZEPTO_SENDER_NAME"] = os.getenv("ZEPTO_SENDER_NAME")
    app.config["ZEPTO_BASE_URL"] = os.getenv("ZEPTO_BASE_URL")
    app.config["ZEPTO_CC_HR"] = os.getenv("ZEPTO_CC_HR")
    app.config["ZEPTO_CC_ACCOUNT"] = os.getenv("ZEPTO_CC_ACCOUNT")
    app.config["ZEPTO_CC_IT"] = os.getenv("ZEPTO_CC_IT")
    app.config["ZEPTO_CC_FINANCE"] = os.getenv("ZEPTO_CC_FINANCE")
    app.config["ZEPTO_CC_INVENTORY"] = os.getenv("ZEPTO_CC_INVENTORY")
    app.config["EMAIL_HR"] = os.getenv("EMAIL_HR")
    app.config["EMAIL_ACCOUNTS"] = os.getenv("EMAIL_ACCOUNTS")
    app.config["EMAIL_FINANCE"] = os.getenv("EMAIL_FINANCE")
    app.config["EMAIL_IT"] = os.getenv("EMAIL_IT")
    app.config["EMAIL_INVENTORY"] = os.getenv("EMAIL_INVENTORY")
    app.config["EMAIL_ADMIN"] = os.getenv("EMAIL_ADMIN")
    app.config["DAILY_CHECKOUT_RETURN_HOUR"] = os.getenv("DAILY_CHECKOUT_RETURN_HOUR", "18")
    app.config["DAILY_CHECKOUT_RETURN_MINUTE"] = os.getenv("DAILY_CHECKOUT_RETURN_MINUTE", "0")
    app.config["MANAGER_SELF_APPROVAL_ROLES"] = os.getenv(
        "MANAGER_SELF_APPROVAL_ROLES",
        "manager,hr,human resource,admin",
    )

    # Uploads root for payslips/form16 etc. Set UPLOADS_ROOT in production to absolute path if files live elsewhere.
    app.config["UPLOADS_ROOT"] = os.getenv("UPLOADS_ROOT")
    # Signed file URL lifetime (seconds) for <img src> / email links without JWT header.
    try:
        app.config["FILE_SIGN_TTL_SECONDS"] = int(os.getenv("FILE_SIGN_TTL_SECONDS", "3600"))
    except ValueError:
        app.config["FILE_SIGN_TTL_SECONDS"] = 3600
    # Default 100 MB limits DoS via huge uploads; assessment servers may set MAX_CONTENT_LENGTH_MB=800.
    _max_upload_mb = int(os.getenv("MAX_CONTENT_LENGTH_MB", "100"))
    app.config["MAX_CONTENT_LENGTH"] = _max_upload_mb * 1024 * 1024

    # Vendor master instance: show "New customer deployment" in Admin panel (0 on per-customer servers)
    app.config["SHOW_DEPLOYMENT_GUIDE"] = os.getenv("SHOW_DEPLOYMENT_GUIDE", "0").strip() in (
        "1", "true", "yes", "on",
    )
    # Legacy silo (DB-per-company) provision — off by default; shared-DB SaaS is primary.
    app.config["SILO_PROVISION_LEGACY"] = os.getenv("SILO_PROVISION_LEGACY", "0").strip() in (
        "1", "true", "yes", "on",
    )

    _raw_plan = os.getenv("CUSTOMER_PLAN", "essential").strip().lower()
    app.config["CUSTOMER_PLAN"] = (
        _raw_plan if _raw_plan in ("basic", "essential", "enterprise") else "essential"
    )

    # ITAM rollout flags (P0+) — default OFF. See docs/itam/P0_ROLLOUT_CHECKLIST.md
    from .itam.flags import load_itam_flags_from_env

    for _itam_flag, _itam_val in load_itam_flags_from_env().items():
        app.config[_itam_flag] = _itam_val

    # Geo-fencing V2 thresholds (env-overridable; see website/geo_fence_config.py)
    from .geo_fence_config import DEFAULTS as _GEO_DEFAULTS, get_geo_fence_config

    for _geo_key, _geo_val in get_geo_fence_config().items():
        app.config.setdefault(_geo_key, _geo_val)
    # Ensure documented keys exist even if get_geo_fence_config evolves
    for _geo_key, _geo_val in _GEO_DEFAULTS.items():
        app.config.setdefault(_geo_key, _geo_val)

    # ---------------------------
    # Enable CORS
    # ---------------------------
    # Use CORS_ORIGINS in env as comma-separated list for production.
    raw_cors_origins = os.getenv(
        "CORS_ORIGINS",
        ",".join(
            [
                "https://www.saffopeople.com",
                "https://saffopeople.com",
                "https://solviotec.com",
                "https://www.solviotec.com",
                "https://test.solviotec.com",
                "http://localhost:5173",
                "http://localhost:3000",
                "http://127.0.0.1:5173",
                "http://127.0.0.1:3000",
            ]
        ),
    )
    _cors_origins = [o.strip() for o in raw_cors_origins.split(",") if o.strip()]
    if not _cors_origins:
        _cors_origins = [
            "https://www.saffopeople.com",
            "https://saffopeople.com",
            "https://solviotec.com",
            "https://www.solviotec.com",
            "https://test.solviotec.com",
        ]

    CORS(
        app,
        resources={r"/api/*": {"origins": _cors_origins}},
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        expose_headers=["Content-Type", "Content-Disposition"],
    )

    def _add_cors_headers(response):
        origin = None
        if request:
            origin = request.headers.get("Origin")
            if not origin and request.referrer and request.referrer.startswith("http"):
                idx = request.referrer.find("/", 8)
                origin = request.referrer[:idx] if idx != -1 else request.referrer
        if not origin or origin not in _cors_origins:
            origin = _cors_origins[0]  # fallback so 500 responses still get CORS
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        response.headers["Access-Control-Expose-Headers"] = "Content-Type, Content-Disposition"
        return response

    @app.after_request
    def after_request_cors(response):
        return _add_cors_headers(response)

    @app.errorhandler(500)
    def handle_500(e):
        response = jsonify(success=False, message="Internal server error")
        response.status_code = 500
        return _add_cors_headers(response)

    # ---------------------------
    # Initialize extensions
    # ---------------------------
    db.init_app(app)
    from .pii_crypto import register_pii_session_hooks

    register_pii_session_hooks(db)
    from .money_vault import register_money_vault_hooks

    register_money_vault_hooks(db)
    bcrypt.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    from .db_perf import register_request_perf_log

    register_request_perf_log(app, db)

    @jwt.unauthorized_loader
    def _jwt_unauthorized(reason):
        resp = jsonify(success=False, message=reason or "Authorization required", code="auth_required")
        resp.status_code = 401
        return resp

    @jwt.invalid_token_loader
    def _jwt_invalid(reason):
        resp = jsonify(success=False, message=reason or "Invalid session token", code="invalid_session")
        resp.status_code = 401
        return resp

    @jwt.expired_token_loader
    def _jwt_expired(_jwt_header, _jwt_payload):
        resp = jsonify(
            success=False,
            message="Session expired. Please login again.",
            code="session_expired",
        )
        resp.status_code = 401
        return resp

    from .tenant_context import register_tenant_guards

    register_tenant_guards(app, jwt)

    login_manager.init_app(app)          # ✅ INIT LOGIN MANAGER
    login_manager.login_view = "auth.login"

    # ---------------------------
    # Import Models
    # ---------------------------
    from .models.Admin_models import Admin
    from .models.attendance import AttendanceChangeRequest
    from .models.tenant_crypto_key import TenantCryptoKey  # noqa: F401
    from .models.payroll_finance_fact import PayrollFinanceFact  # noqa: F401
    from .models.tenant import Tenant  # noqa: F401 — register for db.create_all
    from .models.subscription import CompanySubscription, SubscriptionCatalog
    from .models.tenant_kyb import (  # noqa: F401 — register for db.create_all
        TenantKybDocument,
        TenantKybInvite,
        TenantKybProfile,
    )
    from .models.background_job import BackgroundJob  # noqa: F401 — register for db.create_all
    from .models.celebration_wish import CelebrationWish
    from .models.employee_profile_change import EmployeeProfileChangeRequest  # noqa: F401
    from .models.crm import CrmActivity, CrmDeal  # noqa: F401 — register for db.create_all
    from .models.deployed_customer import DeployedCustomer  # noqa: F401 — register for db.create_all
    from .models.attendance import LeaveBalance, LeaveApplication, CompOffGain, Punch, PunchSession, Location
    from .models.geo_punch_attempt import GeoPunchAttempt  # noqa: F401 — register for db.create_all
    from .biometric.models import (  # noqa: F401 — register for db.create_all
        BiometricDevice,
        BiometricEmployeeMap,
        BiometricLog,
        BiometricDayState,
        BiometricAttendanceDay,
    )
    from .attendance_realtime.models import AttendanceRealtimeEvent  # noqa: F401
    from .models.query import Query, QueryReply
    from .models.emp_detail_models import Employee
    from .models.education import Education, UploadDoc
    from .models.family_models import FamilyDetails
    from .models.prev_com import PreviousCompany
    from .models.notification import Notification, NotificationState
    from .models.master_data import MasterData
    from .models.leave_accrual_log import LeaveAccrualLog
    from .models.holiday_calendar import HolidayCalendar
    from .models.probation import ProbationReview
    from .models.employee_accounts import EmployeeAccounts
    from .models.employee_tax_declaration import (
        EmployeeTaxDeclaration,
        TaxDeclarationItem,
        TaxDeclarationDocument,
        TaxDeclarationApprovalHistory,
    )
    from .models.ctc_breakup import CTCBreakup
    from .models.ctc_breakup_revision import CTCBreakupRevision
    from .models.ctc_change_request import CTCChangeRequest  # noqa: F401
    from .models.employee_salary_loan import EmployeeSalaryLoan
    from .models.fnf_settlement import FnfSettlement
    from .models.monthly_payroll import MonthlyPayroll
    from .models.payroll_batch import PayrollBatch, PayrollBatchMember  # noqa: F401
    from .models.assessment import AssessmentInvite
    from .models.employee_circle_history import EmployeeCircleHistory
    from .models.employee_employment_status_history import EmployeeEmploymentStatusHistory  # noqa: F401
    from .models.otp import OTP  # noqa: F401 — register for db.create_all
    from .models.inventory_purchase_request import InventoryPurchaseRequest  # noqa: F401
    from .models.it_models import (
        ITInventoryItem,
        ITInventoryQuantityAssignment,
        ITOfficeStockDeployment,
        ITAssetUnit,
        ITDeviceType,  # noqa: F401 — register for db.create_all
        ITSoftwareLicense,
        ITAssetAssignment,
        ITAssetReturnRequest,
        ITSupportTicket,
        ITRemovedAsset,
        ITDeletedAssetLog,
        ITParcelExport,
        ITParcelExportItem,
        ITParcelImport,
        ITRepairBill,
        ITAssetTransition,
        ITAssetReview,
    )
    from .models.daily_checkout import (  # noqa: F401 — register for db.create_all
        DailyCheckoutAssignment,
        DailyCheckoutDocument,
        DailyCheckoutEvent,
        DailyCheckoutOutbox,
        DailyCheckoutRequest,
        DailyCheckoutReturn,
        DailyEmployeeOpenHold,
        DailyUnitHold,
        EmployeeSignature,
    )

    # ---------------------------
    # Flask-Login user loader
    # ---------------------------
    @login_manager.user_loader
    def load_user(user_id):
        from .offboarding_service import admin_login_allowed

        user = Admin.query.get(int(user_id))
        if not user:
            return None
        if not admin_login_allowed(user):
            return None
        return user


    # Full create_all is optional. Missing tables/columns are aligned later
    # (SCHEMA_ALIGN_ON_START, additive only — existing production rows stay).
    if os.getenv("RUN_DB_CREATE_ALL", "0").strip() == "1":
        with app.app_context():
            try:
                db.create_all()
            except Exception as e:
                # e.g. MySQL 1050 table already exists (redeploy / multi-worker gunicorn boot)
                err = str(e).lower()
                if "already exists" in err or "1050" in err:
                    app.logger.warning(
                        "db.create_all skipped existing tables: %s", e
                    )
                else:
                    app.logger.warning("db.create_all skipped: %s", e)

    # ---------------------------
    # Register Blueprints
    # ---------------------------
    from .auth import auth
    from .leave_attendence import leave
    from .Human_resource import hr
    from .query import query
    from .Accounts import Accounts
    from .finance import finance_bp
    from .inventory_purchase import purchase_bp
    from .manager import manager
    from .it import it_bp
    from .daily_checkout.views import daily_checkout_bp

    # from .manager import manager
    from .Admin import admin_bp
    from .crm_api import crm_bp
    from .notifications import notifications
    from .performance_api import performance_api
    from .probation_api import probation_api

    from .files import files_bp
    from .biometric import biometric_bp
    from .biometric.hr_views import biometric_hr_bp
    from .attendance_realtime import attendance_realtime_bp
    from .attendance_changes import attendance_changes
    from .attendance_realtime import routes as attendance_realtime_routes  # noqa: F401
    from .jobs_api import jobs_bp
    from .tenant_kyb import tenant_kyb_bp

    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(crm_bp, url_prefix="/api/admin/crm")
    app.register_blueprint(leave, url_prefix="/api/leave")
    app.register_blueprint(attendance_changes, url_prefix="/api/attendance-changes")
    app.register_blueprint(hr, url_prefix="/api/HumanResource")
    app.register_blueprint(Accounts, url_prefix="/api/accounts")
    app.register_blueprint(finance_bp, url_prefix="/api/finance")
    app.register_blueprint(purchase_bp, url_prefix="/api/inventory-purchase")
    app.register_blueprint(query, url_prefix="/api/query")
    app.register_blueprint(manager, url_prefix="/api/manager")
    app.register_blueprint(it_bp, url_prefix="/api/it")
    app.register_blueprint(daily_checkout_bp, url_prefix="/api/it/daily-checkout")
    app.register_blueprint(notifications, url_prefix="/api/notifications")
    app.register_blueprint(performance_api, url_prefix="/api/performance")
    app.register_blueprint(probation_api, url_prefix="/api/probation")
    app.register_blueprint(files_bp, url_prefix="/api/files")
    app.register_blueprint(jobs_bp, url_prefix="/api/jobs")
    app.register_blueprint(tenant_kyb_bp, url_prefix="/api/public/company-kyb")
    # eSSL ADMS / iClock push (Phase 3A+: /iclock/health; 3B+: /iclock/cdata)
    app.register_blueprint(biometric_bp, url_prefix="/iclock")
    # HR Biometric Attendance reporting (read-only over biometric_logs)
    app.register_blueprint(biometric_hr_bp, url_prefix="/api/hr/biometric")
    # Phase 3D: attendance SSE (does not write Punch / PunchSession)
    app.register_blueprint(attendance_realtime_bp, url_prefix="/api/attendance")

    # Block anonymous access to /static/uploads/* (IDOR via guessable names).
    # Legitimate access: JWT Authorization header OR ?exp=&sig= signed query.
    # IMPORTANT (production): nginx must proxy /static/uploads/ to Flask (not serve files directly).
    @app.route("/static/uploads/<path:filename>", methods=["GET", "HEAD"])
    def protected_static_uploads(filename):
        from .secure_file_service import serve_upload_with_request_auth

        return serve_upload_with_request_auth(filename)

    # Lightweight schema patch: free-text parcel tracking (no admin FK required)
    def _ensure_parcel_name_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            dialect = db.engine.dialect.name

            def addcol(table, col, coltype="VARCHAR(120) NULL"):
                if table not in tables:
                    return
                existing = {c["name"] for c in insp.get_columns(table)}
                if col in existing:
                    return
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {coltype}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s for parcel free-text tracking", table, col)

            addcol("it_parcel_imports", "received_by_name")
            addcol("it_parcel_exports", "exported_by_name")
            addcol("it_parcel_exports", "inventory_category")
            addcol("it_parcel_export_items", "make")
            addcol("it_parcel_export_items", "inventory_item_id", "INTEGER NULL")
            addcol("it_asset_units", "project_code")
            addcol("it_asset_units", "project_ref_code")
            addcol("it_asset_units", "device_location")
            addcol("it_asset_units", "device_type")
        except Exception as e:
            app.logger.warning("Parcel name column migration skipped: %s", e)

    def _ensure_expense_line_item_rejection_reason():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "expense_line_item"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "rejection_reason" in existing:
                return
            dialect = db.engine.dialect.name
            if dialect == "postgresql":
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN rejection_reason TEXT NULL')
            else:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN rejection_reason TEXT NULL")
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.rejection_reason", table)
        except Exception as e:
            app.logger.warning("expense_line_item rejection_reason migration skipped: %s", e)

    def _ensure_expense_claim_payout_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "expense_claim_header"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            statements = []
            if "payout_status" not in existing:
                col = "VARCHAR(20) NULL" if dialect != "postgresql" else "VARCHAR(20) NULL"
                statements.append(("payout_status", col))
            if "payout_at" not in existing:
                col = "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"
                statements.append(("payout_at", col))
            if "payout_by_admin_id" not in existing:
                statements.append(("payout_by_admin_id", "INTEGER NULL"))
            if not statements:
                return
            with db.engine.begin() as conn:
                for name, coltype in statements:
                    if dialect == "postgresql":
                        conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {name} {coltype}'))
                    else:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {coltype}"))
            app.logger.info("Added expense claim payout columns")
        except Exception as e:
            app.logger.warning("expense claim payout migration skipped: %s", e)

    def _ensure_punch_session_auto_punched_out():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "punch_sessions"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "auto_punched_out" in existing:
                return
            dialect = db.engine.dialect.name
            if dialect == "postgresql":
                stmt = text(
                    f'ALTER TABLE "{table}" ADD COLUMN auto_punched_out BOOLEAN NOT NULL DEFAULT FALSE'
                )
            else:
                stmt = text(
                    f"ALTER TABLE {table} ADD COLUMN auto_punched_out TINYINT(1) NOT NULL DEFAULT 0"
                )
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.auto_punched_out", table)
        except Exception as e:
            app.logger.warning("punch_sessions auto_punched_out migration skipped: %s", e)

    def _ensure_location_grace_column():
        """Add location.grace (office-specific fence epsilon, meters)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "location"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "grace" in existing:
                return
            dialect = db.engine.dialect.name
            if dialect == "postgresql":
                stmt = text(
                    f'ALTER TABLE "{table}" ADD COLUMN grace DOUBLE PRECISION NULL DEFAULT 25'
                )
            else:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN grace FLOAT NULL DEFAULT 25")
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.grace", table)
        except Exception as e:
            app.logger.warning("location.grace migration skipped: %s", e)

    def _ensure_location_name_length():
        """Allow a full street address as the office location name."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "location"
            if table not in insp.get_table_names():
                return
            col = next((c for c in insp.get_columns(table) if c["name"] == "name"), None)
            if col is None:
                return
            length = getattr(col.get("type"), "length", None)
            if length is not None and length >= 255:
                return
            dialect = db.engine.dialect.name
            if dialect == "sqlite":
                return
            if dialect == "postgresql":
                stmt = text(f'ALTER TABLE "{table}" ALTER COLUMN name TYPE VARCHAR(255)')
            else:
                stmt = text(f"ALTER TABLE {table} MODIFY COLUMN name VARCHAR(255) NOT NULL")
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Widened %s.name to VARCHAR(255)", table)
        except Exception as e:
            app.logger.warning("location.name length migration skipped: %s", e)

    def _ensure_crm_tables():
        """Create sales CRM tables when missing (additive)."""
        try:
            from sqlalchemy import inspect

            from .models.crm import CrmActivity, CrmDeal

            names = set(inspect(db.engine).get_table_names())
            if "crm_deals" not in names:
                CrmDeal.__table__.create(db.engine, checkfirst=True)
                app.logger.info("crm_deals table created")
            if "crm_activities" not in names:
                CrmActivity.__table__.create(db.engine, checkfirst=True)
                app.logger.info("crm_activities table created")
        except Exception as e:
            app.logger.warning("crm tables ensure skipped: %s", e)

    def _ensure_geo_punch_attempts_table():
        """Create geo_punch_attempts audit table for Geo Analytics (additive)."""
        try:
            from sqlalchemy import inspect

            insp = inspect(db.engine)
            if "geo_punch_attempts" in insp.get_table_names():
                return
            from .models.geo_punch_attempt import GeoPunchAttempt  # noqa: F401

            GeoPunchAttempt.__table__.create(db.engine, checkfirst=True)
            app.logger.info("geo_punch_attempts table created")
        except Exception as e:
            app.logger.warning("geo_punch_attempts ensure skipped: %s", e)

    def _ensure_geo_analytics_indexes():
        """Composite indexes for geo analytics dashboards (idempotent)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "geo_punch_attempts"
            if table not in insp.get_table_names():
                return
            existing = {ix["name"] for ix in insp.get_indexes(table)}
            dialect = db.engine.dialect.name
            wanted = [
                ("ix_geo_attempts_created_decision", ["created_at", "geo_decision"]),
                ("ix_geo_attempts_created_office", ["created_at", "office_id"]),
                ("ix_geo_attempts_created_policy", ["created_at", "policy_action"]),
                ("ix_geo_attempts_created_browser", ["created_at", "browser"]),
                ("ix_geo_attempts_decision_created", ["geo_decision", "created_at"]),
            ]
            with db.engine.begin() as conn:
                for name, cols in wanted:
                    if name in existing:
                        continue
                    col_sql = ", ".join(cols)
                    if dialect == "postgresql":
                        conn.execute(
                            text(
                                f'CREATE INDEX IF NOT EXISTS {name} ON "{table}" ({col_sql})'
                            )
                        )
                    else:
                        try:
                            conn.execute(text(f"CREATE INDEX {name} ON {table} ({col_sql})"))
                        except Exception as idx_err:
                            app.logger.warning("index %s skipped: %s", name, idx_err)
            app.logger.info("geo analytics indexes ensured")
        except Exception as e:
            app.logger.warning("geo analytics indexes ensure skipped: %s", e)

    def _ensure_geo_config_tables():
        """Config override + version history tables for Admin tuning UI."""
        try:
            from .models.geo_config_change import GeoConfigChange, GeoConfigOverride  # noqa: F401

            GeoConfigOverride.__table__.create(db.engine, checkfirst=True)
            GeoConfigChange.__table__.create(db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("geo config tables ensure skipped: %s", e)

    def _ensure_geo_engine_comparisons_table():
        """Shadow-mode Legacy vs V2 comparison table (Phase 6)."""
        try:
            from .models.geo_engine_comparison import GeoEngineComparison  # noqa: F401

            GeoEngineComparison.__table__.create(db.engine, checkfirst=True)
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "geo_engine_comparisons"
            if table not in insp.get_table_names():
                return
            existing = {ix["name"] for ix in insp.get_indexes(table)}
            dialect = db.engine.dialect.name
            wanted = [
                ("ix_geo_cmp_created_match", ["created_at", "decision_match"]),
                ("ix_geo_cmp_created_office", ["created_at", "office_id"]),
                ("ix_geo_cmp_diff_cat", ["difference_category", "created_at"]),
            ]
            with db.engine.begin() as conn:
                for name, cols in wanted:
                    if name in existing:
                        continue
                    col_sql = ", ".join(cols)
                    try:
                        if dialect == "postgresql":
                            conn.execute(
                                text(f'CREATE INDEX IF NOT EXISTS {name} ON "{table}" ({col_sql})')
                            )
                        else:
                            conn.execute(text(f"CREATE INDEX {name} ON {table} ({col_sql})"))
                    except Exception as idx_err:
                        app.logger.warning("index %s skipped: %s", name, idx_err)
        except Exception as e:
            app.logger.warning("geo_engine_comparisons ensure skipped: %s", e)

    def _load_geo_config_overrides():
        try:
            from .geo_analytics_service import load_overrides_into_app_config

            n = load_overrides_into_app_config(app)
            if n:
                app.logger.info("Loaded %s geo config override(s) from database", n)
        except Exception as e:
            app.logger.warning("geo config overrides load skipped: %s", e)

    def _ensure_punch_session_geo_v2_columns():
        """Optional additive geo metadata on punch_sessions (backward compatible)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "punch_sessions"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            float_type = "DOUBLE PRECISION NULL" if dialect == "postgresql" else "DOUBLE NULL"
            additions = []
            if "accuracy_m" not in existing:
                additions.append(("accuracy_m", float_type))
            if "geo_decision" not in existing:
                additions.append(("geo_decision", "VARCHAR(30) NULL"))
            if "geo_office_id" not in existing:
                additions.append(("geo_office_id", "INTEGER NULL"))
            if "confidence_score" not in existing:
                additions.append(("confidence_score", float_type))
            if not additions:
                return
            with db.engine.begin() as conn:
                for col, col_type in additions:
                    if dialect == "postgresql":
                        conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}'))
                    else:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
            app.logger.info(
                "Added punch_sessions geo v2 columns: %s", [a[0] for a in additions]
            )
        except Exception as e:
            app.logger.warning("punch_sessions geo v2 columns migration skipped: %s", e)

    def _ensure_punch_session_source_columns():
        """Additive source/closed_by for web vs biometric provenance (default NULL = legacy web)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "punch_sessions"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            additions = []
            if "source" not in existing:
                additions.append(("source", "VARCHAR(20) NULL"))
            if "closed_by" not in existing:
                additions.append(("closed_by", "VARCHAR(20) NULL"))
            if not additions:
                return
            with db.engine.begin() as conn:
                for col, col_type in additions:
                    if dialect == "postgresql":
                        conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}'))
                    else:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
            app.logger.info(
                "Added punch_sessions source columns: %s", [a[0] for a in additions]
            )
        except Exception as e:
            app.logger.warning("punch_sessions source columns migration skipped: %s", e)

    def _ensure_punch_session_work_override_columns():
        """Additive leave/holiday punch-in reason (does not cancel leave)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "punch_sessions"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            additions = []
            if "work_override_kind" not in existing:
                additions.append(("work_override_kind", "VARCHAR(20) NULL"))
            if "work_override_reason" not in existing:
                additions.append(("work_override_reason", "VARCHAR(500) NULL"))
            if not additions:
                return
            with db.engine.begin() as conn:
                for col, col_type in additions:
                    if dialect == "postgresql":
                        conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}'))
                    else:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
            app.logger.info(
                "Added punch_sessions work override columns: %s", [a[0] for a in additions]
            )
        except Exception as e:
            app.logger.warning("punch_sessions work override columns migration skipped: %s", e)

    def _ensure_biometric_schema_tables():
        """
        Phase 3A–3C: create missing biometric tables only (additive).

        Never alters admins, punch, punch_sessions, or attendance_realtime_events.
        Idempotent: safe to run on every startup.
        """
        from sqlalchemy import inspect

        insp = inspect(db.engine)
        existing = set(insp.get_table_names())

        tables_in_order = (
            ("biometric_devices", BiometricDevice),
            ("biometric_logs", BiometricLog),
            ("biometric_day_state", BiometricDayState),
            ("biometric_employee_map", BiometricEmployeeMap),
            ("biometric_attendance_day", BiometricAttendanceDay),
        )

        for table_name, model in tables_in_order:
            if table_name in existing:
                app.logger.info("BIOMETRIC_SCHEMA table %s already exists", table_name)
                continue
            try:
                model.__table__.create(bind=db.engine, checkfirst=True)
            except Exception as e:
                app.logger.error(
                    "BIOMETRIC_SCHEMA failed to create table %s: %s",
                    table_name,
                    e,
                    exc_info=True,
                )
                raise
            app.logger.info("BIOMETRIC_SCHEMA created table %s", table_name)
            existing.add(table_name)

    def _ensure_biometric_attendance_day_backfill():
        """Populate empty biometric_attendance_day from biometric_logs (idempotent)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            if "biometric_attendance_day" not in insp.get_table_names():
                return
            with db.engine.connect() as conn:
                n = conn.execute(text("SELECT COUNT(*) FROM biometric_attendance_day")).scalar()
            if n:
                return
            from .biometric.day_rollup import rebuild_attendance_days_from_logs

            rebuilt = rebuild_attendance_days_from_logs()
            db.session.commit()
            app.logger.info("BIOMETRIC_SCHEMA backfilled biometric_attendance_day rows=%s", rebuilt)
        except Exception as e:
            db.session.rollback()
            app.logger.warning("biometric_attendance_day backfill skipped: %s", e)

    def _ensure_biometric_employee_map_emp_id():
        """Additive emp_id on biometric_employee_map (HR business id; Admin.id remains FK)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "biometric_employee_map"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "emp_id" in existing:
                return
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if dialect == "postgresql":
                    conn.execute(
                        text(f'ALTER TABLE "{table}" ADD COLUMN emp_id VARCHAR(10) NULL')
                    )
                    conn.execute(
                        text(f'CREATE INDEX IF NOT EXISTS ix_bio_map_emp_id ON "{table}" (emp_id)')
                    )
                else:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN emp_id VARCHAR(10) NULL")
                    )
            app.logger.info("Added biometric_employee_map.emp_id column")
        except Exception as e:
            app.logger.warning("biometric_employee_map.emp_id migration skipped: %s", e)

    def _ensure_biometric_device_last_data_push_at():
        """Additive last_data_push_at on biometric_devices (ATTLOG stored vs heartbeat)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "biometric_devices"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "last_data_push_at" in existing:
                return
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if dialect == "postgresql":
                    conn.execute(
                        text(f'ALTER TABLE "{table}" ADD COLUMN last_data_push_at TIMESTAMP NULL')
                    )
                else:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN last_data_push_at DATETIME NULL")
                    )
            app.logger.info("Added biometric_devices.last_data_push_at column")
        except Exception as e:
            app.logger.warning("biometric_devices.last_data_push_at migration skipped: %s", e)

    def _ensure_biometric_log_reprocess_columns():
        """Additive reprocess_attempts / last_reprocess_at on biometric_logs."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "biometric_logs"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if "reprocess_attempts" not in existing:
                    if dialect == "postgresql":
                        conn.execute(
                            text(
                                f'ALTER TABLE "{table}" ADD COLUMN reprocess_attempts '
                                "INTEGER NOT NULL DEFAULT 0"
                            )
                        )
                    else:
                        conn.execute(
                            text(
                                f"ALTER TABLE {table} ADD COLUMN reprocess_attempts "
                                "INTEGER NOT NULL DEFAULT 0"
                            )
                        )
                if "last_reprocess_at" not in existing:
                    if dialect == "postgresql":
                        conn.execute(
                            text(
                                f'ALTER TABLE "{table}" ADD COLUMN last_reprocess_at TIMESTAMP NULL'
                            )
                        )
                    else:
                        conn.execute(
                            text(
                                f"ALTER TABLE {table} ADD COLUMN last_reprocess_at DATETIME NULL"
                            )
                        )
            if "reprocess_attempts" not in existing or "last_reprocess_at" not in existing:
                app.logger.info("Added biometric_logs reprocess columns")
        except Exception as e:
            app.logger.warning("biometric_logs reprocess columns migration skipped: %s", e)

    def _ensure_attendance_realtime_events_table():
        """Phase 3D SSE outbox — additive; never writes Punch / PunchSession."""
        try:
            from sqlalchemy import inspect

            insp = inspect(db.engine)
            if "attendance_realtime_events" in insp.get_table_names():
                return
            AttendanceRealtimeEvent.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Created attendance_realtime_events table")
        except Exception as e:
            app.logger.warning("attendance_realtime_events migration skipped: %s", e)

    def _ensure_biometric_hr_indexes():
        """Composite (admin_id, punch_time) index for HR biometric reporting (idempotent)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "biometric_logs"
            if table not in insp.get_table_names():
                return
            existing = {ix["name"] for ix in insp.get_indexes(table)}
            if "ix_biometric_logs_admin_punch" in existing:
                return
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if dialect == "postgresql":
                    conn.execute(
                        text(
                            'CREATE INDEX IF NOT EXISTS ix_biometric_logs_admin_punch '
                            'ON "biometric_logs" (admin_id, punch_time)'
                        )
                    )
                else:
                    try:
                        conn.execute(
                            text(
                                "CREATE INDEX ix_biometric_logs_admin_punch "
                                "ON biometric_logs (admin_id, punch_time)"
                            )
                        )
                    except Exception as idx_err:
                        app.logger.warning("biometric hr index skipped: %s", idx_err)
            app.logger.info("biometric_logs (admin_id, punch_time) index ensured")
        except Exception as e:
            app.logger.warning("biometric hr index ensure skipped: %s", e)

    def _ensure_list_indexes():
        """Composite indexes for IT, inventory and inbox lists (DB_PERF_INDEXES=0 skips)."""
        if not env_flag("DB_PERF_INDEXES", default=True):
            return
        try:
            from .db_perf import INBOX_INDEXES, IT_PERF_INDEXES, ensure_indexes

            ensure_indexes(db.engine, IT_PERF_INDEXES + INBOX_INDEXES, app.logger)
        except Exception as e:
            app.logger.warning("List performance indexes skipped: %s", e)

    def _cleanup_zero_qty_inventory_rows():
        """
        Remove legacy zero-quantity Accessories/Consumables rows that have no
        related units/licenses/logs. This keeps Inventory Overview clean.
        """
        try:
            from .models.it_models import (
                ITAssetUnit,
                ITDeletedAssetLog,
                ITInventoryItem,
                ITRemovedAsset,
                ITSoftwareLicense,
            )

            rows = ITInventoryItem.query.filter(
                db.func.lower(db.func.coalesce(ITInventoryItem.category, "")).in_(["accessories", "consumables"]),
                db.func.coalesce(ITInventoryItem.total_quantity, 0) <= 0,
                db.func.coalesce(ITInventoryItem.available_quantity, 0) <= 0,
                db.func.coalesce(ITInventoryItem.assigned_quantity, 0) <= 0,
            ).all()

            removed = 0
            for item in rows:
                has_links = any(
                    (
                        ITAssetUnit.query.filter_by(inventory_item_id=item.id).first() is not None,
                        ITSoftwareLicense.query.filter_by(inventory_item_id=item.id).first() is not None,
                        ITRemovedAsset.query.filter_by(inventory_item_id=item.id).first() is not None,
                        ITDeletedAssetLog.query.filter_by(inventory_item_id=item.id).first() is not None,
                    )
                )
                if has_links:
                    continue
                db.session.delete(item)
                removed += 1

            if removed:
                db.session.commit()
                app.logger.info("Cleaned %s legacy zero-qty inventory row(s)", removed)
            else:
                db.session.rollback()
        except Exception as e:
            db.session.rollback()
            app.logger.warning("Zero-qty inventory cleanup skipped: %s", e)

    def _ensure_it_repair_bills_table():
        try:
            from sqlalchemy import inspect
            from .models.it_models import ITRepairBill

            insp = inspect(db.engine)
            if "it_repair_bills" in set(insp.get_table_names()):
                return
            from sqlalchemy import text

            with db.engine.begin() as conn:
                conn.execute(text("SET SESSION lock_wait_timeout=5"))
                ITRepairBill.__table__.create(bind=conn, checkfirst=True)
            app.logger.info("Created table it_repair_bills")
        except Exception as e:
            app.logger.warning("IT repair bills table ensure skipped: %s", e)

    def _ensure_it_return_request_table():
        try:
            from sqlalchemy import inspect
            from .models.it_models import ITAssetReturnRequest

            insp = inspect(db.engine)
            if "it_asset_return_requests" in set(insp.get_table_names()):
                return
            ITAssetReturnRequest.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Created table it_asset_return_requests")
        except Exception as e:
            app.logger.warning("IT return request table ensure skipped: %s", e)

    def _ensure_it_return_request_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "it_asset_return_requests"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            with db.engine.begin() as conn:
                if "return_destination" not in existing:
                    conn.execute(
                        text(
                            "ALTER TABLE it_asset_return_requests "
                            "ADD COLUMN return_destination VARCHAR(30) NOT NULL DEFAULT 'available'"
                        )
                    )
                if "photos_json" not in existing:
                    conn.execute(
                        text(
                            "ALTER TABLE it_asset_return_requests "
                            "ADD COLUMN photos_json JSON NULL"
                        )
                    )
        except Exception as e:
            app.logger.warning("IT return request columns ensure skipped: %s", e)

    def _ensure_it_inventory_quantity_assignment_table():
        try:
            from sqlalchemy import inspect
            from .models.it_models import ITInventoryQuantityAssignment

            insp = inspect(db.engine)
            if "it_inventory_quantity_assignments" in set(insp.get_table_names()):
                return
            ITInventoryQuantityAssignment.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Created table it_inventory_quantity_assignments")
        except Exception as e:
            app.logger.warning("IT inventory quantity assignment table ensure skipped: %s", e)

    def _fix_it_inventory_category_mismatches():
        """Fast SQL fixes for legacy mis-tagged inventory_category (no full-table ORM load)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            if "it_inventory_items" not in set(insp.get_table_names()):
                return
            existing = {c["name"] for c in insp.get_columns("it_inventory_items")}
            if "inventory_category" not in existing:
                return

            dialect = db.engine.dialect.name
            updates = [
                (
                    "Transport Assets",
                    "LOWER(TRIM(category)) = 'vehicle' AND "
                    "COALESCE(inventory_category, '') <> 'Transport Assets'",
                ),
                (
                    "Infrastructure Assets",
                    "LOWER(TRIM(category)) = 'equipment' AND "
                    "COALESCE(inventory_category, '') <> 'Infrastructure Assets'",
                ),
                (
                    "IT Assets",
                    "LOWER(TRIM(category)) IN "
                    "('hardware', 'software', 'accessories', 'consumables') AND "
                    "COALESCE(inventory_category, '') <> 'IT Assets'",
                ),
            ]
            total = 0
            with db.engine.begin() as conn:
                for new_cat, where_sql in updates:
                    if dialect == "postgresql":
                        stmt = text(
                            f'UPDATE it_inventory_items SET inventory_category = :cat '
                            f"WHERE {where_sql}"
                        )
                    else:
                        stmt = text(
                            f"UPDATE it_inventory_items SET inventory_category = :cat "
                            f"WHERE {where_sql}"
                        )
                    result = conn.execute(stmt, {"cat": new_cat})
                    total += result.rowcount or 0
            if total:
                app.logger.info(
                    "Corrected inventory_category on %s inventory row(s)", total
                )
        except Exception as e:
            app.logger.warning("IT inventory_category mismatch fix skipped: %s", e)

    def _ensure_it_office_stock_deployment_table():
        try:
            from sqlalchemy import inspect, text
            from .models.it_models import ITOfficeStockDeployment

            insp = inspect(db.engine)
            table = "it_office_stock_deployments"
            if table not in set(insp.get_table_names()):
                ITOfficeStockDeployment.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table it_office_stock_deployments")
                return

            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if "inventory_category" not in existing:
                    if dialect == "postgresql":
                        conn.execute(
                            text(
                                f'ALTER TABLE "{table}" ADD COLUMN inventory_category '
                                "VARCHAR(60) NOT NULL DEFAULT 'Fixed Assets'"
                            )
                        )
                    else:
                        conn.execute(
                            text(
                                f"ALTER TABLE {table} ADD COLUMN inventory_category "
                                "VARCHAR(60) NOT NULL DEFAULT 'Fixed Assets'"
                            )
                        )
                if "asset_unit_id" not in existing:
                    # Avoid FK in ALTER — some MySQL/MariaDB builds fail and abort app startup.
                    if dialect == "postgresql":
                        conn.execute(
                            text(
                                f'ALTER TABLE "{table}" ADD COLUMN asset_unit_id INTEGER NULL'
                            )
                        )
                    else:
                        conn.execute(
                            text(
                                f"ALTER TABLE {table} ADD COLUMN asset_unit_id INTEGER NULL"
                            )
                        )
        except Exception as e:
            app.logger.warning("IT office stock deployment table ensure skipped: %s", e)

    def _rename_office_assets_to_fixed():
        """Keep stored inventory tabs in step with the Fixed Assets label."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            dialect = db.engine.dialect.name
            tables = (
                "it_inventory_items",
                "it_office_stock_deployments",
                "it_asset_units",
                "it_asset_transitions",
                "it_deleted_asset_logs",
                "it_removed_assets",
            )
            with db.engine.begin() as conn:
                for table in tables:
                    if table not in set(insp.get_table_names()):
                        continue
                    cols = {c["name"] for c in insp.get_columns(table)}
                    if "inventory_category" not in cols:
                        continue
                    q = (
                        text(f'UPDATE "{table}" SET inventory_category = :new WHERE inventory_category = :old')
                        if dialect == "postgresql"
                        else text(f"UPDATE {table} SET inventory_category = :new WHERE inventory_category = :old")
                    )
                    conn.execute(q, {"new": "Fixed Assets", "old": "Office Assets"})
        except Exception as e:
            app.logger.warning("Office Assets rename skipped: %s", e)

    def _ensure_it_asset_transitions_table():
        """P0: create empty it_asset_transitions table (writes start in P1)."""
        try:
            from sqlalchemy import inspect
            from .models.it_models import ITAssetTransition

            insp = inspect(db.engine)
            table = "it_asset_transitions"
            if table not in set(insp.get_table_names()):
                ITAssetTransition.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table it_asset_transitions (ITAM P0 schema)")
            else:
                existing = {c["name"] for c in insp.get_columns(table)}
                if "inventory_category" not in existing:
                    from sqlalchemy import text

                    dialect = db.engine.dialect.name
                    coltype = "VARCHAR(60) NULL"
                    if dialect == "postgresql":
                        stmt = text(f'ALTER TABLE "{table}" ADD COLUMN inventory_category {coltype}')
                    else:
                        stmt = text(f"ALTER TABLE {table} ADD COLUMN inventory_category {coltype}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column it_asset_transitions.inventory_category")
        except Exception as e:
            app.logger.warning("IT asset transitions table ensure skipped: %s", e)

    def _ensure_it_asset_reviews_table():
        """Append-only device review log (independent of lifecycle transitions)."""
        try:
            from sqlalchemy import inspect
            from .models.it_models import ITAssetReview

            insp = inspect(db.engine)
            table = "it_asset_reviews"
            if table not in set(insp.get_table_names()):
                ITAssetReview.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table it_asset_reviews")
        except Exception as e:
            app.logger.warning("IT asset reviews table ensure skipped: %s", e)

    def _ensure_it_asset_lifecycle_columns():
        """P3: dual-write columns on it_asset_units + it_asset_custodies table."""
        try:
            from sqlalchemy import inspect, text
            from .models.it_models import ITAssetCustody

            insp = inspect(db.engine)
            table = "it_asset_units"
            if table in set(insp.get_table_names()):
                existing = {c["name"] for c in insp.get_columns(table)}
                dialect = db.engine.dialect.name
                cols = [
                    ("lifecycle_status", "VARCHAR(40) NULL"),
                    ("custody_type", "VARCHAR(20) NULL"),
                ]
                for col, col_type in cols:
                    if col in existing:
                        continue
                    if dialect == "postgresql":
                        stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                    else:
                        stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.%s", table, col)

                if "custody_json" not in existing:
                    if dialect == "postgresql":
                        stmt = text(f'ALTER TABLE "{table}" ADD COLUMN custody_json JSONB NULL')
                    elif dialect == "mysql":
                        stmt = text(f"ALTER TABLE {table} ADD COLUMN custody_json JSON NULL")
                    else:
                        stmt = text(f"ALTER TABLE {table} ADD COLUMN custody_json TEXT NULL")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.custody_json", table)

            custody_table = "it_asset_custodies"
            if custody_table not in set(insp.get_table_names()):
                ITAssetCustody.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table it_asset_custodies (ITAM P3 schema)")
        except Exception as e:
            app.logger.warning("IT asset lifecycle ensure skipped: %s", e)

    def _ensure_it_inventory_item_photos_column():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "it_inventory_items"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "photos_json" in existing:
                return

            dialect = db.engine.dialect.name
            if dialect == "postgresql":
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN photos_json JSONB NULL')
            elif dialect == "mysql":
                stmt = text(f"ALTER TABLE {table} ADD COLUMN photos_json JSON NULL")
            else:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN photos_json TEXT NULL")

            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.photos_json", table)
        except Exception as e:
            app.logger.warning("it_inventory_items photos_json ensure skipped: %s", e)

    def _ensure_it_inventory_stock_columns():
        """Office stock fields: vendor, purchase_date, receipts, location, notes."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "it_inventory_items"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name

            specs = [
                ("archived_at", "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"),
                ("vendor", "VARCHAR(150) NULL"),
                ("purchase_date", "DATE NULL"),
                ("location", "VARCHAR(120) NULL"),
                ("notes", "VARCHAR(500) NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)

            if "receipts_json" not in existing:
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN receipts_json JSONB NULL')
                elif dialect == "mysql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN receipts_json JSON NULL")
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN receipts_json TEXT NULL")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.receipts_json", table)
        except Exception as e:
            app.logger.warning("it_inventory_items stock columns ensure skipped: %s", e)

    def _ensure_it_deleted_log_name_column():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "it_deleted_asset_logs"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "deleted_by_name" in existing:
                return
            dialect = db.engine.dialect.name
            if dialect == "postgresql":
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN deleted_by_name VARCHAR(120) NULL')
            else:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN deleted_by_name VARCHAR(120) NULL")
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.deleted_by_name", table)
        except Exception as e:
            app.logger.warning("it_deleted_asset_logs deleted_by_name ensure skipped: %s", e)

    def _ensure_daily_checkout_tables():
        try:
            from .models.loan_case import LoanCase
            from sqlalchemy import inspect, text
            from .models.daily_checkout import (
                DailyCheckoutAssignment,
                DailyCheckoutDocument,
                DailyCheckoutEvent,
                DailyCheckoutOutbox,
                DailyCheckoutRequest,
                DailyCheckoutReturn,
                DailyEmployeeOpenHold,
                DailyUnitHold,
                EmployeeSignature,
            )

            insp = inspect(db.engine)
            names = set(insp.get_table_names())
            for model in (
                EmployeeSignature,
                DailyCheckoutRequest,
                DailyEmployeeOpenHold,
                DailyUnitHold,
                DailyCheckoutAssignment,
                DailyCheckoutReturn,
                DailyCheckoutDocument,
                DailyCheckoutEvent,
                DailyCheckoutOutbox,
                LoanCase,
            ):
                if model.__tablename__ not in names:
                    model.__table__.create(bind=db.engine, checkfirst=True)
                    app.logger.info("Created table %s", model.__tablename__)

            units = "it_asset_units"
            if units in set(inspect(db.engine).get_table_names()):
                existing = {c["name"] for c in inspect(db.engine).get_columns(units)}
                if "is_daily_pool" not in existing:
                    dialect = db.engine.dialect.name
                    col = "TINYINT(1) NOT NULL DEFAULT 0" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT FALSE"
                    stmt = text(f"ALTER TABLE {units} ADD COLUMN is_daily_pool {col}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column it_asset_units.is_daily_pool")

            req_table = "daily_checkout_requests"
            if req_table in set(inspect(db.engine).get_table_names()):
                req_cols = {c["name"] for c in inspect(db.engine).get_columns(req_table)}
                if "items_json" not in req_cols:
                    dialect = db.engine.dialect.name
                    if dialect == "postgresql":
                        coltype = "JSONB NULL"
                    elif dialect == "mysql":
                        coltype = "JSON NULL"
                    else:
                        coltype = "TEXT NULL"
                    stmt = text(f"ALTER TABLE {req_table} ADD COLUMN items_json {coltype}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column daily_checkout_requests.items_json")

                asg_table = "daily_checkout_assignments"
                if asg_table in set(inspect(db.engine).get_table_names()):
                    asg_cols = {c["name"] for c in inspect(db.engine).get_columns(asg_table)}
                    if "fulfillment_json" not in asg_cols:
                        dialect = db.engine.dialect.name
                        if dialect == "postgresql":
                            coltype = "JSONB NULL"
                        elif dialect == "mysql":
                            coltype = "JSON NULL"
                        else:
                            coltype = "TEXT NULL"
                        stmt = text(f"ALTER TABLE {asg_table} ADD COLUMN fulfillment_json {coltype}")
                        with db.engine.begin() as conn:
                            conn.execute(stmt)
                        app.logger.info("Added column daily_checkout_assignments.fulfillment_json")

            # Allow multiple day-use units per request (drop unique on request_id).
            # MySQL: FK on request_id uses the unique index — add a non-unique index first.
            holds_table = "daily_unit_holds"
            fk_index_name = "ix_daily_unit_holds_request_id_nu"

            def _migrate_daily_unit_holds_allow_multi_unit():
                if holds_table not in set(inspect(db.engine).get_table_names()):
                    return
                dialect = db.engine.dialect.name
                table_insp = inspect(db.engine)
                indexes = table_insp.get_indexes(holds_table) or []
                unique_on_request = []
                non_unique_on_request = []
                for ix in indexes:
                    cols = list(ix.get("column_names") or [])
                    name = ix.get("name")
                    if not name or cols != ["request_id"]:
                        continue
                    if ix.get("unique"):
                        unique_on_request.append(name)
                    else:
                        non_unique_on_request.append(name)
                for uq in table_insp.get_unique_constraints(holds_table) or []:
                    cols = list(uq.get("column_names") or [])
                    name = uq.get("name")
                    if name and cols == ["request_id"] and name not in unique_on_request:
                        unique_on_request.append(name)

                if not unique_on_request:
                    if not non_unique_on_request and dialect == "mysql":
                        with db.engine.begin() as conn:
                            conn.execute(
                                text(
                                    f"ALTER TABLE {holds_table} ADD INDEX `{fk_index_name}` (`request_id`)"
                                )
                            )
                        app.logger.info(
                            "Added non-unique index %s on %s.request_id",
                            fk_index_name,
                            holds_table,
                        )
                    return

                with db.engine.begin() as conn:
                    if dialect == "mysql":
                        if not non_unique_on_request:
                            conn.execute(
                                text(
                                    f"ALTER TABLE {holds_table} ADD INDEX `{fk_index_name}` (`request_id`)"
                                )
                            )
                        for name in unique_on_request:
                            conn.execute(
                                text(f"ALTER TABLE {holds_table} DROP INDEX `{name}`")
                            )
                    elif dialect == "postgresql":
                        if not non_unique_on_request:
                            conn.execute(
                                text(
                                    f'CREATE INDEX IF NOT EXISTS "{fk_index_name}" '
                                    f"ON {holds_table} (request_id)"
                                )
                            )
                        for name in unique_on_request:
                            conn.execute(
                                text(
                                    f'ALTER TABLE {holds_table} DROP CONSTRAINT IF EXISTS "{name}"'
                                )
                            )
                            conn.execute(text(f'DROP INDEX IF EXISTS "{name}"'))
                    # SQLite: unique drop needs table rebuild; out of scope for prod MySQL.

                app.logger.info(
                    "Dropped unique on %s.request_id (%s); multi-unit holds enabled",
                    holds_table,
                    ", ".join(unique_on_request),
                )

            _migrate_daily_unit_holds_allow_multi_unit()
        except Exception as e:
            app.logger.warning("Day-use checkout tables ensure skipped: %s", e)

    def _ensure_ex_employee_doc_tables():
        try:
            from sqlalchemy import inspect
            from .models.ex_employee_documents import ExEmployeeDocShare, ExEmployeeDocFile

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            if "ex_employee_doc_shares" not in tables:
                ExEmployeeDocShare.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table ex_employee_doc_shares")
            if "ex_employee_doc_files" not in tables:
                ExEmployeeDocFile.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table ex_employee_doc_files")
        except Exception as e:
            app.logger.warning("ex_employee_doc tables ensure skipped: %s", e)

    def _ensure_otp_login_table():
        """Ensure otps table supports email OTP login columns."""
        try:
            from sqlalchemy import inspect, text
            from .models.otp import OTP

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            dialect = db.engine.dialect.name
            if "otps" not in tables:
                OTP.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table otps")
                return

            existing = {c["name"] for c in insp.get_columns("otps")}
            additions = []
            if "identifier" not in existing:
                additions.append(
                    "identifier VARCHAR(120) NULL" if dialect != "postgresql"
                    else "identifier VARCHAR(120) NULL"
                )
            if "channel" not in existing:
                additions.append("channel VARCHAR(20) NULL")
            if "otp_hash" not in existing:
                additions.append("otp_hash VARCHAR(128) NULL")
            if "admin_id" not in existing:
                additions.append("admin_id INTEGER NULL")
            if "expires_at" not in existing:
                additions.append(
                    "expires_at TIMESTAMP NULL" if dialect == "postgresql"
                    else "expires_at DATETIME NULL"
                )
            if "attempts" not in existing:
                additions.append("attempts INTEGER NULL DEFAULT 0")

            for col_def in additions:
                col_name = col_def.split()[0]
                stmt = text(f"ALTER TABLE otps ADD COLUMN {col_def}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column otps.%s", col_name)
        except Exception as e:
            app.logger.warning("otp login table ensure skipped: %s", e)

    def _ensure_assessment_tables():
        try:
            from sqlalchemy import inspect, text
            from .models.assessment import AssessmentInvite

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            dialect = db.engine.dialect.name
            if "assessment_invites" not in tables:
                AssessmentInvite.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table assessment_invites")
            else:
                existing = {c["name"] for c in insp.get_columns("assessment_invites")}
                if "recording_path" not in existing:
                    if dialect == "postgresql":
                        stmt = text(
                            'ALTER TABLE "assessment_invites" ADD COLUMN recording_path VARCHAR(300) NULL'
                        )
                    else:
                        stmt = text(
                            "ALTER TABLE assessment_invites ADD COLUMN recording_path VARCHAR(300) NULL"
                        )
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column assessment_invites.recording_path")
                existing = {c["name"] for c in insp.get_columns("assessment_invites")}
                if "recording_first_viewed_at" not in existing:
                    if dialect == "postgresql":
                        stmt = text(
                            'ALTER TABLE "assessment_invites" ADD COLUMN recording_first_viewed_at TIMESTAMP NULL'
                        )
                    else:
                        stmt = text(
                            "ALTER TABLE assessment_invites ADD COLUMN recording_first_viewed_at DATETIME NULL"
                        )
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column assessment_invites.recording_first_viewed_at")
        except Exception as e:
            app.logger.warning("assessment table ensure skipped: %s", e)

    def _ensure_admin_employment_status_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "admins"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            additions = [
                ("employment_status", "VARCHAR(20) NULL"),
                ("employment_status_effective_from", "DATE NULL"),
                ("probation_start_date", "DATE NULL"),
                ("probation_end_date", "DATE NULL"),
                ("probation_duration_months", "INTEGER NULL"),
            ]
            for col, col_type in additions:
                if col in existing:
                    continue
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("admins employment_status columns ensure skipped: %s", e)

    def _ensure_employee_employment_status_history_table():
        try:
            from sqlalchemy import inspect
            from .models.employee_employment_status_history import EmployeeEmploymentStatusHistory

            insp = inspect(db.engine)
            if "employee_employment_status_history" in set(insp.get_table_names()):
                return
            EmployeeEmploymentStatusHistory.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Created table employee_employment_status_history")
        except Exception as e:
            app.logger.warning("employee_employment_status_history table ensure skipped: %s", e)

    def _backfill_admin_employment_status():
        try:
            from sqlalchemy import inspect
            from .employment_status import backfill_legacy_employment_status

            insp = inspect(db.engine)
            if "admins" not in insp.get_table_names():
                return
            cols = {c["name"] for c in insp.get_columns("admins")}
            if "employment_status" not in cols:
                return
            n = backfill_legacy_employment_status(commit=True)
            if n:
                app.logger.info("Backfilled employment_status for %s employee(s)", n)
        except Exception as e:
            app.logger.warning("employment_status backfill skipped: %s", e)

    def _ensure_employee_circle_history_table():
        try:
            from sqlalchemy import inspect
            from .models.employee_circle_history import EmployeeCircleHistory

            insp = inspect(db.engine)
            if "employee_circle_history" in set(insp.get_table_names()):
                return
            EmployeeCircleHistory.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Created table employee_circle_history")
        except Exception as e:
            app.logger.warning("employee_circle_history table ensure skipped: %s", e)

    def _ensure_deployed_customers_table():
        try:
            from sqlalchemy import inspect, text
            from .models.deployed_customer import DeployedCustomer

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            if "deployed_customers" not in tables:
                DeployedCustomer.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table deployed_customers")
                return

            # Phase 1: slug column for subdomain / DB naming.
            existing = {c["name"] for c in insp.get_columns("deployed_customers")}
            dialect = db.engine.dialect.name
            if "slug" not in existing:
                if dialect == "sqlite":
                    stmt = text(
                        'ALTER TABLE "deployed_customers" '
                        "ADD COLUMN slug VARCHAR(64) NULL"
                    )
                else:
                    stmt = text(
                        "ALTER TABLE deployed_customers "
                        "ADD COLUMN slug VARCHAR(64) NULL"
                    )
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added deployed_customers.slug")
        except Exception as e:
            app.logger.warning("deployed_customers table ensure skipped: %s", e)

    def _ensure_tenants_table():
        """Shared-DB SaaS: tenants registry + seed default tenant id=1."""
        try:
            from sqlalchemy import inspect, text
            from .models.tenant import Tenant
            from .datetime_utils import utc_now

            insp = inspect(db.engine)
            if "tenants" not in set(insp.get_table_names()):
                Tenant.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table tenants")
            else:
                from .tenant_migrations import ensure_tenant_mailbox_columns

                ensure_tenant_mailbox_columns(db.engine, app.logger)

            # Seed default tenant (existing deployment → tenant 1).
            with db.engine.begin() as conn:
                row = conn.execute(
                    text("SELECT id FROM tenants WHERE id = 1")
                ).fetchone()
                if row is None:
                    now = utc_now()
                    dialect = db.engine.dialect.name
                    if dialect == "sqlite":
                        conn.execute(
                            text(
                                "INSERT INTO tenants "
                                "(id, name, slug, plan, status, contact_email, notes, "
                                "created_at, updated_at) "
                                "VALUES (1, :name, :slug, :plan, :status, NULL, NULL, "
                                ":created_at, :updated_at)"
                            ),
                            {
                                "name": "Default",
                                "slug": "default",
                                "plan": app.config.get("CUSTOMER_PLAN") or "essential",
                                "status": "active",
                                "created_at": now,
                                "updated_at": now,
                            },
                        )
                    else:
                        conn.execute(
                            text(
                                "INSERT INTO tenants "
                                "(id, name, slug, plan, status, contact_email, notes, "
                                "created_at, updated_at) "
                                "VALUES (1, :name, :slug, :plan, :status, NULL, NULL, "
                                ":created_at, :updated_at)"
                            ),
                            {
                                "name": "Default",
                                "slug": "default",
                                "plan": app.config.get("CUSTOMER_PLAN") or "essential",
                                "status": "active",
                                "created_at": now,
                                "updated_at": now,
                            },
                        )
                    app.logger.info("Seeded default tenant id=1")
                else:
                    stored = conn.execute(
                        text("SELECT plan FROM tenants WHERE id = 1")
                    ).scalar()
                    env_plan = app.config.get("CUSTOMER_PLAN") or "essential"
                    if (stored or "").strip().lower() != env_plan:
                        app.logger.warning(
                            "Default tenant id=1 has plan=%r but CUSTOMER_PLAN=%r; "
                            "feature checks use the tenant's plan.",
                            stored,
                            env_plan,
                        )
        except Exception as e:
            app.logger.warning("tenants table ensure/seed skipped: %s", e)

    def _ensure_admin_tenant_id_column():
        """Add admins.tenant_id and backfill to default tenant (1)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "admins"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            if "tenant_id" not in existing:
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN tenant_id INTEGER NULL')
                elif dialect == "sqlite":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN tenant_id INTEGER NULL')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN tenant_id INTEGER NULL")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column admins.tenant_id")

            with db.engine.begin() as conn:
                result = conn.execute(
                    text(
                        "UPDATE admins SET tenant_id = 1 "
                        "WHERE tenant_id IS NULL"
                    )
                )
                n = result.rowcount if result.rowcount is not None else 0
                if n:
                    app.logger.info("Backfilled admins.tenant_id=1 for %s row(s)", n)
        except Exception as e:
            app.logger.warning("admins.tenant_id ensure/backfill skipped: %s", e)

    def _ensure_admin_tenant_uniques():
        """Per-tenant unique email/user_name/mobile/emp_id; admins.tenant_id NOT NULL."""
        try:
            try:
                db.session.rollback()
            except Exception:
                pass
            db.session.remove()
            from .tenant_migrations import ensure_admin_tenant_uniques

            ensure_admin_tenant_uniques(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("admins per-tenant uniques skipped: %s", e)

    def _ensure_manager_contact_tenant_id():
        """manager_contacts.tenant_id, backfilled from the linked managers' tenant."""
        try:
            from .tenant_migrations import ensure_manager_contact_tenant_id

            ensure_manager_contact_tenant_id(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("manager_contacts.tenant_id migration skipped: %s", e)

    def _ensure_it_tenant_ids():
        """tenant_id on IT inventory items, parcel/removed/deleted logs and ITAM transitions."""
        try:
            from .tenant_migrations import ensure_it_tenant_ids

            ensure_it_tenant_ids(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("IT tenant_id migration skipped: %s", e)

    def _ensure_news_feed_tenant_id():
        """news_feeds.tenant_id; existing posts go to the default tenant."""
        try:
            from .tenant_migrations import ensure_news_feed_tenant_id

            ensure_news_feed_tenant_id(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("news_feeds.tenant_id migration skipped: %s", e)

    def _ensure_company_settings_table():
        """Per-company leave / TDS / CTC settings documents."""
        try:
            from .models.company_setting import CompanySetting, DocumentBrandingAsset, EmployeeModuleAccess, EmployeeModuleAccessAudit

            CompanySetting.__table__.create(bind=db.engine, checkfirst=True)
            DocumentBrandingAsset.__table__.create(bind=db.engine, checkfirst=True)
            EmployeeModuleAccess.__table__.create(bind=db.engine, checkfirst=True)
            EmployeeModuleAccessAudit.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("company_settings table ensure skipped: %s", e)

    def _ensure_background_jobs_table():
        """Phase 6 background job status rows (exports, mass emails, recalculations)."""
        try:
            from .models.background_job import BackgroundJob

            BackgroundJob.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("background_jobs table ensure skipped: %s", e)

    def _ensure_employee_profile_change_table():
        """HR profile-change and new-signup requests that wait for Admin approval."""
        try:
            from sqlalchemy import inspect, text

            from .models.employee_profile_change import EmployeeProfileChangeRequest

            EmployeeProfileChangeRequest.__table__.create(bind=db.engine, checkfirst=True)
            insp = inspect(db.engine)
            table = "employee_profile_change_requests"
            if table not in insp.get_table_names():
                return
            columns = {c["name"]: c for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if "request_type" not in columns:
                    conn.execute(text(
                        f"ALTER TABLE {table} ADD COLUMN request_type VARCHAR(20) "
                        "NOT NULL DEFAULT 'profile_change'"
                    ))
                if "signup_payload" not in columns:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN signup_payload TEXT NULL"))
                employee_col = columns.get("employee_admin_id")
                if employee_col is not None and employee_col.get("nullable") is False:
                    if dialect == "mysql":
                        conn.execute(text(
                            f"ALTER TABLE {table} MODIFY employee_admin_id INT NULL"
                        ))
                    elif dialect == "postgresql":
                        conn.execute(text(
                            f"ALTER TABLE {table} ALTER COLUMN employee_admin_id DROP NOT NULL"
                        ))
        except Exception as e:
            app.logger.warning("employee_profile_change_requests table ensure skipped: %s", e)

    def _ensure_upload_path_columns():
        """Widen upload path columns that must hold tenants/{id}/... keys."""
        try:
            from .tenant_migrations import ensure_upload_path_columns

            ensure_upload_path_columns(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("Upload path column widen skipped: %s", e)

    def _ensure_master_data_tenant_ids():
        """tenant_id on departments/circles, holidays and HR policies; per-tenant uniques."""
        try:
            from .tenant_migrations import ensure_master_data_tenant_ids

            ensure_master_data_tenant_ids(db.engine, app.logger)
            from .tenant_migrations import ensure_holiday_calendar_circle_column

            ensure_holiday_calendar_circle_column(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("master data tenant_id migration skipped: %s", e)

    def _ensure_recruitment_tenant_ids():
        """tenant_id on job requisitions, candidates, headcount budgets and compensation setup."""
        try:
            from .tenant_migrations import ensure_compensation_tenant_ids, ensure_recruitment_tenant_ids

            ensure_recruitment_tenant_ids(db.engine, app.logger)
            ensure_compensation_tenant_ids(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("recruitment tenant_id migration skipped: %s", e)

    def _ensure_biometric_tenant_ids():
        """tenant_id on biometric devices and the HR read model; per-tenant read-model unique key."""
        try:
            from .tenant_migrations import ensure_biometric_tenant_ids

            ensure_biometric_tenant_ids(db.engine, app.logger)
        except Exception as e:
            app.logger.warning("biometric tenant_id migration skipped: %s", e)

    def _ensure_leave_balance_defaults():
        """Align leave_balances total/used columns with model (DEFAULT 0, no data change)."""
        try:
            from sqlalchemy import inspect, text
            from .models.attendance import LeaveBalance

            insp = inspect(db.engine)
            tables = set(insp.get_table_names())
            if "leave_balances" not in tables:
                LeaveBalance.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table leave_balances")
                return

            dialect = db.engine.dialect.name
            float_type = "DOUBLE" if dialect == "mysql" else "FLOAT"
            for col in (
                "total_privilege_leave",
                "total_casual_leave",
                "total_compensatory_leave",
                "used_privilege_leave",
                "used_casual_leave",
                "used_comp_leave",
            ):
                existing = {c["name"] for c in insp.get_columns("leave_balances")}
                if col not in existing:
                    if dialect == "mysql":
                        stmt = text(
                            f"ALTER TABLE leave_balances ADD COLUMN {col} "
                            f"{float_type} NOT NULL DEFAULT 0"
                        )
                    else:
                        stmt = text(
                            f'ALTER TABLE leave_balances ADD COLUMN "{col}" '
                            f"{float_type} NOT NULL DEFAULT 0"
                        )
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column leave_balances.%s", col)
                else:
                    if dialect == "mysql":
                        stmt = text(
                            f"ALTER TABLE leave_balances MODIFY {col} "
                            f"{float_type} NOT NULL DEFAULT 0"
                        )
                    else:
                        stmt = text(
                            f'ALTER TABLE leave_balances ALTER COLUMN "{col}" '
                            f"SET DEFAULT 0"
                        )
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
        except Exception as e:
            app.logger.warning("leave_balances defaults ensure skipped: %s", e)

    def _ensure_ctc_breakup_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "ctc_breakups"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            additions = []
            if "annual_ctc" not in existing:
                additions.append(
                    ("annual_ctc", 'DOUBLE PRECISION NULL' if dialect == "postgresql" else "FLOAT NULL")
                )
            if "mediclaim_yearly" not in existing:
                additions.append(
                    ("mediclaim_yearly", 'DOUBLE PRECISION NULL' if dialect == "postgresql" else "FLOAT NULL")
                )
            float_cols = (
                "hra_pct",
                "annual_ctc_computed",
                "esic_employer",
                "deductions_total",
                "gratuity_yearly",
                "gratuity_monthly",
                "employer_pf_yearly",
                "employer_pf_monthly",
                "employer_esic_yearly",
                "employer_esic_monthly",
                "epf_pct",
            )
            for col in float_cols:
                if col not in existing:
                    additions.append(
                        (col, 'DOUBLE PRECISION NULL' if dialect == "postgresql" else "FLOAT NULL")
                    )
            if "epf_mode" not in existing:
                additions.append(
                    ("epf_mode", "VARCHAR(20) NULL" if dialect == "postgresql" else "VARCHAR(20) NULL")
                )
            if "ptax_month" not in existing:
                additions.append(
                    ("ptax_month", "VARCHAR(7) NULL" if dialect == "postgresql" else "VARCHAR(7) NULL")
                )
            phase1_float_cols = (
                "dearness_allowance",
                "special_allowance",
                "conveyance_allowance",
                "medical_allowance",
                "lta_allowance",
                "variable_ctc_annual",
                "pf_admin_yearly",
                "pf_admin_monthly",
                "edli_yearly",
                "edli_monthly",
                "statutory_bonus_yearly",
                "statutory_bonus_monthly",
                "lwf_employer_yearly",
                "lwf_employee_yearly",
            )
            for col in phase1_float_cols:
                if col not in existing:
                    additions.append(
                        (col, 'DOUBLE PRECISION NULL' if dialect == "postgresql" else "FLOAT NULL")
                    )
            if "include_pf_admin_in_ctc" not in existing:
                additions.append(
                    (
                        "include_pf_admin_in_ctc",
                        "BOOLEAN NULL DEFAULT TRUE"
                        if dialect == "postgresql"
                        else "TINYINT(1) NULL DEFAULT 1",
                    )
                )
            if "include_edli_in_ctc" not in existing:
                additions.append(
                    (
                        "include_edli_in_ctc",
                        "BOOLEAN NULL DEFAULT TRUE"
                        if dialect == "postgresql"
                        else "TINYINT(1) NULL DEFAULT 1",
                    )
                )
            if "ptax_state" not in existing:
                additions.append(("ptax_state", "VARCHAR(2) NULL"))
            if "esic_covered" not in existing:
                additions.append(
                    (
                        "esic_covered",
                        "BOOLEAN NULL DEFAULT FALSE"
                        if dialect == "postgresql"
                        else "TINYINT(1) NULL DEFAULT 0",
                    )
                )
            phase3_bool_cols = (
                "include_statutory_bonus_in_ctc",
                "include_lwf_in_ctc",
            )
            for col in phase3_bool_cols:
                if col not in existing:
                    additions.append(
                        (
                            col,
                            "BOOLEAN NULL DEFAULT FALSE"
                            if dialect == "postgresql"
                            else "TINYINT(1) NULL DEFAULT 0",
                        )
                    )
            if "effective_from" not in existing:
                additions.append(("effective_from", "DATE NULL"))
            phase7_float_cols = (
                "vpf_monthly",
                "nps_employer_pct",
                "reimbursement_monthly",
            )
            for col in phase7_float_cols:
                if col not in existing:
                    additions.append(
                        (col, "NUMERIC(14,2) NULL" if dialect == "postgresql" else "DECIMAL(14,2) NULL")
                    )
            phase7_bool_cols = (
                "include_nps_in_ctc",
                "is_metro_hra",
            )
            for col in phase7_bool_cols:
                if col not in existing:
                    additions.append(
                        (
                            col,
                            "BOOLEAN NULL DEFAULT FALSE"
                            if dialect == "postgresql"
                            else "TINYINT(1) NULL DEFAULT 0",
                        )
                    )
            for col, col_type in additions:
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("ctc_breakups column migration skipped: %s", e)

    def _ensure_upload_doc_identity_columns():
        """Aadhaar/PAN/bank metadata on upload_docs (numbers before file upload)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "upload_docs"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            specs = [
                ("aadhaar_number", "VARCHAR(12) NULL"),
                ("pan_number", "VARCHAR(10) NULL"),
                ("bank_account_number", "VARCHAR(30) NULL"),
                ("bank_name", "VARCHAR(120) NULL"),
                ("bank_branch_code", "VARCHAR(20) NULL"),
                ("ifsc_code", "VARCHAR(11) NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("upload_docs identity columns ensure skipped: %s", e)

    def _ensure_probation_review_columns():
        """Phase 1 probation workflow columns on probation_reviews."""
        try:
            from sqlalchemy import inspect, text
            from .models.probation import ProbationReview

            insp = inspect(db.engine)
            table = ProbationReview.__tablename__
            if table not in insp.get_table_names():
                ProbationReview.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table %s", table)
                return

            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            specs = [
                ("status", "VARCHAR(30) NULL"),
                ("followup_reminder_sent_at", "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"),
                ("overdue_escalation_sent_at", "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"),
                ("manager_recommendation", "VARCHAR(30) NULL"),
                ("hr_decision", "VARCHAR(20) NULL"),
                ("hr_decided_at", "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"),
                ("hr_decided_by_admin_id", "INTEGER NULL"),
                ("extended_until", "DATE NULL"),
                ("hr_notes", "TEXT NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("probation_reviews column migration skipped: %s", e)

    def _ensure_monthly_payroll_tds_columns():
        try:
            from sqlalchemy import inspect, text
            insp = inspect(db.engine)
            table = MonthlyPayroll.__tablename__
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            specs = [
                ("tds_computed", "DECIMAL(14,2) NULL"),
                ("tds_final", "DECIMAL(14,2) NULL"),
                ("lwf_computed", "DECIMAL(14,2) NULL"),
                ("lwf_final", "DECIMAL(14,2) NULL"),
                ("arrears_gross_computed", "DECIMAL(14,2) NULL"),
                ("arrears_gross_final", "DECIMAL(14,2) NULL"),
                ("leave_encashment_computed", "DECIMAL(14,2) NULL"),
                ("leave_encashment_final", "DECIMAL(14,2) NULL"),
                ("loan_recovery_computed", "DECIMAL(14,2) NULL"),
                ("loan_recovery_final", "DECIMAL(14,2) NULL"),
                ("reimbursement_computed", "DECIMAL(14,2) NULL"),
                ("reimbursement_final", "DECIMAL(14,2) NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("monthly_payrolls TDS columns ensure skipped: %s", e)

    def _ensure_ctc_revision_table():
        try:
            from .models.ctc_breakup_revision import CTCBreakupRevision

            CTCBreakupRevision.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("ctc_breakup_revisions table ensure skipped: %s", e)

    def _ensure_ctc_change_request_table():
        try:
            from .models.ctc_change_request import CTCChangeRequest

            CTCChangeRequest.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("ctc_change_requests table ensure skipped: %s", e)

    def _ensure_payroll_lifecycle_tables():
        try:
            from .models.employee_salary_loan import EmployeeSalaryLoan
            from .models.fnf_settlement import FnfSettlement
            from .models.salary_revision_request import SalaryRevisionRequest
            from .models.hr_policy import HRPolicyDocument, PolicyAcknowledgment

            EmployeeSalaryLoan.__table__.create(bind=db.engine, checkfirst=True)
            FnfSettlement.__table__.create(bind=db.engine, checkfirst=True)
            SalaryRevisionRequest.__table__.create(bind=db.engine, checkfirst=True)
            HRPolicyDocument.__table__.create(bind=db.engine, checkfirst=True)
            PolicyAcknowledgment.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("payroll lifecycle tables ensure skipped: %s", e)

    def _ensure_phase3_hr_tables():
        """Phase 3 — ATS, increment cycles, headcount budgets, salary revision columns."""
        try:
            from sqlalchemy import inspect, text
            from .models.recruitment import JobRequisition, Candidate, Offer
            from .models.increment_cycle import IncrementCycle
            from .models.headcount_budget import HeadcountBudget
            from .models.salary_revision_request import SalaryRevisionRequest

            JobRequisition.__table__.create(bind=db.engine, checkfirst=True)
            Candidate.__table__.create(bind=db.engine, checkfirst=True)
            Offer.__table__.create(bind=db.engine, checkfirst=True)
            IncrementCycle.__table__.create(bind=db.engine, checkfirst=True)
            HeadcountBudget.__table__.create(bind=db.engine, checkfirst=True)

            from .models.compensation_band import CompensationBand
            CompensationBand.__table__.create(bind=db.engine, checkfirst=True)
            from .models.merit_matrix import MeritMatrixEntry
            MeritMatrixEntry.__table__.create(bind=db.engine, checkfirst=True)

            table = SalaryRevisionRequest.__tablename__
            insp = inspect(db.engine)
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            new_cols = {
                "increment_cycle_id": "INTEGER NULL",
                "revision_type": "VARCHAR(20) NOT NULL DEFAULT 'probation'",
                "proposed_annual_ctc": "DOUBLE PRECISION NULL" if dialect == "postgresql" else "FLOAT NULL",
                "manager_notes": "TEXT NULL",
                "manager_proposed_at": "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL",
                "manager_proposed_by_admin_id": "INTEGER NULL",
                "hr_approved_at": "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL",
                "hr_approved_by_admin_id": "INTEGER NULL",
            }
            for col, col_type in new_cols.items():
                if col in existing:
                    continue
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                if dialect != "postgresql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("phase3 HR tables ensure skipped: %s", e)

    def _ensure_phase6_hr_columns():
        """Phase 6 — offer acceptance columns on candidate_offers."""
        try:
            from sqlalchemy import inspect, text
            from .models.recruitment import Offer

            Offer.__table__.create(bind=db.engine, checkfirst=True)
            insp = inspect(db.engine)
            table = Offer.__tablename__
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            new_cols = {
                "acceptance_token_hash": "VARCHAR(64) NULL",
                "acceptance_expires_at": "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL",
                "accepted_at": "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL",
                "accepted_by_name": "VARCHAR(150) NULL",
            }
            for col, col_type in new_cols.items():
                if col in existing:
                    continue
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                if dialect != "postgresql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("phase6 HR columns ensure skipped: %s", e)

    def _ensure_payroll_batch_tables():
        try:
            from .models.payroll_batch import PayrollBatch, PayrollBatchMember

            from .models.finance_event import FinanceEvent
            from .models.payroll_opening import PayrollOpening
            PayrollOpening.__table__.create(bind=db.engine, checkfirst=True)
            FinanceEvent.__table__.create(bind=db.engine, checkfirst=True)
            PayrollBatch.__table__.create(bind=db.engine, checkfirst=True)
            PayrollBatchMember.__table__.create(bind=db.engine, checkfirst=True)
        except Exception as e:
            app.logger.warning("payroll_batches table ensure skipped: %s", e)

    def _ensure_payroll_governance_columns():
        """Phase 8 — payroll status, statutory bonus, audit log."""
        try:
            from sqlalchemy import inspect, text
            from .models.monthly_payroll import MonthlyPayroll
            from .models.payroll_audit_log import PayrollAuditLog

            PayrollAuditLog.__table__.create(bind=db.engine, checkfirst=True)
            from .models.compensation_view_log import CompensationViewLog

            CompensationViewLog.__table__.create(bind=db.engine, checkfirst=True)

            insp = inspect(db.engine)
            table = MonthlyPayroll.__tablename__
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            float_cols = (
                "statutory_bonus_computed",
                "statutory_bonus_final",
            )
            for col in float_cols:
                if col in existing:
                    continue
                col_type = "NUMERIC(14,2) NULL" if dialect == "postgresql" else "DECIMAL(14,2) NULL"
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                if dialect != "postgresql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
            if "status" not in existing:
                col_type = (
                    "VARCHAR(20) NOT NULL DEFAULT 'draft'"
                    if dialect == "postgresql"
                    else "VARCHAR(20) NOT NULL DEFAULT 'draft'"
                )
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN status {col_type}')
                if dialect != "postgresql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN status {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.status", table)
            if "status_changed_at" not in existing:
                ts_type = "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL"
                stmt = text(f"ALTER TABLE {table} ADD COLUMN status_changed_at {ts_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.status_changed_at", table)
            if "status_changed_by_admin_id" not in existing:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN status_changed_by_admin_id INTEGER NULL")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.status_changed_by_admin_id", table)
        except Exception as e:
            app.logger.warning("payroll governance columns ensure skipped: %s", e)

    def _ensure_leave_application_columns():
        """HR on-behalf leave tracking on leave_applications."""
        try:
            from sqlalchemy import inspect, text
            from .models.attendance import LeaveApplication

            insp = inspect(db.engine)
            table = LeaveApplication.__tablename__
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            additions = {
                "applied_by_admin_id": "INTEGER NULL",
                "applied_on_behalf": (
                    "BOOLEAN NOT NULL DEFAULT FALSE"
                    if dialect == "postgresql"
                    else "BOOLEAN NOT NULL DEFAULT 0"
                ),
                "decision_history": "JSON NULL",
                "greyed_from_status": "VARCHAR(20) NULL",
                "final_approved_at": "TIMESTAMP NULL" if dialect == "postgresql" else "DATETIME NULL",
            }
            for col, col_type in additions.items():
                if col in existing:
                    continue
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                if dialect != "postgresql":
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)

            from .models.attendance import WorkFromHomeApplication

            wfh_table = WorkFromHomeApplication.__tablename__
            if wfh_table in insp.get_table_names():
                wfh_existing = {c["name"] for c in insp.get_columns(wfh_table)}
                for col in ("greyed_from_status", "final_approved_at", "decision_history"):
                    if col in wfh_existing:
                        continue
                    col_type = additions[col]
                    stmt = text(f"ALTER TABLE {wfh_table} ADD COLUMN {col} {col_type}")
                    if dialect == "postgresql":
                        stmt = text(f'ALTER TABLE "{wfh_table}" ADD COLUMN {col} {col_type}')
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.%s", wfh_table, col)
        except Exception as e:
            app.logger.warning("leave_applications column migration skipped: %s", e)

    def _ensure_attendance_regularization_table():
        try:
            from .models.attendance import AttendanceRegularization

            AttendanceRegularization.__table__.create(bind=db.engine, checkfirst=True)
            AttendanceChangeRequest.__table__.create(bind=db.engine, checkfirst=True)
            app.logger.info("Ensured table attendance_regularizations")
        except Exception as e:
            app.logger.warning("attendance_regularizations table ensure skipped: %s", e)

    def _ensure_employee_tax_declarations_table():
        try:
            from sqlalchemy import inspect, text
            from .models.employee_tax_declaration import (
                EmployeeTaxDeclaration,
                TaxDeclarationApprovalHistory,
                TaxDeclarationDocument,
                TaxDeclarationItem,
            )

            for model in (
                EmployeeTaxDeclaration,
                TaxDeclarationItem,
                TaxDeclarationDocument,
                TaxDeclarationApprovalHistory,
            ):
                model.__table__.create(bind=db.engine, checkfirst=True)

            insp = inspect(db.engine)
            table = EmployeeTaxDeclaration.__tablename__
            if table in insp.get_table_names():
                existing = {c["name"] for c in insp.get_columns(table)}
                dialect = db.engine.dialect.name
                specs = [
                    ("regime_declaration_accepted", "TINYINT(1) NOT NULL DEFAULT 0" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT FALSE"),
                    ("new_regime_acknowledged", "TINYINT(1) NOT NULL DEFAULT 0" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT FALSE"),
                    ("final_declaration_accepted", "TINYINT(1) NOT NULL DEFAULT 0" if dialect == "mysql" else "BOOLEAN NOT NULL DEFAULT FALSE"),
                    ("declaration_place", "VARCHAR(120) NULL"),
                    ("declaration_signed_at", "DATE NULL"),
                    ("reviewed_by_admin_id", "INTEGER NULL"),
                    ("reviewed_at", "DATETIME NULL"),
                    ("rejection_reason", "TEXT NULL"),
                    ("declaration_phase", "VARCHAR(20) NOT NULL DEFAULT 'provisional'"),
                    ("final_proof_status", "VARCHAR(30) NULL"),
                    ("final_proof_submitted_at", "DATETIME NULL"),
                    ("final_proof_reviewed_at", "DATETIME NULL"),
                    ("final_proof_rejection_reason", "TEXT NULL"),
                ]
                for col, col_type in specs:
                    if col in existing:
                        continue
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.%s", table, col)

            history_table = TaxDeclarationApprovalHistory.__tablename__
            if "approved_snapshot" not in {c["name"] for c in insp.get_columns(history_table)}:
                with db.engine.begin() as conn:
                    conn.execute(text("ALTER TABLE tax_approval_history ADD COLUMN approved_snapshot JSON NULL"))

            item_table = TaxDeclarationItem.__tablename__
            if item_table in insp.get_table_names():
                item_existing = {c["name"] for c in insp.get_columns(item_table)}
                item_specs = [
                    ("final_amount", "FLOAT NULL"),
                ]
                for col, col_type in item_specs:
                    if col in item_existing:
                        continue
                    stmt = text(f"ALTER TABLE {item_table} ADD COLUMN {col} {col_type}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.%s", item_table, col)

            doc_table = TaxDeclarationDocument.__tablename__
            if doc_table in insp.get_table_names():
                doc_existing = {c["name"] for c in insp.get_columns(doc_table)}
                doc_specs = [
                    ("section_code", "VARCHAR(40) NULL"),
                    ("item_code", "VARCHAR(60) NULL"),
                ]
                for col, col_type in doc_specs:
                    if col in doc_existing:
                        continue
                    stmt = text(f"ALTER TABLE {doc_table} ADD COLUMN {col} {col_type}")
                    with db.engine.begin() as conn:
                        conn.execute(stmt)
                    app.logger.info("Added column %s.%s", doc_table, col)
        except Exception as e:
            app.logger.warning("employee_tax_declarations table ensure skipped: %s", e)

    def _ensure_employee_accounts_regime_columns():
        try:
            from sqlalchemy import inspect, text
            from .models.employee_accounts import EmployeeAccounts

            table = EmployeeAccounts.__tablename__
            insp = inspect(db.engine)
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            specs = [
                ("tax_regime_override", "VARCHAR(80) NULL"),
                ("tax_regime_override_reason", "TEXT NULL"),
                ("tax_regime_override_at", "DATETIME NULL"),
                ("tax_regime_override_by_admin_id", "INTEGER NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("employee_accounts regime columns ensure skipped: %s", e)

    def _ensure_form16_parsed_columns():
        try:
            from sqlalchemy import inspect, text
            from .models.news_feed import Form16

            table = Form16.__tablename__
            insp = inspect(db.engine)
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            specs = [
                ("parsed_gross_salary", "DECIMAL(14,2) NULL"),
                ("parsed_tds_deducted", "DECIMAL(14,2) NULL"),
                ("parsed_taxable_income", "DECIMAL(14,2) NULL"),
                ("parsed_annual_tax", "DECIMAL(14,2) NULL"),
                ("data_source", "VARCHAR(30) NULL"),
                ("certificate_type", "VARCHAR(30) NULL"),
                ("part_type", "VARCHAR(20) NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("form16 parsed columns ensure skipped: %s", e)

    def _ensure_employee_exit_history_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "employee_exit_history"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            specs = [
                ("last_working_day", "DATE NULL"),
                ("notice_shortfall_days", "INTEGER NULL"),
                ("resignation_date_snapshot", "DATE NULL"),
                ("force_override", "BOOLEAN NULL"),
                ("force_override_reason", "TEXT NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                if dialect == "mysql" and col == "force_override":
                    col_type = "TINYINT(1) NULL"
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("employee_exit_history columns ensure skipped: %s", e)

    def _ensure_admin_exit_login_until_column():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "admins"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            if "exit_login_until" in existing:
                return
            dialect = db.engine.dialect.name
            col_type = "DATE NULL"
            if dialect == "postgresql":
                stmt = text(f'ALTER TABLE "{table}" ADD COLUMN exit_login_until {col_type}')
            else:
                stmt = text(f"ALTER TABLE {table} ADD COLUMN exit_login_until {col_type}")
            with db.engine.begin() as conn:
                conn.execute(stmt)
            app.logger.info("Added column %s.exit_login_until", table)
        except Exception as e:
            app.logger.warning("admins.exit_login_until ensure skipped: %s", e)

    def _ensure_offboarding_reminder_table():
        try:
            from sqlalchemy import inspect
            from .models.offboarding_reminder import OffboardingReminderLog

            insp = inspect(db.engine)
            if "offboarding_reminder_logs" not in insp.get_table_names():
                OffboardingReminderLog.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table offboarding_reminder_logs")
        except Exception as e:
            app.logger.warning("offboarding_reminder_logs ensure skipped: %s", e)

    def _ensure_noc_application_requests_table():
        try:
            from sqlalchemy import inspect, text
            from .models.seperation import NocApplicationRequest

            if NocApplicationRequest.__tablename__ not in inspect(db.engine).get_table_names():
                NocApplicationRequest.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table %s", NocApplicationRequest.__tablename__)
            columns = {column["name"] for column in inspect(db.engine).get_columns(NocApplicationRequest.__tablename__)}
            with db.engine.begin() as connection:
                if "hr_remarks" not in columns:
                    connection.execute(text("ALTER TABLE noc_application_requests ADD COLUMN hr_remarks TEXT"))
                if "hr_document_path" not in columns:
                    connection.execute(text("ALTER TABLE noc_application_requests ADD COLUMN hr_document_path VARCHAR(500)"))
        except Exception as e:
            app.logger.warning("noc_application_requests ensure skipped: %s", e)

    def _ensure_official_email_requests_table():
        try:
            from sqlalchemy import inspect
            from .models.official_email_request import OfficialEmailRequest

            if OfficialEmailRequest.__tablename__ not in inspect(db.engine).get_table_names():
                OfficialEmailRequest.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table %s", OfficialEmailRequest.__tablename__)
        except Exception as e:
            app.logger.warning("official_email_requests ensure skipped: %s", e)

    def _ensure_asset_assignment_requests_table():
        try:
            from sqlalchemy import inspect
            from .models.asset_assignment_request import AssetAssignmentRequest

            if AssetAssignmentRequest.__tablename__ not in inspect(db.engine).get_table_names():
                AssetAssignmentRequest.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table %s", AssetAssignmentRequest.__tablename__)
        except Exception as e:
            app.logger.warning("asset_assignment_requests ensure skipped: %s", e)

    def _ensure_employee_archive_rehire_columns():
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "employee_archive"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            specs = [
                ("rehire_eligible", "BOOLEAN NULL"),
                ("rehire_cooldown_until", "DATE NULL"),
                ("rehire_notes", "TEXT NULL"),
            ]
            for col, col_type in specs:
                if col in existing:
                    continue
                if dialect == "mysql" and col == "rehire_eligible":
                    col_type = "TINYINT(1) NULL"
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.%s", table, col)
        except Exception as e:
            app.logger.warning("employee_archive rehire columns ensure skipped: %s", e)

    def _ensure_resignations_status_varchar():
        """Ensure resignations.status accepts values like Revoked (not a tight ENUM)."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "resignations"
            if table not in insp.get_table_names():
                return
            dialect = db.engine.dialect.name
            if dialect != "mysql" and dialect != "mariadb":
                return
            row = None
            with db.engine.connect() as conn:
                row = conn.execute(text("SHOW COLUMNS FROM resignations LIKE 'status'")).fetchone()
            if not row:
                return
            # row: Field, Type, Null, Key, Default, Extra
            col_type = (row[1] or "").decode() if isinstance(row[1], (bytes, bytearray)) else str(row[1] or "")
            if "enum" in col_type.lower() or "varchar" not in col_type.lower():
                with db.engine.begin() as conn:
                    conn.execute(text("ALTER TABLE resignations MODIFY status VARCHAR(32) NULL"))
                app.logger.info("Widened resignations.status to VARCHAR(32)")
        except Exception as e:
            app.logger.warning("resignations.status ensure skipped: %s", e)

    def _ensure_resignations_hr_remarks():
        """HR remarks when submitting separation for Admin exit approval."""
        try:
            from sqlalchemy import inspect, text

            insp = inspect(db.engine)
            table = "resignations"
            if table not in insp.get_table_names():
                return
            cols = {c["name"] for c in insp.get_columns(table)}
            if "hr_remarks" in cols:
                return
            dialect = db.engine.dialect.name
            with db.engine.begin() as conn:
                if dialect in ("mysql", "mariadb"):
                    conn.execute(text("ALTER TABLE resignations ADD COLUMN hr_remarks TEXT NULL"))
                else:
                    conn.execute(text("ALTER TABLE resignations ADD COLUMN hr_remarks TEXT"))
            app.logger.info("Added column resignations.hr_remarks")
        except Exception as e:
            app.logger.warning("resignations.hr_remarks ensure skipped: %s", e)

    def _ensure_exit_interview_table():
        try:
            from sqlalchemy import inspect
            from .models.exit_interview import ExitInterview

            insp = inspect(db.engine)
            if "exit_interviews" not in insp.get_table_names():
                ExitInterview.__table__.create(bind=db.engine, checkfirst=True)
                app.logger.info("Created table exit_interviews")
        except Exception as e:
            app.logger.warning("exit_interviews table ensure skipped: %s", e)

    def _ensure_comp_off_gain_dedupe_key():
        """Unique Sunday punch key + one-time collapse of triplicate Comp Off rows."""
        try:
            from sqlalchemy import inspect, text
            from .compoff_utils import dedupe_duplicate_sunday_compoff_gains

            insp = inspect(db.engine)
            table = "comp_off_gains"
            if table not in insp.get_table_names():
                return
            existing = {c["name"] for c in insp.get_columns(table)}
            dialect = db.engine.dialect.name
            if "dedupe_key" not in existing:
                if dialect == "postgresql":
                    stmt = text(f'ALTER TABLE "{table}" ADD COLUMN dedupe_key VARCHAR(64) NULL')
                else:
                    stmt = text(f"ALTER TABLE {table} ADD COLUMN dedupe_key VARCHAR(64) NULL")
                with db.engine.begin() as conn:
                    conn.execute(stmt)
                app.logger.info("Added column %s.dedupe_key", table)

            # Unique index (MySQL/Postgres: multiple NULLs allowed)
            index_name = "uq_comp_off_gains_dedupe_key"
            try:
                indexes = {ix["name"] for ix in insp.get_indexes(table)}
            except Exception:
                indexes = set()
            if index_name not in indexes:
                if dialect == "postgresql":
                    idx_stmt = text(
                        f'CREATE UNIQUE INDEX IF NOT EXISTS {index_name} ON "{table}" (dedupe_key)'
                    )
                else:
                    idx_stmt = text(
                        f"CREATE UNIQUE INDEX {index_name} ON {table} (dedupe_key)"
                    )
                try:
                    with db.engine.begin() as conn:
                        conn.execute(idx_stmt)
                    app.logger.info("Created unique index %s", index_name)
                except Exception as idx_err:
                    app.logger.warning("comp_off_gains unique index skipped: %s", idx_err)

            removed = dedupe_duplicate_sunday_compoff_gains()
            if removed:
                db.session.commit()
                app.logger.info(
                    "Removed %s duplicate Sunday Comp Off gain(s) on startup", removed
                )
            else:
                db.session.commit()
        except Exception as e:
            db.session.rollback()
            app.logger.warning("comp_off_gains dedupe_key ensure skipped: %s", e)

    def _repair_duplicate_open_punch_sessions():
        """
        On restart: remove same-day duplicate open sessions (keep earliest IN).
        Idempotent; never deletes a lone open session or any closed session.
        """
        try:
            from .punch_auto_close import repair_duplicate_open_sessions

            summary = repair_duplicate_open_sessions(lookback_days=7)
            if summary.get("sessions_removed"):
                db.session.commit()
                app.logger.info(
                    "DUPLICATE_OPEN_SESSION_REPAIR punch_rows=%s removed=%s kept=%s removed_ids=%s",
                    summary.get("punch_rows_fixed"),
                    summary.get("sessions_removed"),
                    summary.get("kept_ids"),
                    summary.get("removed_ids"),
                )
            else:
                db.session.rollback()
        except Exception as e:
            db.session.rollback()
            app.logger.warning("Duplicate open session repair skipped: %s", e)

    with app.app_context():
        try:
            db.session.rollback()
        except Exception:
            pass
        db.session.remove()
        try:
            if os.getenv("SCHEMA_ALIGN_ON_START", "1").strip() != "0":
                from .schema_align import align_schema

                summary = align_schema(db, logger=app.logger)
                if summary.get("created_tables") or summary.get("added_columns"):
                    app.logger.info(
                        "schema align created=%s added=%s errors=%s",
                        summary.get("created_tables") or [],
                        summary.get("added_columns") or [],
                        len(summary.get("errors") or []),
                    )
        except Exception as e:
            app.logger.warning("schema align skipped: %s", e)
        try:
            try:
                NotificationState.__table__.create(bind=db.engine, checkfirst=True)
            except SQLAlchemyError:
                # Another worker may have created the table during startup.
                if not inspect(db.engine).has_table(NotificationState.__tablename__):
                    raise
            app.config["NOTIFICATION_STATE_READY"] = True
        except SQLAlchemyError:
            app.logger.exception("Notification delivery state table is unavailable")
        try:
            _ensure_upload_doc_identity_columns()
            _ensure_ctc_breakup_columns()
            _ensure_parcel_name_columns()
            _ensure_expense_line_item_rejection_reason()
            _ensure_expense_claim_payout_columns()
            _ensure_punch_session_auto_punched_out()
            _ensure_location_grace_column()
            _ensure_location_name_length()
            _ensure_crm_tables()
            _ensure_geo_punch_attempts_table()
            _ensure_geo_analytics_indexes()
            _ensure_geo_config_tables()
            _ensure_geo_engine_comparisons_table()
            _load_geo_config_overrides()
            _ensure_punch_session_geo_v2_columns()
            _ensure_punch_session_source_columns()
            _ensure_punch_session_work_override_columns()
            _ensure_biometric_schema_tables()
            _ensure_biometric_tenant_ids()
            _ensure_biometric_attendance_day_backfill()
            _ensure_biometric_employee_map_emp_id()
            _ensure_biometric_device_last_data_push_at()
            _ensure_biometric_log_reprocess_columns()
            _ensure_attendance_realtime_events_table()
            _ensure_biometric_hr_indexes()
            _ensure_it_repair_bills_table()
            _ensure_it_return_request_table()
            _ensure_it_return_request_columns()
            _ensure_it_inventory_quantity_assignment_table()
            _ensure_it_office_stock_deployment_table()
            _rename_office_assets_to_fixed()
            _ensure_it_asset_transitions_table()
            _ensure_it_asset_reviews_table()
            _ensure_it_asset_lifecycle_columns()
            _fix_it_inventory_category_mismatches()
            _ensure_it_inventory_item_photos_column()
            _ensure_it_inventory_stock_columns()
            _ensure_it_deleted_log_name_column()
            _ensure_daily_checkout_tables()
            _ensure_ex_employee_doc_tables()
            _ensure_otp_login_table()
            _ensure_assessment_tables()
            _ensure_employee_circle_history_table()
            _ensure_admin_employment_status_columns()
            _ensure_employee_employment_status_history_table()
            _backfill_admin_employment_status()
            _ensure_deployed_customers_table()
            _ensure_tenants_table()
            SubscriptionCatalog.__table__.create(bind=db.engine, checkfirst=True)
            CompanySubscription.__table__.create(bind=db.engine, checkfirst=True)
            from .tenant_migrations import ensure_company_country_columns, ensure_tenant_kyc_status_column

            ensure_company_country_columns(db.engine, app.logger)
            ensure_tenant_kyc_status_column(db.engine, app.logger)
            try:
                TenantKybInvite.__table__.create(bind=db.engine, checkfirst=True)
                TenantKybProfile.__table__.create(bind=db.engine, checkfirst=True)
                TenantKybDocument.__table__.create(bind=db.engine, checkfirst=True)
            except Exception as kyb_exc:
                app.logger.warning("tenant KYB tables ensure skipped: %s", kyb_exc)
            _ensure_admin_tenant_id_column()
            _ensure_admin_tenant_uniques()
            _ensure_manager_contact_tenant_id()
            _ensure_it_tenant_ids()
            _ensure_list_indexes()
            _ensure_news_feed_tenant_id()
            _ensure_leave_balance_defaults()
            _ensure_probation_review_columns()
            _ensure_employee_tax_declarations_table()
            _ensure_employee_accounts_regime_columns()
            _ensure_form16_parsed_columns()
            _ensure_monthly_payroll_tds_columns()
            _ensure_ctc_revision_table()
            _ensure_ctc_change_request_table()
            _ensure_payroll_lifecycle_tables()
            _ensure_master_data_tenant_ids()
            _ensure_company_settings_table()
            _ensure_background_jobs_table()
            _ensure_employee_profile_change_table()
            _ensure_upload_path_columns()
            _ensure_phase3_hr_tables()
            _ensure_recruitment_tenant_ids()
            _ensure_phase6_hr_columns()
            _ensure_payroll_governance_columns()
            _ensure_payroll_batch_tables()
            from .compensation_money_migrations import ensure_compensation_money_columns

            ensure_compensation_money_columns(db.engine, app.logger)
            from .pii_crypto import ensure_pii_columns, migrate_legacy_pii_plaintext

            ensure_pii_columns(db.engine, app.logger)
            migrate_legacy_pii_plaintext(app.logger)
            from .money_vault import ensure_amount_blob_columns, migrate_legacy_amount_blobs

            ensure_amount_blob_columns(db.engine, app.logger)
            db.session.remove()
            migrate_legacy_amount_blobs(app.logger)
            db.session.remove()
            _ensure_leave_application_columns()
            _ensure_attendance_regularization_table()
            _ensure_employee_exit_history_columns()
            _ensure_admin_exit_login_until_column()
            _ensure_offboarding_reminder_table()
            CelebrationWish.__table__.create(bind=db.engine, checkfirst=True)
            _ensure_noc_application_requests_table()
            _ensure_official_email_requests_table()
            _ensure_asset_assignment_requests_table()
            _ensure_employee_archive_rehire_columns()
            _ensure_resignations_status_varchar()
            _ensure_resignations_hr_remarks()
            _ensure_exit_interview_table()
            _ensure_comp_off_gain_dedupe_key()
            _cleanup_zero_qty_inventory_rows()
            _repair_duplicate_open_punch_sessions()
        except Exception as e:
            app.logger.error(
                "Schema bootstrap failed (app will still start): %s", e, exc_info=True
            )

    from .commands.leave_accrual import register_leave_accrual_command
    register_leave_accrual_command(app)
    from .commands.compoff import register_compoff_command
    register_compoff_command(app)
    from .commands.probation import register_probation_command
    register_probation_command(app)
    from .commands.leave_pending_reminder import register_leave_pending_reminder_command
    register_leave_pending_reminder_command(app)
    from .commands.offboarding import register_offboarding_commands
    register_offboarding_commands(app)
    from .commands.offboarding_reminders import register_offboarding_reminders_command
    register_offboarding_reminders_command(app)
    from .commands.biometric_audit import register_biometric_audit_command
    register_biometric_audit_command(app)
    from .commands.biometric_finalize import register_biometric_finalize_command
    register_biometric_finalize_command(app)
    from .commands.biometric_attendance_day import register_biometric_attendance_day_command
    register_biometric_attendance_day_command(app)
    from .commands.biometric_reprocess import register_biometric_reprocess_command
    register_biometric_reprocess_command(app)
    from .commands.upload_relocation import register_upload_relocation_commands
    register_upload_relocation_commands(app)
    from .commands.itam_media import register_itam_media_commands
    register_itam_media_commands(app)
    from .commands.jobs_worker import register_jobs_worker_command
    register_jobs_worker_command(app)
    from .commands.compensation_keys import register_compensation_key_commands
    register_compensation_key_commands(app)

    # ---------------------------
    # APScheduler: daily HR jobs (probation, compoff, leave accrual) - no manual intervention
    # ---------------------------
    from flask_apscheduler import APScheduler
    from . import scheduler as sched_mod
    sched_mod.set_app(app)
    scheduler = APScheduler()
    app.config["SCHEDULER_API_ENABLED"] = False
    app.config["SCHEDULER_TIMEZONE"] = "Asia/Kolkata"
    app.config["SCHEDULER_JOBS"] = [
        {
            "id": "celebration_wishes",
            "func": "website.scheduler:run_celebration_wishes",
            "trigger": "interval",
            "minutes": 1,
            "max_instances": 1,
        },
        {
            "id": "it_return_mail",
            "func": "website.scheduler:run_return_mail",
            "trigger": "interval",
            "seconds": 20,
        },
        {
            "id": "daily_hr_jobs",
            "func": "website.scheduler:run_daily_hr_jobs",
            "trigger": "cron",
            "hour": 6,
            "minute": 1,
        },
        {
            "id": "auto_punch_out_scan",
            "func": "website.scheduler:run_auto_punch_out_job",
            "trigger": "interval",
            "minutes": 2,
        },
        {
            # Option A: 18:00–21:00 IST every 5s — OUT tracks latest NHQ scan.
            # Job no-ops outside the window (checked inside sync).
            "id": "biometric_last_scan_sync",
            "func": "website.scheduler:run_biometric_last_scan_sync_job",
            "trigger": "interval",
            "seconds": 5,
        },
        {
            # Fix #2: after sync window — force catch-up + single-scan OUT (fix #1).
            "id": "biometric_last_scan_catchup_evening",
            "func": "website.scheduler:run_biometric_last_scan_catchup_job",
            "trigger": "cron",
            "hour": 21,
            "minute": 5,
        },
        {
            # Fix #2: morning catch-up for any missed evening run / stale opens.
            "id": "biometric_last_scan_catchup_morning",
            "func": "website.scheduler:run_biometric_last_scan_catchup_job",
            "trigger": "cron",
            "hour": 6,
            "minute": 10,
        },
        {
            # Smart reprocess: retry mapping failures; exhaust ghost PINs.
            "id": "biometric_mapping_reprocess",
            "func": "website.scheduler:run_biometric_mapping_reprocess_job",
            "trigger": "cron",
            "hour": 6,
            "minute": 20,
        },
        {
            "id": "daily_checkout_jobs",
            "func": "website.scheduler:run_daily_checkout_job",
            "trigger": "interval",
            "minutes": 15,
        },
        {
            # Phase 6: drain pending background jobs when no dedicated worker is running.
            "id": "background_jobs_flush",
            "func": "website.scheduler:run_background_jobs_flush",
            "trigger": "interval",
            "minutes": 1,
        },
    ]
    scheduler.init_app(app)
    scheduler.start()

    from demo.gateway import Gateway
    app.wsgi_app = Gateway(app.wsgi_app)
    return app
