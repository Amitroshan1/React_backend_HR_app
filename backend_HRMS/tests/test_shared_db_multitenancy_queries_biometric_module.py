"""Module rollout — Queries, notifications / news feed and biometric stay inside one tenant."""
import importlib
import logging
import pkgutil
from datetime import date, datetime, timedelta
from io import BytesIO

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token, verify_jwt_in_request
from sqlalchemy import create_engine, inspect, text

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    # confirmation_request references a Signup model that is not defined.
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.biometric.models import BiometricAttendanceDay, BiometricDevice, BiometricLog  # noqa: E402
from website.models.Admin_models import Admin  # noqa: E402
from website.models.news_feed import NewsFeed  # noqa: E402
from website.models.notification import Notification  # noqa: E402
from website.models.query import Query  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402

HR_TYPE = "Human Resource"
TODAY = date.today()
SCAN_DAY = date(2026, 8, 20)


@pytest.fixture()
def app(monkeypatch, tmp_path):
    from website.Accounts import Accounts
    from website.Admin import admin_bp
    from website.auth import auth
    from website.biometric.hr_views import biometric_hr_bp
    from website.files import files_bp
    from website.Human_resource import hr
    from website.notifications import notifications
    from website.query import query

    monkeypatch.setattr("website.query.UPLOADS_BASE", str(tmp_path))
    app = Flask("tenancy_queries_biometric_module")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-tenancy-queries-biometric-secret-32",
        UPLOADS_ROOT=str(tmp_path),
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(auth, url_prefix="/api/auth")
    app.register_blueprint(hr, url_prefix="/api/HumanResource")
    app.register_blueprint(query, url_prefix="/api/query")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(Accounts, url_prefix="/api/Accounts")
    app.register_blueprint(files_bp, url_prefix="/api/files")
    app.register_blueprint(notifications, url_prefix="/api/notifications")
    app.register_blueprint(biometric_hr_bp, url_prefix="/api/hr/biometric")

    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"),
            Tenant(id=2, name="Two", slug="two", plan="enterprise", status="active"),
        ])
        common = dict(circle="NHQ", is_active=True, is_exited=False, doj=TODAY - timedelta(days=400))
        # Same HR email and emp_ids in both tenants; employee emails differ so recipients are visible.
        db.session.add_all([
            Admin(id=1, tenant_id=1, email="hr@x.com", emp_id="H1", first_name="One HR", emp_type=HR_TYPE, **common),
            Admin(id=2, tenant_id=1, email="alpha@x.com", emp_id="E1", first_name="Alpha Dev", emp_type="Engineering", **common),
            Admin(id=3, tenant_id=2, email="hr@x.com", emp_id="H1", first_name="Two HR", emp_type=HR_TYPE, **common),
            Admin(id=4, tenant_id=2, email="beta@x.com", emp_id="E1", first_name="Beta Dev", emp_type="Engineering",
                  circle="NHQ", is_active=True, is_exited=False, doj=TODAY.replace(year=TODAY.year - 2)),
        ])
        db.session.flush()
        db.session.add_all([
            Query(id=20, admin_id=2, title="Payslip", department=HR_TYPE, query_text="Missing payslip", status="New"),
            Query(id=40, admin_id=4, title="Payslip", department=HR_TYPE, query_text="Missing payslip", status="New"),
            NewsFeed(id=20, tenant_id=1, title="Holiday", content="Office closed", circle="All", emp_type="All"),
            NewsFeed(id=40, tenant_id=2, title="Townhall", content="Friday", circle="All", emp_type="All"),
            BiometricDevice(id=1, serial_number="DEV-ONE", name="One", is_active=True),
            BiometricDevice(id=2, tenant_id=2, serial_number="DEV-TWO", name="Two", is_active=True),
        ])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _token(app, admin_id, tenant_id, emp_type, email):
    with app.app_context():
        token = create_access_token(
            identity=str(admin_id),
            additional_claims={"email": email, "emp_type": emp_type, "tenant_id": tenant_id},
        )
    return {"Authorization": f"Bearer {token}"}


