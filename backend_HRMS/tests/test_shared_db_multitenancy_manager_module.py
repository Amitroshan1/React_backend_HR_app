"""Module rollout — Manager: approval chains, manager panel and manager setup stay inside one tenant."""
import importlib
import logging
import pkgutil
from datetime import date, datetime, time, timedelta

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from sqlalchemy import create_engine, event, text

import website.models as models_pkg
from website import db

for _mod in pkgutil.iter_modules(models_pkg.__path__):
    # confirmation_request references a Signup model that is not defined.
    if _mod.name != "confirmation_request":
        importlib.import_module(f"website.models.{_mod.name}")

from website.models.Admin_models import Admin  # noqa: E402
from website.models.Performance import EmployeePerformance  # noqa: E402
from website.models.attendance import LeaveApplication, WorkFromHomeApplication  # noqa: E402
from website.models.manager_model import ManagerContact  # noqa: E402
from website.models.tenant import Tenant  # noqa: E402
from website.tenant_context import register_tenant_guards  # noqa: E402

TODAY = date.today()


@pytest.fixture()
def app():
    from website.manager import manager
    from website.performance_api import performance_api
    from website.query import query

    app = Flask("tenancy_manager_module")
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY="test-tenancy-manager-module-secret-32",
        TESTING=True,
    )
    db.init_app(app)
    register_tenant_guards(app, JWTManager(app))
    app.register_blueprint(query, url_prefix="/api/query")
    app.register_blueprint(manager, url_prefix="/api/manager")
    app.register_blueprint(performance_api, url_prefix="/api/performance")

    with app.app_context():
        db.create_all()
        db.session.add_all([
            Tenant(id=1, name="One", slug="default", plan="enterprise", status="active"),
            Tenant(id=2, name="Two", slug="two", plan="enterprise", status="active"),
        ])
        common = dict(circle="NHQ", is_active=True, is_exited=False, doj=TODAY - timedelta(days=400))
        # Both tenants use the same manager email, employee email and circle/emp_type.
        db.session.add_all([
            Admin(id=1, tenant_id=1, email="mgr@x.com", emp_id="M1", first_name="One Mgr", emp_type="Manager", **common),
            Admin(id=2, tenant_id=1, email="dup@x.com", emp_id="E1", first_name="Alpha Dev", emp_type="Engineering", **common),
            Admin(id=3, tenant_id=2, email="mgr@x.com", emp_id="M1", first_name="Two Mgr", emp_type="Manager", **common),
            Admin(id=4, tenant_id=2, email="dup@x.com", emp_id="E1", first_name="Beta Dev", emp_type="Engineering", **common),
        ])
        db.session.flush()
        db.session.add_all([
            ManagerContact(id=1, tenant_id=1, circle_name="NHQ", user_type="Engineering", l1_admin_id=1),
            ManagerContact(id=2, tenant_id=2, circle_name="NHQ", user_type="Engineering", l1_admin_id=3),
        ])
        for aid in (2, 4):
            db.session.add(LeaveApplication(
                id=aid * 10, admin_id=aid, leave_type="Casual Leave", reason="Family function",
                start_date=TODAY, end_date=TODAY, status="Pending",
            ))
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


def _mgr(app, tenant_id):
    admin_id = 1 if tenant_id == 1 else 3
    with app.app_context():
        token = create_access_token(
            identity=str(admin_id),
            additional_claims={"email": "mgr@x.com", "emp_type": "Manager", "tenant_id": tenant_id},
        )
    return {"Authorization": f"Bearer {token}"}


def test_employee_resolves_to_own_tenant_contact(app):
    from website.manager_utils import find_manager_contact, resolve_manager_contact_for_employee

    with app.app_context():
        assert resolve_manager_contact_for_employee(db.session.get(Admin, 2)).id == 1
        assert resolve_manager_contact_for_employee(db.session.get(Admin, 4)).id == 2
        assert find_manager_contact(db.session.get(Admin, 4)).id == 2


