"""Price snapshots, setup and trial deadlines, and shared employee seat enforcement."""

from datetime import timedelta
from decimal import Decimal
import re

from sqlalchemy import event, func, inspect, or_, select, update
from sqlalchemy.orm import Session

from . import db
from .datetime_utils import IST, ensure_utc, isoformat_api, utc_now
from .models.Admin_models import Admin
from .models.subscription import CompanySubscription, SubscriptionCatalog
from .models.tenant import TENANT_PLANS

CURRENCIES = ("INR", "USD", "UGX")


class SubscriptionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def catalog_payload():
    row = db.session.get(SubscriptionCatalog, 1)
    if row:
        return {"version": row.version, **row.settings}
    return {
        "version": 0,
        "setup_days": 14,
        "trial_days": 30,
        "trial_seats": 10,
        "plans": {
            plan: {"paid_seats": seats, "prices": dict.fromkeys(CURRENCIES)}
            for plan, seats in zip(TENANT_PLANS, (25, 100, 250))
        },
    }


def _integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise SubscriptionError(f"{label} must be a whole number from {minimum} to {maximum}.")
    return value


def _price(value, currency):
    digits = 0 if currency == "UGX" else 2
    pattern = r"[0-9]{1,12}" + (r"(?:\.[0-9]{1,2})?" if digits else "")
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise SubscriptionError(f"Enter a positive {currency} price with up to {digits} decimal places.")
    amount = Decimal(value)
    if amount <= 0:
        raise SubscriptionError(f"The {currency} price must be greater than zero.")
    return f"{amount:.{digits}f}"


def save_catalog(data):
    if not isinstance(data, dict):
        raise SubscriptionError("Enter subscription settings.")
    version = _integer(data.get("version"), "Catalog version", 0, 2_147_483_646)
    plans = data.get("plans")
    if not isinstance(plans, dict) or set(plans) != set(TENANT_PLANS):
        raise SubscriptionError("Enter settings for all three plans.")
    settings = {
        "setup_days": _integer(data.get("setup_days"), "Provisioning days", 1, 365),
        "trial_days": _integer(data.get("trial_days"), "Trial days", 1, 365),
        "trial_seats": _integer(data.get("trial_seats"), "Trial seats", 1, 100000),
        "plans": {},
    }
    for plan, values in plans.items():
        prices = values.get("prices") if isinstance(values, dict) else None
        if not isinstance(prices, dict) or set(prices) != set(CURRENCIES):
            raise SubscriptionError(f"Enter INR, USD and UGX prices for {plan.title()}.")
        seats = _integer(values.get("paid_seats"), f"{plan.title()} seats", 1, 100000)
        if seats < settings["trial_seats"]:
            raise SubscriptionError("Trial seats must fit within every paid plan's employee allowance.")
        settings["plans"][plan] = {
            "paid_seats": seats,
            "prices": {
                currency: None if plan == "enterprise" and value in (None, "") else _price(value, currency)
                for currency, value in prices.items()
            },
        }
    if version == 0:
        db.session.add(SubscriptionCatalog(id=1, version=1, settings=settings))
    else:
        saved = db.session.execute(
            update(SubscriptionCatalog)
            .where(SubscriptionCatalog.id == 1, SubscriptionCatalog.version == version)
            .values(version=version + 1, settings=settings)
        )
        if saved.rowcount != 1:
            raise SubscriptionError("The catalog changed. Reload before saving.", 409)
    return {"version": version + 1, **settings}


def country_currency(country):
    return {"india": "INR", "in": "INR", "uganda": "UGX", "ug": "UGX"}.get(country.strip().lower(), "USD")