def _hr(app, tenant_id):
    return _token(app, 1 if tenant_id == 1 else 3, tenant_id, HR_TYPE, "hr@x.com")


def _emp(app, tenant_id):
    return _token(
        app, 2 if tenant_id == 1 else 4, tenant_id, "Engineering", "alpha@x.com" if tenant_id == 1 else "beta@x.com"
    )


# --- Queries ---------------------------------------------------------------


def test_department_inbox_lists_only_own_tenant_queries(app):
    c = app.test_client()
    rows = c.get("/api/query/queries", headers=_hr(app, 1)).get_json()["queries"]
    assert [r["id"] for r in rows] == [20]
    rows = c.get("/api/query/queries", headers=_hr(app, 2)).get_json()["queries"]
    assert [r["id"] for r in rows] == [40]


def test_other_tenant_query_returns_404(app):
    c = app.test_client()
    h = _hr(app, 1)
    assert c.get("/api/query/queries/40", headers=h).status_code == 404
    assert c.post("/api/query/queries/40/reply", json={"reply_text": "Looking"}, headers=h).status_code == 404
    assert c.post("/api/query/queries/40/close", headers=h).status_code == 404
    assert c.post("/api/query/queries/40/mark-read", headers=h).status_code == 404
    assert c.get("/api/query/queries/20", headers=h).status_code == 200
    with app.app_context():
        assert db.session.get(Query, 40).status == "New"


def test_new_query_notifies_only_own_tenant_department(app):
    c = app.test_client()
    resp = c.post(
        "/api/query/queries",
        json={"title": "Laptop slow", "departments": [HR_TYPE], "query_text": "Please help"},
        headers=_emp(app, 2),
    )
    assert resp.status_code == 201, resp.get_json()
    with app.app_context():
        assert [n.recipient_admin_id for n in Notification.query.all()] == [3]


def _setup_query_routing(monkeypatch, *, missing_it_mailbox=False):
    from website.models.manager_model import ManagerContact

    company = db.session.get(Tenant, 2)
    company.mailbox_hr = "hr-two@example.test"
    company.mailbox_accounts = "accounts-two@example.test"
    company.mailbox_it = None if missing_it_mailbox else "it-two@example.test"
    company.mailbox_inventory = "inventory-two@example.test"
    db.session.get(Tenant, 1).mailbox_hr = "hr-one@example.test"
    for person_id, role in [(5, "IT"), (6, "Accounts Admin"), (7, "Engineering"), (8, "Inventory"), (9, "Admin")]:
        db.session.add(Admin(
            id=person_id, tenant_id=2, email=f"staff{person_id}@example.test", emp_id=f"E{person_id}",
            first_name=role, emp_type=role, circle="NHQ", is_active=True, is_exited=False,
        ))
    db.session.flush()
    db.session.add(ManagerContact(
        tenant_id=2, circle_name="NHQ", user_type="Engineering", user_email="beta@x.com", l1_admin_id=7,
    ))
    db.session.commit()

    emails = []

    def send(**kwargs):
        emails.append(kwargs)
        return True, "Test mail accepted"

    monkeypatch.setattr("website.email.send_email_via_zeptomail", send)
    return emails


def _staff(app, person_id, role):
    return _token(app, person_id, 2, role, f"staff{person_id}@example.test")