def test_manager_never_matches_other_tenant_contact(app):
    from website.manager_utils import get_manager_emails, is_manager_in_contact

    with app.app_context():
        mgr_one = db.session.get(Admin, 1)
        assert is_manager_in_contact(db.session.get(ManagerContact, 1), mgr_one)
        # Same email as tenant 2's L1, but a different company.
        assert not is_manager_in_contact(db.session.get(ManagerContact, 2), mgr_one)
        # A contact that links a foreign admin id does not resolve that admin.
        db.session.get(ManagerContact, 2).l2_admin_id = 1
        assert get_manager_emails(db.session.get(ManagerContact, 2)) == ["mgr@x.com"]
        assert not is_manager_in_contact(db.session.get(ManagerContact, 2), mgr_one)
        db.session.rollback()


def test_scheduler_contact_lookup_is_tenant_scoped(app):
    from website.commands.leave_pending_reminder import _get_contact_for_admin as leave_contact
    from website.commands.probation import _get_contact_for_admin as probation_contact

    with app.app_context():
        emp_two = db.session.get(Admin, 4)
        assert leave_contact(emp_two).id == 2
        assert probation_contact(emp_two).id == 2


def test_manager_lists_only_own_tenant_requests(app):
    c = app.test_client()
    rows = c.get("/api/manager/leave-requests", headers=_mgr(app, 1)).get_json()["requests"]
    assert [r["id"] for r in rows] == [20]
    members = c.get("/api/manager/team-members", headers=_mgr(app, 2)).get_json()["members"]
    assert [m["id"] for m in members] == [4]
    counts = c.get("/api/manager/pending-counts", headers=_mgr(app, 1)).get_json()["counts"]
    assert counts["leave"] == 1


@pytest.mark.parametrize(("endpoint", "model", "fields"), [
    ("leave-requests", LeaveApplication, {"leave_type": "Casual Leave"}),
    ("wfh-requests", WorkFromHomeApplication, {}),
])
def test_manager_pages_visible_requests_in_bounded_queries(app, endpoint, model, fields):
    def add(row_id, employee_id=2, status="Approved"):
        db.session.add(model(
            id=row_id, admin_id=employee_id, status=status, reason="Test request",
            start_date=TODAY, end_date=TODAY, **fields,
        ))

    for row_id in range(101, 113):
        add(row_id)
    add(114, employee_id=4)  # Another tenant
    add(115, employee_id=1)  # The manager cannot self-approve
    add(116, status="Rejected")
    db.session.commit()
    headers = _mgr(app, 1)
    client = app.test_client()
    url = f"/api/manager/{endpoint}?status=Approved"
    list_queries = []

    def capture_query(conn, cursor, statement, params, context, executemany):
        if f"FROM {model.__tablename__} " in statement and "ORDER BY" in statement:
            list_queries.append((statement, params))

    engine = db.engine
    event.listen(engine, "before_cursor_execute", capture_query)
    try:
        first = client.get(f"{url}&limit=4", headers=headers).get_json()
        assert [row["id"] for row in first["requests"]] == [112, 111, 110, 109]
        assert first["next_cursor"] == 109

        add(117)
        db.session.commit()
        second = client.get(f"{url}&limit=5&before=109", headers=headers).get_json()
        assert [row["id"] for row in second["requests"]] == [108, 107, 106, 105, 104]
        assert second["next_cursor"] == 104

        last = client.get(f"{url}&limit=5&before=104", headers=headers).get_json()
        assert [row["id"] for row in last["requests"]] == [103, 102, 101]
        assert last["next_cursor"] is None
    finally:
        event.remove(engine, "before_cursor_execute", capture_query)

    assert list_queries
    assert all("LIMIT" in statement and params[-2] <= 6 for statement, params in list_queries)