def price_terms(plan, data, catalog, *, currency, trial_seats=None):
    values = catalog["plans"][plan]
    quote = data.get("quoted_monthly_amount")
    if (quote not in (None, "") or data.get("contract_seats") is not None) and plan != "enterprise":
        raise SubscriptionError("Custom pricing and seat allowances are available on Enterprise.")
    amount = _price(quote, currency) if quote not in (None, "") else values["prices"][currency]
    if amount is None:
        raise SubscriptionError("Enter the agreed Enterprise monthly price for this currency.")
    seats = values["paid_seats"]
    if plan == "enterprise" and data.get("contract_seats") is not None:
        minimum = catalog["trial_seats"] if trial_seats is None else trial_seats
        seats = _integer(data["contract_seats"], "Contract seats", minimum, 100000)
    return Decimal(amount), seats


def new_subscription(plan, data, country, status):
    catalog = catalog_payload()
    if not catalog["version"]:
        if "catalog_version" in data:
            raise SubscriptionError("Publish plan prices before registering a company.", 409)
        return None
    if data.get("catalog_version", catalog["version"]) != catalog["version"]:
        raise SubscriptionError("Plan prices changed. Reload registration and review the terms.", 409)
    currency = data.get("billing_currency", country_currency(country))
    if currency not in CURRENCIES:
        raise SubscriptionError("Select INR, USD or UGX.")
    mode = data.get("launch_mode", "trial")
    if mode not in ("trial", "paid"):
        raise SubscriptionError("Choose trial or paid access.")
    amount, seats = price_terms(plan, data, catalog, currency=currency)
    subscription = CompanySubscription(
        currency=currency, monthly_amount=amount, paid_seats=seats, launch_mode=mode,
        setup_days=catalog["setup_days"], trial_days=catalog["trial_days"], trial_seats=catalog["trial_seats"],
    )
    if status == "provisioning":
        subscription.setup_due_at = utc_now() + timedelta(days=subscription.setup_days)
    elif status == "active":
        open_subscription(subscription)
    return subscription


def open_subscription(subscription):
    if subscription is None:
        return
    if subscription.launch_mode == "paid":
        subscription.paid_at = subscription.paid_at or utc_now()
    elif subscription.trial_ends_at is None and subscription.paid_at is None:
        subscription.trial_ends_at = utc_now() + timedelta(days=subscription.trial_days)


def setup_overdue(subscription, now=None):
    return bool(subscription and subscription.setup_due_at
                and subscription.setup_due_at <= (now or utc_now()))


def update_company_subscription(subscription, customer, previous_status, previous_plan, data):
    action = data.get("subscription_action")
    now = utc_now()
    if action not in (None, "extend_setup", "extend_trial", "start_trial", "activate_paid"):
        raise SubscriptionError("Choose a valid subscription action.")
    if action in ("extend_setup", "extend_trial"):
        days = _integer(data.get("extension_days"), "Extension days", 1, 365)
        deadline = subscription.setup_due_at if action == "extend_setup" else subscription.trial_ends_at
        if "expected_deadline" not in data or data["expected_deadline"] != isoformat_api(deadline):
            raise SubscriptionError("The deadline changed. Reopen the company before extending it.", 409)
        if action == "extend_setup":
            if previous_status != "provisioning" or customer.status != "provisioning":
                raise SubscriptionError("Setup can be extended while the company is provisioning.", 409)
            from .models.tenant_kyb import TenantKybInvite

            subscription.setup_due_at = max(now, subscription.setup_due_at or now) + timedelta(days=days)
            invite = TenantKybInvite.query.filter_by(tenant_id=subscription.tenant_id).order_by(
                TenantKybInvite.id.desc()
            ).with_for_update().first()
            if invite and invite.status in ("sent", "in_progress", "needs_fix"):
                invite.expires_at = subscription.setup_due_at
        else:
            if customer.status != "active" or subscription.paid_at or not subscription.trial_ends_at:
                raise SubscriptionError("Only an unpaid trial can be extended.", 409)
            subscription.trial_ends_at = max(now, subscription.trial_ends_at) + timedelta(days=days)
    elif action == "start_trial":
        if customer.status != "active" or subscription.paid_at or subscription.trial_ends_at:
            raise SubscriptionError("A trial can start only once, when the workspace opens.", 409)
        subscription.launch_mode = "trial"
        if used_seats(subscription, lock=True) > subscription.trial_seats:
            raise SubscriptionError("Employee usage exceeds the trial allowance.", 409)
    elif action == "activate_paid":
        if customer.status != "active" or subscription.paid_at:
            raise SubscriptionError("Paid access can be confirmed only once for an active workspace.", 409)
        subscription.launch_mode = "paid"
    elif previous_status == "provisioning" and customer.status == "active":
        if not subscription.paid_at and not subscription.trial_ends_at:
            raise SubscriptionError("Choose Start trial or Activate paid access.", 409)

    if previous_status == "provisioning" and customer.status == "active" and setup_overdue(subscription, now):
        raise SubscriptionError("Extend the setup deadline before opening this workspace.", 409)
    if customer.status == "provisioning" and previous_status != "provisioning":
        subscription.setup_due_at = now + timedelta(days=subscription.setup_days)

    if customer.plan != previous_plan:
        catalog = catalog_payload()
        if data.get("catalog_version") != catalog["version"]:
            raise SubscriptionError("Plan prices changed. Reload and review the new terms.", 409)
        amount, seats = price_terms(
            customer.plan, data, catalog, currency=subscription.currency, trial_seats=subscription.trial_seats,
        )
        if seats < subscription.trial_seats or used_seats(subscription, lock=True) > seats:
            raise SubscriptionError("The new allowance must cover current usage and the agreed trial seats.", 409)
        subscription.monthly_amount = amount
        subscription.paid_seats = seats
    if customer.status == "active":
        open_subscription(subscription)