def test_query_routes_mail_and_access_to_selected_department(app, monkeypatch):
    from website.query import _parse_query_attachments
    from website.secure_file_service import build_signed_file_url

    emails = _setup_query_routing(monkeypatch)
    c = app.test_client()
    response = c.post("/api/query/queries", headers=_emp(app, 2), data={
        "title": "Confidential HR issue",
        "query_text": "Private information",
        "department": HR_TYPE,
        "files": (BytesIO(b"Attachment content"), "note.txt"),
    })
    assert response.status_code == 201, response.get_json()
    ticket_id = response.get_json()["query_id"]
    ticket_url = f"/api/query/queries/{ticket_id}"
    assert [mail["recipient_email"] for mail in emails] == ["hr-two@example.test", "staff7@example.test"]
    assert "Private information" in emails[0]["body"]
    assert "Private information" not in emails[1]["body"]
    assert not any(mail.get("cc_emails") for mail in emails)

    ticket = db.session.get(Query, ticket_id)
    assert ticket.department == HR_TYPE
    assert [n.recipient_admin_id for n in Notification.query.filter_by(entity_id=ticket_id)] == [3]
    filename = _parse_query_attachments(ticket.photo)[0]
    storage_key = f"tenants/2/queries/{filename}"
    signed_url = build_signed_file_url(storage_key)
    department = _hr(app, 2)
    owner = _emp(app, 2)
    assert ticket_id in {row["id"] for row in c.get("/api/query/queries", headers=department).get_json()["queries"]}
    assert ticket_id in {row["id"] for row in c.get("/api/query/queries/my", headers=owner).get_json()["queries"]}
    assert c.get(signed_url).status_code == 401
    for headers in (owner, department):
        assert c.get(ticket_url, headers=headers).status_code == 200
        assert c.get(f"{ticket_url}/files/{filename}", headers=headers).data == b"Attachment content"
        assert c.get(f"/api/files/content/{storage_key}", headers=headers).data == b"Attachment content"
        assert c.get(signed_url, headers=headers).data == b"Attachment content"

    for person_id, role in [(5, "IT"), (6, "Accounts Admin"), (7, "Engineering"), (8, "Inventory")]:
        headers = _staff(app, person_id, role)
        assert c.get("/api/query/queries?department=HR", headers=headers).status_code == 403
        assert c.get(ticket_url, headers=headers).status_code == 403
        assert c.post(f"{ticket_url}/reply", headers=headers, json={"reply_text": "Private"}).status_code == 403
        assert c.post(f"{ticket_url}/close", headers=headers).status_code == 403
        assert c.get(f"{ticket_url}/files/{filename}", headers=headers).status_code == 403
        assert c.get(f"/api/files/content/{storage_key}", headers=headers).status_code == 403
        assert c.get(signed_url, headers=headers).status_code == 403
        assert c.get(f"/api/Accounts/file/{storage_key}", headers=headers).status_code == 403
    assert c.get(ticket_url, headers=_hr(app, 1)).status_code == 404
    assert c.get(f"/api/admin/queries/{ticket_id}", headers=_staff(app, 6, "Accounts Admin")).status_code == 404
    assert c.get(f"/api/admin/queries/{ticket_id}", headers=_staff(app, 9, "Admin")).status_code == 200

    # An old notification from before the fix should no longer disclose the ticket.
    db.session.add(Notification(
        recipient_admin_id=6, notif_type="query", title="Old leaked notification",
        entity_type="query", entity_id=ticket_id,
    ))
    db.session.commit()
    accounts_admin = _staff(app, 6, "Accounts Admin")
    assert c.get("/api/notifications", headers=accounts_admin).get_json()["notifications"] == []
    assert c.get("/api/notifications/unread-count", headers=accounts_admin).get_json()["unread_count"] == 0

    assert c.post(f"{ticket_url}/reply", headers=department, json={"reply_text": "HR checked"}).status_code == 201
    assert c.post(f"{ticket_url}/close", headers=department).status_code == 200
    assert [mail["recipient_email"] for mail in emails[2:]] == ["hr-two@example.test", "beta@x.com"]
    assert all("HR checked" in mail["body"] for mail in emails[2:])