@pytest.mark.parametrize(("endpoint", "model", "fields"), [
    ("leave-requests", LeaveApplication, {"leave_type": "Casual Leave"}),
    ("wfh-requests", WorkFromHomeApplication, {}),
])
def test_pending_first_per_start_month_across_pages(app, endpoint, model, fields):
    january = date(TODAY.year + 1, 1, 2)
    december = date(TODAY.year, 12, 30)
    for row_id, day, status in [
        (201, january, "Pending"), (202, january, "Approved"),
        (203, january, "Rejected"), (204, january, "L1 Approved"),
        (205, january, "Approved"), (206, december, "Pending"),
        (207, december, "Approved"),
    ]:
        db.session.add(model(id=row_id, admin_id=2, start_date=day, end_date=day,
                             reason="Test request", status=status, **fields))
    db.session.commit()
    client = app.test_client()
    headers = _mgr(app, 1)
    url = f"/api/manager/{endpoint}?status=All"
    first = client.get(url + "&limit=4", headers=headers).get_json()
    assert [row["id"] for row in first["requests"]] == [204, 201, 205, 203]
    second = client.get(url + "&limit=5&before=" + first["next_cursor"], headers=headers).get_json()
    combined = first["requests"] + second["requests"]
    assert [row["id"] for row in combined if row["id"] >= 201] == [204, 201, 205, 203, 202, 206, 207]
    assert combined == client.get(url, headers=headers).get_json()["requests"]


def test_performance_pages_keep_submission_order_and_badge_count(app):
    for row_id, day in [(1, 5), (2, 4), (3, 3), (4, 3), (5, 3), (6, 2), (7, 7)]:
        db.session.add(EmployeePerformance(
            id=row_id, admin_id=4 if row_id == 7 else 2,
            employee_name="Employee", month=f"2026-{row_id:02d}", achievements="Test",
            submitted_at=datetime.combine(TODAY - timedelta(days=day), time.min),
            status="Submitted",
        ))
    db.session.commit()
    client = app.test_client()
    headers = _mgr(app, 1)
    url = "/api/performance/manager/queue"

    count = client.get(f"{url}?status=Submitted&count_only=1", headers=headers).get_json()
    assert count == {"success": True, "count": 6}
    first = client.get(f"{url}?status=Submitted&limit=4", headers=headers).get_json()
    assert [item["id"] for item in first["items"]] == [6, 5, 4, 3]
    last = client.get(
        url, query_string={"status": "Submitted", "limit": 5, "before": first["next_cursor"]}, headers=headers,
    ).get_json()
    assert [item["id"] for item in last["items"]] == [2, 1]
    assert last["next_cursor"] is None


@pytest.mark.parametrize("decider,action", [(3, "approve"), (2, "reject"), (1, "approve")])
def test_any_assigned_manager_can_finalize_wfh(app, monkeypatch, decider, action):
    monkeypatch.setattr("website.manager.send_wfh_decision_email", lambda *args: None)
    managers = {1: _mgr(app, 1)}
    contact = db.session.get(ManagerContact, 1)
    for level in (2, 3):
        email = f"manager{level}@x.com"
        db.session.add(Admin(id=level + 3, tenant_id=1, email=email, emp_id=f"M{level}",
                             first_name=f"Manager {level}", emp_type="Manager", circle="NHQ", is_active=True))
        db.session.flush()
        setattr(contact, f"l{level}_admin_id", level + 3)
        managers[level] = {"Authorization": "Bearer " + create_access_token(
            identity=str(level + 3), additional_claims={"tenant_id": 1, "email": email, "emp_type": "Manager"},
        )}
    for aid in (2, 2, 2, 4):
        db.session.add(WorkFromHomeApplication(
            admin_id=aid, status="Pending", reason="Test", start_date=TODAY, end_date=TODAY,
        ))
    db.session.commit()
    client = app.test_client()

    def counts(headers):
        return client.get("/api/manager/pending-counts", headers=headers).get_json()

    def requests(headers, status):
        return client.get("/api/manager/wfh-requests?status=" + status, headers=headers).get_json()["requests"]

    for headers in managers.values():
        data = counts(headers)
        assert data["counts"]["leave"] == 1
        assert data["counts"]["wfh"] == 3
        visible = requests(headers, "Pending")
        assert len(visible) == 3
        assert all(row["can_act"] and row["waiting_on"] == "manager" for row in visible)
    row_id = visible[0]["id"]
    url = f"/api/manager/wfh-requests/{row_id}/action"
    result = client.post(url, headers=managers[decider], json={"action": action})
    expected = "Approved" if action == "approve" else "Rejected"
    assert result.get_json()["status"] == expected
    other = managers[decider % 3 + 1]
    assert client.post(url, headers=other, json={"action": "reject"}).status_code == 409
    assert db.session.get(WorkFromHomeApplication, row_id).decision_history[-1]["step"] == f"L{decider}"
    for headers in managers.values():
        assert counts(headers)["counts"]["wfh"] == len(requests(headers, "Pending")) == 2
        assert requests(headers, expected)[0]["can_act"] is False


