"""Leave accrual job: credits, year reset, skip reasons, catch-up, no double credit."""
import importlib
import pkgutil
from datetime import date

import pytest
from flask import Flask

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.commands.leave_accrual import _run_leave_accrual_for_date  # noqa: E402
from website.models.Admin_models import Admin  # noqa: E402
from website.models.attendance import LeaveBalance  # noqa: E402
from website.models.leave_accrual_log import LeaveAccrualLog  # noqa: E402
from website.models.notification import Notification  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402
from flask_jwt_extended import JWTManager  # noqa: E402


@pytest.fixture()
def app():
    app = Flask("leave_accrual_run")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="leave-accrual-run-secret-32bytesxx",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    with app.app_context():
        db.create_all()
        db.session.add(Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"))
        db.session.add_all(
            [
                Admin(
                    id=10,
                    tenant_id=1,
                    email="onrole@x.com",
                    emp_id="E10",
                    first_name="OnRole",
                    emp_type="Engineering",
                    is_active=True,
                    is_exited=False,
                    doj=date(2024, 1, 1),
                    employment_status="on_role",
                    employment_status_effective_from=date(2024, 1, 1),
                ),
                Admin(
                    id=11,
                    tenant_id=1,
                    email="prob@x.com",
                    emp_id="E11",
                    first_name="Probation",
                    emp_type="Engineering",
                    is_active=True,
                    is_exited=False,
                    doj=date(2026, 8, 1),
                    employment_status="probation",
                    employment_status_effective_from=date(2026, 8, 1),
                ),
            ]
        )
        db.session.add(
            LeaveBalance(
                admin_id=10,
                privilege_leave_balance=40.0,
                casual_leave_balance=3.0,
                compensatory_leave_balance=0.0,
                total_privilege_leave=40.0,
                total_casual_leave=3.0,
                used_privilege_leave=0.0,
                used_casual_leave=0.0,
                used_comp_leave=0.0,
            )
        )
        db.session.commit()
        yield app


def test_dec_20_2026_credits_two_pl_and_notifies(app):
    with app.app_context():
        summary = _run_leave_accrual_for_date(date(2026, 12, 20))
        db.session.commit()
        assert summary["pl_credits"] == 1
        assert summary["pl_days_credited"] == 2.0
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        assert lb.privilege_leave_balance == 42.0
        notes = Notification.query.filter_by(recipient_admin_id=10, notif_type="leave_accrual").all()
        assert notes
        assert "Privilege Leave" in (notes[0].body or "")
        skip = LeaveAccrualLog.query.filter(
            LeaveAccrualLog.admin_id == 11,
            LeaveAccrualLog.event_key.like("SKIP_PL%"),
        ).first()
        assert skip is not None
        assert skip.reason_code == "ON_PROBATION"


def test_dec_21_catchup_same_as_missed_20th_no_double(app):
    with app.app_context():
        _run_leave_accrual_for_date(date(2026, 12, 21))
        db.session.commit()
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        assert lb.privilege_leave_balance == 42.0
        _run_leave_accrual_for_date(date(2026, 12, 22))
        db.session.commit()
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        assert lb.privilege_leave_balance == 42.0
        pl_credits = LeaveAccrualLog.query.filter(
            LeaveAccrualLog.admin_id == 10,
            LeaveAccrualLog.event_key.like("PL_2026_12_20%"),
        ).count()
        assert pl_credits == 1


def test_dec_run_does_not_backfill_november(app):
    with app.app_context():
        _run_leave_accrual_for_date(date(2026, 12, 20))
        db.session.commit()
        nov = LeaveAccrualLog.query.filter(
            LeaveAccrualLog.admin_id == 10,
            LeaveAccrualLog.event_key.like("PL_2026_11%"),
        ).count()
        assert nov == 0


def test_year_reset_jan_catchup_cl_zero_pl_cap(app):
    with app.app_context():
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        lb.privilege_leave_balance = 50.0
        lb.casual_leave_balance = 4.0
        db.session.commit()
        _run_leave_accrual_for_date(date(2027, 1, 2))
        db.session.commit()
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        assert lb.casual_leave_balance == 0.0
        assert lb.privilege_leave_balance == 45.0
        reset = LeaveAccrualLog.query.filter_by(
            admin_id=10, event_key="YEAR_RESET_2027_01_01"
        ).first()
        assert reset is not None
        notes = Notification.query.filter_by(recipient_admin_id=10).all()
        assert any("lapsed" in (n.body or "").lower() for n in notes)


def test_2027_apr_15_bonus_and_no_2026_bonus(app):
    with app.app_context():
        _run_leave_accrual_for_date(date(2026, 12, 15))
        db.session.commit()
        assert (
            LeaveAccrualLog.query.filter(
                LeaveAccrualLog.event_key.like("PL_BONUS%")
            ).count()
            == 0
        )
        _run_leave_accrual_for_date(date(2027, 4, 15))
        db.session.commit()
        bonus = LeaveAccrualLog.query.filter_by(
            admin_id=10, event_key="PL_BONUS_2027_04_15"
        ).first()
        assert bonus is not None
        lb = LeaveBalance.query.filter_by(admin_id=10).first()
        assert lb.privilege_leave_balance == 41.0