def test_department_grant_and_revocation_apply_to_query_access(app, monkeypatch):
    from website.models.company_setting import EmployeeModuleAccess

    _setup_query_routing(monkeypatch)
    policy = EmployeeModuleAccess(tenant_id=2, admin_id=5, overrides={"hr": {"mode": "view"}})
    db.session.add(policy)
    db.session.commit()
    c = app.test_client()
    response = c.post("/api/query/queries", headers=_emp(app, 2), json={
        "title": "HR issue", "query_text": "HR question", "department": HR_TYPE,
    })
    assert response.status_code == 201
    ticket_id = response.get_json()["query_id"]
    headers = _staff(app, 5, "IT")
    inbox_url = "/api/query/queries?department=HR"
    ticket_url = f"/api/query/queries/{ticket_id}"
    assert c.get(inbox_url, headers=headers).status_code == 200
    assert c.get(ticket_url, headers=headers).status_code == 200
    assert c.post(f"{ticket_url}/reply", headers=headers, json={"reply_text": "HR reply"}).status_code == 403
    assert c.get("/api/notifications/unread-count", headers=headers).get_json()["query_unread_count"] == 1

    policy.overrides = {"hr": {"mode": "blocked"}}
    db.session.commit()
    assert c.get(inbox_url, headers=headers).status_code == 403
    assert c.get(ticket_url, headers=headers).status_code == 403
    assert c.get("/api/notifications/unread-count", headers=headers).get_json()["query_unread_count"] == 0


@pytest.mark.parametrize("missing_it_mailbox", [False, True])
def test_it_query_uses_it_mailbox_or_manager_only(app, monkeypatch, missing_it_mailbox):
    emails = _setup_query_routing(monkeypatch, missing_it_mailbox=missing_it_mailbox)
    c = app.test_client()
    response = c.post("/api/query/queries", headers=_emp(app, 2), json={
        "title": "Device help", "query_text": "Laptop issue", "department": "IT",
    })
    assert response.status_code == 201
    expected = ["staff7@example.test"] if missing_it_mailbox else ["it-two@example.test", "staff7@example.test"]
    assert [mail["recipient_email"] for mail in emails] == expected
    assert [n.recipient_admin_id for n in Notification.query.filter_by(entity_id=response.get_json()["query_id"])] == [5]
    assert c.get("/api/query/queries/it-inbox", headers=_staff(app, 8, "Inventory")).status_code == 403


def test_inventory_query_uses_inventory_mailbox_and_inbox(app, monkeypatch):
    emails = _setup_query_routing(monkeypatch)
    c = app.test_client()
    response = c.post("/api/query/queries", headers=_emp(app, 2), json={
        "title": "Stock count", "query_text": "Headset missing", "department": "Inventory",
    })
    assert response.status_code == 201, response.get_json()
    ticket_id = response.get_json()["query_id"]
    assert db.session.get(Query, ticket_id).department == "Inventory"
    assert [mail["recipient_email"] for mail in emails] == ["inventory-two@example.test", "staff7@example.test"]
    assert [n.recipient_admin_id for n in Notification.query.filter_by(entity_id=ticket_id)] == [8]
    inventory = _staff(app, 8, "Inventory")
    it_staff = _staff(app, 5, "IT")
    assert ticket_id in {row["id"] for row in c.get("/api/query/queries", headers=inventory).get_json()["queries"]}
    it_rows = c.get("/api/query/queries/it-inbox", headers=it_staff).get_json()["queries"]
    assert ticket_id not in {row["id"] for row in it_rows}
    assert c.get(f"/api/query/queries/{ticket_id}", headers=it_staff).status_code == 403
    assert c.get(f"/api/query/queries/{ticket_id}", headers=inventory).status_code == 200


def test_multiple_query_departments_are_rejected_before_saving(app, monkeypatch):
    emails = _setup_query_routing(monkeypatch)
    c = app.test_client()
    initial_count = Query.query.count()
    for payload in [
        {"data": {"title": "Help", "query_text": "Question", "department": ["HR", "IT"]}},
        {"json": {"title": "Help", "query_text": "Question", "department": "HR", "departments": ["Accounts"]}},
    ]:
        assert c.post("/api/query/queries", headers=_emp(app, 2), **payload).status_code == 400
    assert Query.query.count() == initial_count
    assert Notification.query.count() == 0
    assert emails == []


# --- News feed -------------------------------------------------------------