def test_manager_cannot_act_on_other_tenant_leave(app):
    c = app.test_client()
    resp = c.post("/api/manager/leave-requests/40/action", json={"action": "approve"}, headers=_mgr(app, 1))
    assert resp.status_code == 404
    with app.app_context():
        assert db.session.get(LeaveApplication, 40).status == "Pending"


def test_manager_setup_picker_and_contact_are_tenant_scoped(app):
    c = app.test_client()
    picked = c.get("/api/query/api/managers/employees?q=dup", headers=_mgr(app, 1)).get_json()["employees"]
    assert [e["id"] for e in picked] == [2]
    found = c.get("/api/query/api/managers/search?identifier=E1", headers=_mgr(app, 2)).get_json()["employees"]
    assert [e["id"] for e in found] == [4]
    data = c.get(
        "/api/query/api/managers/contact?circle=NHQ&emp_type=Engineering", headers=_mgr(app, 2)
    ).get_json()["data"]
    assert data["l1_admin_id"] == 3


def test_manager_setup_upsert_stays_in_tenant(app):
    c = app.test_client()
    base = {"circle_name": "NHQ", "user_type": "Engineering"}
    resp = c.post("/api/query/api/managers/contact", json={**base, "l1_admin_id": 3}, headers=_mgr(app, 1))
    assert resp.status_code == 404

    resp = c.post("/api/query/api/managers/contact", json={**base, "l1_admin_id": 2}, headers=_mgr(app, 1))
    assert resp.status_code == 200
    resp = c.post(
        "/api/query/api/managers/contact",
        json={"circle_name": "South", "user_type": "Sales", "l1_admin_id": 4},
        headers=_mgr(app, 2),
    )
    assert resp.status_code == 200
    with app.app_context():
        assert db.session.get(ManagerContact, 1).l1_admin_id == 2
        assert db.session.get(ManagerContact, 2).l1_admin_id == 3
        assert ManagerContact.query.filter_by(circle_name="South").one().tenant_id == 2


def test_manager_contact_tenant_migration_backfills_from_managers():
    from website.tenant_migrations import ensure_manager_contact_tenant_id

    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE admins (id INTEGER PRIMARY KEY, tenant_id INTEGER)"))
        conn.execute(text(
            "CREATE TABLE manager_contacts (id INTEGER PRIMARY KEY, circle_name TEXT, user_type TEXT, "
            "user_email TEXT, l1_admin_id INTEGER, l2_admin_id INTEGER, l3_admin_id INTEGER)"
        ))
        conn.execute(text("INSERT INTO admins (id, tenant_id) VALUES (1, 1), (3, 2)"))
        conn.execute(text(
            "INSERT INTO manager_contacts (id, circle_name, user_type, l1_admin_id, l2_admin_id) VALUES "
            "(1, 'NHQ', 'Eng', 1, NULL), (2, 'NHQ', 'Eng', NULL, 3), (3, 'NHQ', 'Eng', NULL, NULL)"
        ))

    log = logging.getLogger("test")
    assert ensure_manager_contact_tenant_id(engine, log) == {"added": True, "backfilled": 3}
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, tenant_id FROM manager_contacts ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [(1, 1), (2, 2), (3, 1)]
    assert ensure_manager_contact_tenant_id(engine, log) == {"added": False, "backfilled": 0}


def test_employee_cannot_open_manager_setup(app):
    with app.app_context():
        token = create_access_token(
            identity="2",
            additional_claims={"email": "alpha@x.com", "emp_type": "Engineering", "tenant_id": 1},
        )
    headers = {"Authorization": f"Bearer {token}"}
    client = app.test_client()
    assert client.get("/api/query/api/managers/employees?q=dup", headers=headers).status_code == 403
    assert client.post(
        "/api/query/api/managers/contact",
        json={"circle_name": "NHQ", "user_type": "Engineering", "l1_admin_id": 2},
        headers=headers,
    ).status_code == 403