def trial_expired(subscription, now=None):
    return bool(subscription and not subscription.paid_at and subscription.trial_ends_at
                and subscription.trial_ends_at <= (now or utc_now()))


def require_public_workspace_write(tenant_id):
    if not workspace_accepts_changes(tenant_id):
        raise SubscriptionError("This workspace is closed for changes. Contact the company for assistance.", 403)


def workspace_accepts_changes(tenant_id):
    if tenant_id in (None, 1):
        return True
    from .tenant_context import tenant_is_accessible

    return tenant_is_accessible(tenant_id) and not trial_expired(db.session.get(CompanySubscription, tenant_id))


def _employee_seat_conditions():
    today = ensure_utc(utc_now()).astimezone(IST).date()
    return (
        or_(func.trim(Admin.emp_id) != "", func.coalesce(Admin.password, "") != ""),
        or_(
            (func.coalesce(Admin.is_active, True).is_(True)) & (func.coalesce(Admin.is_exited, False).is_(False)),
            Admin.is_exited.is_(True) & (Admin.exit_login_until >= today),
        ),
    )


def seat_ids_query(tenant_id):
    return select(Admin.id).where(Admin.tenant_id == tenant_id, *_employee_seat_conditions())


def list_subscriptions():
    seats = db.session.execute(
        select(CompanySubscription.tenant_id, func.count(Admin.id))
        .select_from(CompanySubscription).join(
            Admin, Admin.tenant_id == CompanySubscription.tenant_id,
        )
        .where(
            *_employee_seat_conditions(),
            or_(CompanySubscription.setup_admin_id.is_(None), Admin.id != CompanySubscription.setup_admin_id),
        )
        .group_by(CompanySubscription.tenant_id)
    ).all()
    return {row.tenant_id: row for row in CompanySubscription.query.all()}, dict(seats)


def used_seats(subscription, *, lock=False):
    query = seat_ids_query(subscription.tenant_id)
    if subscription.setup_admin_id is not None:
        query = query.where(Admin.id != subscription.setup_admin_id)
    if lock:
        return len(db.session.execute(query.with_for_update()).all())
    return db.session.scalar(select(func.count()).select_from(query.subquery()))