def test_news_feed_history_and_delete_are_tenant_scoped(app):
    c = app.test_client()
    items = c.get("/api/HumanResource/news-feed", headers=_hr(app, 1)).get_json()["items"]
    assert [i["id"] for i in items] == [20]
    assert c.delete("/api/HumanResource/news-feed/40", headers=_hr(app, 1)).status_code == 404

    resp = c.post("/api/HumanResource/news-feed", data={"title": "Offsite", "content": "Goa", "circle": "All", "emp_type": "All"}, headers=_hr(app, 2))
    assert resp.status_code == 201
    with app.app_context():
        assert db.session.get(NewsFeed, 40) is not None
        assert db.session.get(NewsFeed, resp.get_json()["news_feed"]["id"]).tenant_id == 2


def test_employee_dashboard_feed_is_tenant_scoped(app):
    c = app.test_client()
    items = c.get("/api/auth/news-feed", headers=_emp(app, 1)).get_json()["news_feed"]
    ids = {str(i["id"]) for i in items}
    assert "20" in ids and "40" not in ids
    # Same circle, but admin 4's work anniversary belongs to the other company.
    assert "anniversary-4" not in ids
    items = c.get("/api/auth/news-feed", headers=_emp(app, 2)).get_json()["news_feed"]
    assert "anniversary-4" in {str(i["id"]) for i in items}


def test_announcement_email_recipients_are_tenant_scoped(app):
    from website.email import news_feed_employee_emails

    with app.test_request_context(headers=_hr(app, 2)):
        verify_jwt_in_request()
        assert news_feed_employee_emails("All", "All") == ["beta@x.com", "hr@x.com"]


# --- Biometric -------------------------------------------------------------


def test_device_pin_resolves_to_device_tenant_employee(app):
    from website.biometric.mapping import resolve_biometric_employee

    with app.app_context():
        # emp_id E1 exists in both tenants; before scoping this was ambiguous and the punch was dropped.
        assert resolve_biometric_employee("E1", device_id=1).admin_id == 2
        assert resolve_biometric_employee("E1", device_id=2).admin_id == 4
        assert resolve_biometric_employee("E1", device_id=None).admin_id == 2


def _ingest_same_pin_on_both_devices(app):
    from website.biometric.day_rollup import upsert_attendance_day_from_log

    with app.app_context():
        for i, (serial, admin_id) in enumerate((("DEV-ONE", 2), ("DEV-TWO", 4)), start=1):
            log = BiometricLog(
                device_serial_number=serial, device_user_id="E1", admin_id=admin_id,
                punch_time=datetime.combine(SCAN_DAY, datetime.min.time()) + timedelta(hours=9, minutes=i),
                status="processed", idempotency_key=f"key-{i}",
            )
            db.session.add(log)
            db.session.flush()
            upsert_attendance_day_from_log(log)
        db.session.add(BiometricLog(
            device_serial_number="DEV-TWO", device_user_id="777",
            punch_time=datetime.combine(SCAN_DAY, datetime.min.time()) + timedelta(hours=10),
            status="unknown_employee", idempotency_key="key-unmapped",
        ))
        db.session.commit()


def test_read_model_keeps_same_pin_apart_per_tenant(app):
    _ingest_same_pin_on_both_devices(app)
    with app.app_context():
        rows = BiometricAttendanceDay.query.order_by(BiometricAttendanceDay.tenant_id).all()
        assert [(r.tenant_id, r.admin_id, r.device_user_id) for r in rows] == [(1, 2, "E1"), (2, 4, "E1")]