def subscription_payload(subscription, status, seats=None):
    if subscription is None:
        return None
    now = utc_now()
    if status == "provisioning":
        state = "setup_overdue" if setup_overdue(subscription, now) else "setup"
    elif subscription.paid_at:
        state = "paid"
    elif trial_expired(subscription, now):
        state = "trial_expired"
    elif subscription.trial_ends_at:
        state = "trial"
    else:
        state = "pending"
    return {
        "currency": subscription.currency,
        "monthly_amount": f"{subscription.monthly_amount:.{0 if subscription.currency == 'UGX' else 2}f}",
        "launch_mode": subscription.launch_mode,
        "has_paid_access": subscription.paid_at is not None,
        "paid_seats": subscription.paid_seats,
        "trial_seats": subscription.trial_seats,
        "trial_days": subscription.trial_days,
        "used_seats": used_seats(subscription) if seats is None else seats,
        "state": state,
        "setup_due_at": isoformat_api(subscription.setup_due_at),
        "trial_ends_at": isoformat_api(subscription.trial_ends_at),
    }


def locked_subscription(session, tenant_id):
    # Serialize competing seat changes and control-plane updates for this tenant.
    # The no-op UPDATE takes a write lock on SQLite as well as on MySQL.
    table = CompanySubscription.__table__
    session.execute(update(table).where(table.c.tenant_id == tenant_id).values(tenant_id=table.c.tenant_id))
    return session.execute(
        select(CompanySubscription).where(CompanySubscription.tenant_id == tenant_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()


def _occupies_seat(admin, today):
    if not admin.is_onboarded():
        return False
    if admin.is_exited:
        return bool(admin.exit_login_until and admin.exit_login_until >= today)
    return admin.is_active is not False


def workspace_trial_read_only():
    from flask import has_request_context, request

    return bool(has_request_context() and request.environ.get("hrms.expired_trial_read"))


def _guard_read_only():
    if workspace_trial_read_only():
        raise SubscriptionError("Your trial has ended. This workspace is read-only.", 403)


@event.listens_for(Session, "do_orm_execute")
def check_trial_bulk_writes(state):
    if state.is_insert or state.is_update or state.is_delete:
        _guard_read_only()


@event.listens_for(Session, "before_flush")
def check_employee_seats(session, _context, _instances):
    _guard_read_only()
    changes = {}
    fields = ("tenant_id", "emp_id", "password", "is_active", "is_exited", "exit_login_until")
    for row in session.new.union(session.dirty):
        if not isinstance(row, Admin) or row in session.deleted:
            continue
        tenant_id = row.tenant_id
        if tenant_id is None and row in session.new:
            from .tenant_context import get_current_tenant_id

            tenant_id = get_current_tenant_id()
        if tenant_id in (None, 1):
            continue
        if row in session.new or any(inspect(row).attrs[key].history.has_changes() for key in fields):
            changes.setdefault(tenant_id, []).append(row)
    today = ensure_utc(utc_now()).astimezone(IST).date()
    for tenant_id, rows in sorted(changes.items()):
        if not any(_occupies_seat(row, today) for row in rows):
            continue
        subscription = locked_subscription(session, tenant_id)
        if subscription is None:
            continue
        current = set(session.execute(seat_ids_query(tenant_id).with_for_update()).scalars())
        current.discard(subscription.setup_admin_id)
        delta = sum(
            int(_occupies_seat(row, today)) - int(row.id in current) for row in rows
            if subscription.setup_admin_id is None or row.id != subscription.setup_admin_id
        )
        if delta <= 0:
            continue
        if trial_expired(subscription):
            raise SubscriptionError("The trial has ended. Activate the subscription to onboard employees.", 409)
        limit = subscription.paid_seats if subscription.paid_at else subscription.trial_seats
        if len(current) + delta > limit:
            raise SubscriptionError(
                f"The employee seat limit ({limit}) has been reached. Free a seat or ask the platform administrator to increase the allowance.",
                409,
            )