def test_biometric_hr_views_are_tenant_scoped(app):
    _ingest_same_pin_on_both_devices(app)
    c = app.test_client()
    h1, h2 = _hr(app, 1), _hr(app, 2)

    rows = c.get(f"/api/hr/biometric/summary?date={SCAN_DAY}", headers=h2).get_json()["rows"]
    assert [(r["admin_id"], r["employee_name"]) for r in rows] == [(4, "Beta Dev")]
    devices = c.get("/api/hr/biometric/devices", headers=h1).get_json()["devices"]
    assert [d["serial_number"] for d in devices] == ["DEV-ONE"]

    assert c.get(f"/api/hr/biometric/employee/2/day/{SCAN_DAY}", headers=h2).status_code == 404
    scans = c.get(f"/api/hr/biometric/employee/4/day/{SCAN_DAY}", headers=h2).get_json()["scans"]
    assert [s["device_serial_number"] for s in scans] == ["DEV-TWO"]

    unmapped = c.get(f"/api/hr/biometric/unmapped/777/day/{SCAN_DAY}", headers=h1).get_json()["scans"]
    assert unmapped == []
    unmapped = c.get(f"/api/hr/biometric/unmapped/777/day/{SCAN_DAY}", headers=h2).get_json()["scans"]
    assert len(unmapped) == 1


# --- Migrations ------------------------------------------------------------


def test_biometric_and_news_feed_tenant_migration():
    from website.tenant_migrations import ensure_biometric_tenant_ids, ensure_news_feed_tenant_id

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE admins (id INTEGER PRIMARY KEY, tenant_id INTEGER)",
            "CREATE TABLE biometric_devices (id INTEGER PRIMARY KEY, serial_number TEXT)",
            "CREATE TABLE biometric_attendance_day (id INTEGER PRIMARY KEY, admin_id INTEGER, "
            "device_user_id TEXT, attendance_date DATE)",
            "CREATE UNIQUE INDEX uq_bio_att_day_pin_date ON biometric_attendance_day (device_user_id, attendance_date)",
            "CREATE TABLE news_feeds (id INTEGER PRIMARY KEY, title TEXT)",
        ):
            conn.execute(text(ddl))
        conn.execute(text("INSERT INTO admins VALUES (2, 1), (4, 2)"))
        conn.execute(text("INSERT INTO biometric_devices VALUES (1, 'DEV-ONE')"))
        conn.execute(text(
            "INSERT INTO biometric_attendance_day VALUES "
            "(1, 2, 'E1', '2026-08-20'), (2, 4, 'E2', '2026-08-20'), (3, NULL, '777', '2026-08-20')"
        ))
        conn.execute(text("INSERT INTO news_feeds VALUES (1, 'Holiday')"))

    log = logging.getLogger("test")
    first = ensure_biometric_tenant_ids(engine, log)
    assert first["biometric_devices"] == {"added": True, "backfilled": 1}
    assert first["unique"] == {"created": True, "dropped": ["uq_bio_att_day_pin_date"], "skipped": None}
    assert ensure_news_feed_tenant_id(engine, log) == {"added": True, "backfilled": 1}

    with engine.connect() as conn:
        days = [tuple(r) for r in conn.execute(text("SELECT id, tenant_id FROM biometric_attendance_day ORDER BY id"))]
        # The same PIN + date can now exist once per tenant.
        conn.execute(text(
            "INSERT INTO biometric_attendance_day (id, tenant_id, admin_id, device_user_id, attendance_date) "
            "VALUES (4, 2, 4, 'E1', '2026-08-20')"
        ))
    assert days == [(1, 1), (2, 2), (3, 1)]
    uniques = [ix["column_names"] for ix in inspect(engine).get_indexes("biometric_attendance_day") if ix["unique"]]
    assert uniques == [["tenant_id", "device_user_id", "attendance_date"]]

    again = ensure_biometric_tenant_ids(engine, log)
    assert again["unique"] == {"created": False, "dropped": [], "skipped": None}
    assert again["biometric_attendance_day"] == {"added": False, "backfilled": 0}


def test_unassigned_device_can_be_claimed_and_only_platform_can_move_it(app):
    from website.biometric.models import BiometricDevice

    with app.app_context():
        db.session.add(BiometricDevice(id=9, serial_number="DEV-FREE", name="Free", is_active=True))
        db.session.commit()
    client = app.test_client()
    claimed = client.post(
        "/api/hr/biometric/devices/claim",
        json={"serial_number": "DEV-FREE"},
        headers=_hr(app, 2),
    )
    assert claimed.status_code == 200
    assert claimed.get_json()["device"]["tenant_id"] == 2
    assert client.post(
        "/api/hr/biometric/devices/claim",
        json={"serial_number": "DEV-TWO"},
        headers=_hr(app, 1),
    ).status_code == 404
    assert client.patch(
        "/api/hr/biometric/devices/2", json={"tenant_id": 1}, headers=_hr(app, 2)
    ).status_code == 403
    assert client.patch(
        "/api/hr/biometric/devices/1", json={"tenant_id": 2}, headers=_hr(app, 1)
    ).status_code == 403
    app.config["PLATFORM_SUPER_ADMIN_IDS"] = "1"
    assert client.patch(
        "/api/hr/biometric/devices/9", json={"tenant_id": 1}, headers=_hr(app, 1)
    ).status_code == 404
    moved = client.patch(
        "/api/hr/biometric/devices/1", json={"tenant_id": 2}, headers=_hr(app, 1)
    )
    assert moved.status_code == 200
    assert moved.get_json()["device"]["tenant_id"] == 2

def test_department_inbox_status_and_employee_history_stay_scoped(app, monkeypatch):
    monkeypatch.setattr("website.query.utc_now", lambda: datetime(2026, 12, 9, 12))
    client = app.test_client()
    headers = _hr(app, 1)
    url = "/api/query/queries"
    db.session.get(Query, 20).created_at = datetime(2026, 12, 5, 9)
    db.session.add_all([
        Query(id=21, admin_id=2, title="Older query", department=HR_TYPE, query_text="Previous month",
              status="Closed", created_at=datetime(2026, 11, 5, 9)),
        Query(id=22, admin_id=2, title="Working on it", department=HR_TYPE, query_text="Current month",
              status="Open", created_at=datetime(2026, 12, 6, 9)),
        Query(id=23, admin_id=2, title="Resolved query", department=HR_TYPE, query_text="Current month",
              status="Closed", created_at=datetime(2026, 12, 7, 9)),
        Query(id=24, admin_id=2, title="IT query", department="IT", query_text="Different department",
              status="Open", created_at=datetime(2026, 12, 8, 9)),
    ])
    db.session.commit()

    def ids(**filters):
        result = client.get(url, headers=headers, query_string=filters)
        assert result.status_code == 200, result.json
        return [row["id"] for row in result.json["queries"]]

    assert ids(month="2026-12", status="open") == [20, 22]
    assert ids(month="2026-12", status="in_progress") == [22]
    assert ids(month="2026-12", status="new") == [20]
    assert ids(month="2026-12", status="closed") == [23]
    assert ids(month="2026-11", status="open") == []
    for term in ("Alpha Dev", "ALPHA@X.COM", "e1"):
        assert ids(month="2026-12", search=term) == [20, 22, 23, 21]
    assert ids(search="E1", status="closed", circle="NHQ") == [23, 21]
    assert ids(search="E1", status="new", circle="NHQ") == [20]
    assert ids(search="E1", circle="different circle") == []
    assert ids(search="%_") == []
    assert client.get(url, headers=headers, query_string={"status": "wrong"}).status_code == 400
    assert client.get(url, headers=headers, query_string={"month": "wrong"}).status_code == 400


def test_department_inbox_pages_by_status_and_limits_search_to_three_calendar_months(app, monkeypatch):
    monkeypatch.setattr("website.query.utc_now", lambda: datetime(2027, 1, 12, 12))
    db.session.get(Query, 20).created_at = datetime(2026, 10, 31, 18, 29)
    db.session.get(Query, 40).created_at = datetime(2027, 1, 11, 9)
    db.session.add_all([
        Query(id=query_id, admin_id=2, title="New query", department=HR_TYPE,
              query_text="Needs review", status="New", created_at=datetime(2027, 1, 3, 9))
        for query_id in range(50, 70)
    ])
    db.session.add_all([
        Query(id=70, admin_id=2, title="Period boundary", department=HR_TYPE,
              query_text="First minute of November in IST", status="New", created_at=datetime(2026, 10, 31, 18, 30)),
        Query(id=71, admin_id=2, title="In progress", department=HR_TYPE,
              query_text="Current month", status="Open", created_at=datetime(2027, 1, 11, 9)),
        Query(id=72, admin_id=2, title="Closed", department=HR_TYPE,
              query_text="Current month", status="Closed", created_at=datetime(2027, 1, 11, 10)),
        Query(id=73, admin_id=2, title="Future date", department=HR_TYPE,
              query_text="Exclude future rows from search", status="New", created_at=datetime(2027, 1, 13, 9)),
    ])
    db.session.commit()

    client = app.test_client()
    headers = _hr(app, 1)
    url = "/api/query/queries"

    def get_page(**filters):
        response = client.get(url, headers=headers, query_string=filters)
        assert response.status_code == 200, response.json
        return [row["id"] for row in response.json["queries"]], response.json["pagination"]

    first, meta = get_page(search="E1", month="2026-10")
    assert first == list(range(69, 49, -1))
    assert meta == {"page": 1, "per_page": 20, "total": 23, "pages": 2}
    assert get_page(search="E1", page=2) == ([70, 71, 72], {**meta, "page": 2})
    assert get_page(search="E1", page=999) == get_page(search="E1", page=2)
    assert get_page(month="2026-10")[0] == [70, 20]
    assert get_page(month="2027-01", page=2)[0] == [50, 71, 72]
    assert get_page(search="E1", status="closed", page=2)[0] == [72]
    assert get_page(search="E1", status="in_progress", page=2) == (
        [71], {"page": 1, "per_page": 20, "total": 1, "pages": 1},
    )


def test_department_inbox_and_details_show_who_closed_the_query(app, monkeypatch):
    monkeypatch.setattr("website.query.notify_query_event", lambda *args, **kwargs: None)
    client = app.test_client()
    hr = _hr(app, 1)
    url = "/api/query/queries"
    db.session.add_all([
        Query(id=21, admin_id=2, title="Historical query", department=HR_TYPE,
              query_text="Has a closure notification", status="Closed"),
        Query(id=22, admin_id=2, title="Older query", department=HR_TYPE,
              query_text="No closure record", status="Closed"),
        Query(id=23, admin_id=2, title="Self-closed query", department=HR_TYPE,
              query_text="Employee resolved it"),
        Notification(recipient_admin_id=2, notif_type="query", title="Query Closed: Historical query",
                     body="Your query has been closed by HR@X.COM.", entity_type="query", entity_id=21),
    ])
    db.session.commit()

    close = client.post(f"{url}/20/close", headers=hr)
    assert close.status_code == 200
    assert close.json["status"] == "Closed"
    assert close.json["closed_by_name"] == "One HR"

    employee = _emp(app, 1)
    repeated_close = client.post(f"{url}/20/close", headers=employee)
    assert repeated_close.status_code == 200
    assert repeated_close.json["closed_by_name"] == "One HR"
    assert client.post(f"{url}/23/close", headers=employee).json["closed_by_name"] == "Alpha Dev"

    rows = client.get(url, headers=hr, query_string={"status": "closed"}).json["queries"]
    assert {row["id"]: row["closed_by_name"] for row in rows} == {
        20: "One HR", 21: "One HR", 22: None, 23: "Alpha Dev",
    }
    details = client.get(f"{url}/20", headers=hr).json
    assert details["query"]["closed_by_name"] == "One HR"
    assert details["query"]["employee_name"] == "Alpha Dev"
    assert details["query"]["employee_email"] == "alpha@x.com"
    assert details["query"]["emp_id"] == "E1"
    assert details["chat_messages"][0]["text"] == "Missing payslip"
    assert client.get(f"{url}/21", headers=_hr(app, 2)).status_code == 404
