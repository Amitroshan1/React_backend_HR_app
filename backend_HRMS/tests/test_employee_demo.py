"""Exercise the WSGI boundary across backend workers without starting HRMS."""
import json
import multiprocessing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from dotenv import dotenv_values
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.security import generate_password_hash
from werkzeug.test import Client
from werkzeug.wrappers import Request, Response

from demo.gateway import Gateway
from demo.configure import configure

AUTH = "/api/auth/"
HOME = AUTH + "employee/homepage"
ADDRESS = "review@employee.example.invalid"
CODE = "697148"


@pytest.fixture(scope="module")
def config():
    env = dotenv_values(Path(__file__).parents[1] / "demo/.env.example")
    return dict(env, DEMO_ENABLED="true", DEMO_CODE_HASH=generate_password_hash(CODE))


@pytest.fixture
def api(config, tmp_path):
    now = [0]
    production = Mock(side_effect=AssertionError("Production dispatch"))
    queries = Mock(side_effect=AssertionError("SQL in demo"))
    event.listen(Engine, "before_cursor_execute", queries)
    try:
        yield Client(Gateway(production, config, clock=lambda: now[0], folder=tmp_path),
                     use_cookies=False), now
    finally:
        event.remove(Engine, "before_cursor_execute", queries)
        queries.assert_not_called()
        production.assert_not_called()


def login(client):
    assert client.post(AUTH+"request-otp", json={"identifier": " "+ADDRESS.upper()}).status_code == 200
    response = client.post(AUTH+"verify-otp", json={"email": ADDRESS, "otp": CODE})
    assert response.status_code == 200
    assert response.json["emp_type"] == "Employee"
    assert not any(response.json["user"]["module_access"].values())
    assert "HttpOnly" in response.headers["Set-Cookie"]
    return {"Authorization": "Bearer " + response.json["token"]}


@pytest.mark.parametrize("mime", ["application/json", "application/json; charset=utf-8"])
def test_android_demo_routes(api, mime):
    client, _ = api
    headers = {"Content-Type": mime, "Accept": "application/json", "User-Agent": "Dalvik/2.1.0"}

    def post(path, body=None):
        options = {} if body is None else {"json": body}
        response = client.post("/api/"+path, headers=headers, **options)
        assert response.status_code == 200, (path, response.data)
        assert response.json["success"]
        return response.json

    def get(path):
        response = client.get("/api/"+path, headers=headers)
        assert response.status_code == 200, (path, response.data)
        assert response.json["success"]
        return response.json

    post("auth/request-otp", {"identifier": ADDRESS})
    result = post("auth/verify-otp", {"identifier": ADDRESS, "otp": CODE})
    headers["Authorization"] = "Bearer "+result["token"]
    profile = get("auth/employee/profile")["profile"]
    assert set(profile) == {"admin", "employee", "education", "previous_employment",
                            "documents", "probation"}
    admin, emp = profile["admin"], profile["employee"]
    assert set(admin) == set("id first_name user_name email mobile emp_id doj emp_type circle reporting_manager".split())
    assert admin["id"] == result["user"]["id"]
    assert admin["email"] == emp["email"] == ADDRESS
    assert admin["mobile"] == emp["mobile"] and emp["mobile"]
    assert emp["emp_id"] == admin["emp_id"]
    assert date.fromisoformat(emp["dob"]) < date.fromisoformat(admin["doj"])
    assert emp["photo_url"] is None and profile["documents"] is None
    for field in "name father_name mother_name marital_status gender emergency_mobile nationality blood_group designation".split():
        assert emp[field]
    for prefix in ("present", "permanent"):
        for field in ("address_line1", "pincode", "city", "district", "state"):
            assert emp[prefix+"_"+field]
    assert profile["education"][0]["institution"]
    assert profile["previous_employment"][0]["companyName"]
    home = get("auth/employee/homepage")
    assert home["probation"] == profile["probation"] == {"applicable": False, "show_on_dashboard": False}
    for path in ("auth/employee/module-access", "auth/workspace-subscription", "auth/news-feed",
                 "auth/employee/geo/client-config", "auth/employee/location-check",
                 "leave/attendance/summary", "HumanResource/holidays/user", "leave/LeaveDetails",
                 "leave/wfh", "notifications", "notifications/", "notifications/unread-count"):
        get(path)
    post("notifications/mark-read", {"all": True})
    post("auth/employee/punch-in")
    assert get("auth/employee/homepage")["punch"]["has_open_session"]
    post("auth/employee/punch-out")
    for kind, action, cancel in (("leave", "apply", "requests"), ("wfh", "wfh", "wfh")):
        day = (date.today()+timedelta(days=5)).isoformat()
        item = post("leave/"+action, dict(start_date=day, end_date=day, reason="Test", leave_type="Casual Leave"))
        assert get(f"leave/request-details/{kind}/{item['id']}")["request"]["status"] == "Pending"
        post(f"leave/{cancel}/{item['id']}/cancel")
    history = f"accounts/payslip/history/{admin['id']}"
    for endpoint in ("verify", "verify-otp"):
        assert client.get("/api/"+history, headers=headers).status_code == 403
        post("auth/sensitive/request-otp")
        grant = post("auth/sensitive/"+endpoint, {"otp": CODE})
        headers["X-Sensitive-Token"] = grant["sensitive_token"]
        slip = get(history)["history"][0]["file_path"]
        for base in ("/api/accounts/file/", "/api/files/content/"):
            assert client.get(base+slip, headers=headers).data.startswith(b"%PDF")
        post("auth/sensitive/revoke")
        assert client.get("/api/"+history, headers=headers).status_code == 403
        del headers["X-Sensitive-Token"]
    for path in ("admin", "manager", "HumanResource", "it", "finance", "accounts/payslip/history/1"):
        assert client.get("/api/"+path, headers=headers).status_code == 403
    assert client.post(AUTH+"employee", headers=headers, json={"name": "Changed"}).status_code == 403
    post("auth/session/refresh")
    assert get("auth/employee/profile")["profile"] == profile
    post("auth/logout")
    assert client.get(AUTH+"employee/profile", headers=headers).status_code == 401


def test_original_employee_config_with_cookie_only(config, tmp_path):
    fields = "id employee_id name department designation manager joined_days_ago location".split()
    employee = json.loads(config["DEMO_EMPLOYEE"])
    original = dict(config, DEMO_EMPLOYEE=json.dumps({k: employee[k] for k in fields}))
    live = Mock(side_effect=AssertionError("Production dispatch"))
    client = Client(Gateway(live, original, folder=tmp_path), use_cookies=False)
    token = login(client)["Authorization"].split()[1]
    response = client.get(AUTH+"employee/profile", content_type="application/json",
                          headers={"Cookie": "hrms_access="+token})
    assert response.status_code == 200
    profile = response.json["profile"]
    assert profile["employee"]["name"] == employee["name"]
    assert profile["employee"]["present_city"] == employee["location"]
    assert profile["employee"]["dob"] and profile["education"][0]["qualification"]
    assert profile["previous_employment"][0]["dateOfLeaving"] < profile["admin"]["doj"]
    live.assert_not_called()


def test_invalid_json_cannot_trigger_punch(api):
    client, _ = api
    headers = login(client)
    for body in (b"{", b"null", b"[]", b"  "):
        response = client.post(AUTH+"employee/punch-in", data=body, headers=headers,
                               content_type="application/json")
        assert response.status_code == 400
    assert not client.get(HOME, headers=headers).json["punch"]["has_open_session"]


@pytest.mark.parametrize("headers", [
    {"Authorization": "Bearer null"},
    {"Authorization": "Bearer expired-token"},
    {"Cookie": "hrms_access=old; hrms_access=review~stale"},
    {"X-Sensitive-Token": "old-grant"},
    {"Authorization": "Bearer review~old", "Cookie": "hrms_access=review~different"},
    {"Authorization": "Bearer expired", "Cookie": "hrms_access=old", "X-Sensitive-Token": "old"},
])
def test_reserved_login_ignores_previous_credentials_only_during_sign_in(api, headers):
    client, _ = api
    result = client.post(AUTH+"request-otp", headers=headers, json={"identifier": " "+ADDRESS.upper()})
    assert result.status_code == 200
    assert "Set-Cookie" not in result.headers
    body = {"email": ADDRESS, "otp": CODE}
    result = client.post(AUTH+"verify-otp", headers=headers, json=body)
    assert result.status_code == 200
    token = result.json["token"]
    assert token.startswith("review~") and token not in str(headers)
    fresh = {"Authorization": "Bearer "+token}
    assert client.get(HOME, headers=fresh).json["user"]["email"] == ADDRESS
    mixed = dict(fresh, Cookie="hrms_access=old")
    assert client.post(AUTH+"session/refresh", headers=mixed).status_code == 401
    assert client.post(AUTH+"sensitive/request-otp", headers=mixed).status_code == 401
    assert client.get(HOME, headers=dict(fresh, **{"X-Sensitive-Token": "old"})).status_code == 401


def test_stale_credentials_do_not_replace_challenge_or_code(api):
    client, _ = api
    headers = {"Authorization": "Bearer null", "Cookie": "hrms_access=old"}
    body = dict(email=ADDRESS, otp=CODE)
    assert client.post(AUTH+"verify-otp", headers=headers, json=body).status_code == 400
    conflict = dict(body, identifier="other@example.invalid")
    assert client.post(AUTH+"request-otp", headers=headers, json=conflict).status_code == 400
    assert client.post(AUTH+"request-otp", headers=headers, json=body).status_code == 200
    bad = client.post(AUTH+"verify-otp", headers=headers, json=dict(body, otp="000000"))
    assert bad.status_code == 400 and "token" not in bad.json


def test_switch_accounts_with_persistent_cookie_and_headers(config, tmp_path):
    regular = "real@example.invalid"
    calls = []

    @Request.application
    def production(req):
        calls.append(req.path)
        if req.path == HOME:
            assert req.cookies["hrms_access"] == "real-session"
            return Response("real dashboard")
        assert req.path in (AUTH+"request-otp", AUTH+"verify-otp")
        assert req.json["identifier"] == regular
        assert not req.cookies.get("hrms_access")
        assert not req.headers.get("Authorization")
        assert not req.headers.get("X-Sensitive-Token")
        if req.path.endswith("request-otp"):
            return Response("regular challenge")
        if req.json["otp"] != "regular-code":
            return Response("wrong regular code", status=400)
        response = Response("regular login")
        response.set_cookie("hrms_access", "real-session")
        return response

    client = Client(Gateway(production, config, folder=tmp_path))
    for _ in range(2):
        previous = {"Authorization": "Bearer real-session", "X-Sensitive-Token": "old-grant"}
        assert client.post(AUTH+"request-otp", json={"email": ADDRESS}, headers=previous).status_code == 200
        demo = client.post(AUTH+"verify-otp", json={"email": ADDRESS, "otp": CODE}, headers=previous)
        assert demo.status_code == 200
        assert client.get(HOME).json["user"]["email"] == ADDRESS
        # A cookie-only login and a client that also retains its old headers.
        assert client.post(AUTH+"request-otp", json={"identifier": regular}).data == b"regular challenge"
        stale = {"Authorization": "Bearer "+demo.json["token"], "X-Sensitive-Token": "review~grant"}
        body = dict(identifier=regular, otp=CODE)
        assert client.post(AUTH+"verify-otp", json=body, headers=stale).data == b"wrong regular code"
        body["otp"] = "regular-code"
        assert client.post(AUTH+"verify-otp", json=body, headers=stale).data == b"regular login"
        assert client.get(HOME).data == b"real dashboard"
    assert calls == [AUTH+"request-otp", AUTH+"verify-otp", AUTH+"verify-otp", HOME] * 2


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_switch_to_regular_multi_company_account(config, tmp_path, enabled):
    @Request.application
    def production(req):
        assert not req.cookies.get("hrms_access")
        assert not req.headers.get("Authorization")
        if req.path == AUTH+"select-tenant":
            assert req.json == {"selection_token": "header.payload.signature", "tenant_id": 42}
            return Response("selection forwarded")
        assert req.json["email"] == "regular@example.invalid"
        return Response("regular login forwarded")

    client = Client(Gateway(production, dict(config, DEMO_ENABLED=enabled), folder=tmp_path),
                    use_cookies=False)
    old = {"Cookie": "hrms_access=review~expired", "Authorization": "Bearer null"}
    for endpoint in ("request-otp", "verify-otp"):
        response = client.post(AUTH+endpoint, headers=old, json={"email": "regular@example.invalid"})
        assert response.data == b"regular login forwarded"
    selected = client.post(AUTH+"select-tenant", headers=old,
                           json={"selection_token": "header.payload.signature", "tenant_id": 42})
    assert selected.data == b"selection forwarded"
    for data in ({}, {"selection_token": "review~demo"}, {"tenant_id": 42}):
        assert client.post(AUTH+"select-tenant", headers=old, json=data).status_code in (401, 403)
    assert client.get(HOME, headers=old).status_code in (401, 403)


def test_regular_login_keeps_credentials_and_body(config, tmp_path):
    @Request.application
    def production(req):
        assert req.headers["Authorization"] == "Bearer regular"
        assert req.headers["X-Sensitive-Token"] == "grant"
        assert req.cookies["hrms_access"] == "ordinary"
        return Response(req.get_data())

    client = Client(Gateway(production, config, folder=tmp_path), use_cookies=False)
    headers = {"Authorization": "Bearer regular", "Cookie": "hrms_access=ordinary",
               "X-Sensitive-Token": "grant"}
    body = b'{"email":"ordinary@example.invalid","otp":"000000"}'
    for endpoint in ("request-otp", "verify-otp"):
        result = client.post(AUTH+endpoint, data=body, content_type="application/json", headers=headers)
        assert result.data == body


def test_login_and_boundaries(api):
    c, now = api
    body = dict(email=ADDRESS, otp=CODE)
    assert c.post(AUTH+"verify-otp", json=body).status_code == 400
    c.post(AUTH+"request-otp", json=body)
    assert c.post(AUTH+"verify-otp", json=dict(body, otp="111111")).status_code == 400
    now[0] += 301
    assert c.post(AUTH+"verify-otp", json=body).status_code == 400
    h = login(c)
    assert c.post(AUTH+"verify-otp", json=body).status_code == 400
    assert c.post(AUTH+"request-otp", json=dict(body, identifier="someone@other.test")).status_code == 400
    for path in ("admin", "manager", "HumanResource", "finance", "it", "accounts/payslip/history/1"):
        assert c.get("/api/"+path, headers=h).status_code == 403
    assert c.post(AUTH+"select-tenant", headers=h).status_code == 403
    assert c.get(HOME, headers=dict(h, Cookie="hrms_access=real")).status_code == 401
    cookie = {"Cookie": "hrms_access="+h["Authorization"].split()[1]}
    assert c.get(HOME, headers=cookie).status_code == 200
    now[0] += 1801
    assert c.get(HOME, headers=cookie).status_code == 401


def test_actions_reload_logout(api):
    c, _ = api
    h = login(c)
    other = login(c)
    punch = AUTH+"employee/punch-"
    assert c.post(punch+"in", headers=h).status_code == 200
    assert c.post(punch+"in", headers=h).status_code == 409
    assert c.post(AUTH+"session/refresh", headers=h).status_code == 200
    assert c.get(HOME, headers=h).json["punch"]["has_open_session"]
    assert not c.get(HOME, headers=other).json["punch"]["has_open_session"]
    assert c.post(punch+"out", headers=h).json["punch_out"]
    day = (date.today()+timedelta(days=3)).isoformat()
    data = dict(leave_type="Casual Leave", start_date=day, end_date=day, reason="Test")
    row = c.post("/api/leave/apply", headers=h, json=data).json["id"]
    assert c.get(HOME, headers=h).json["leave_balance"]["cl"] == 5
    assert c.post("/api/leave/wfh", headers=h, json=data).status_code == 409
    assert c.post(f"/api/leave/requests/{row}/cancel", headers=h).status_code == 200
    assert c.get(HOME, headers=h).json["leave_balance"]["cl"] == 6
    assert c.post("/api/leave/wfh", headers=h, json=data).status_code == 200
    assert c.get("/api/leave/wfh", headers=h).json["applications"][0]["status"] == "Pending"
    assert c.post(AUTH+"logout", headers=h).status_code == 200
    assert c.get(HOME, headers=h).status_code == 401
    assert not c.get(HOME, headers=login(c)).json["punch"]["punch_in"]


def test_sensitive_access(api):
    c, now = api
    h = login(c)
    path = "/api/files/content/"+c.get(HOME, headers=h).json["last_payslip"]["file_path"]
    assert c.get(path, headers=h).json["code"] == "SENSITIVE_AUTH_REQUIRED"
    c.post(AUTH+"sensitive/request-otp", headers=h)
    grant = c.post(AUTH+"sensitive/verify-otp", headers=h, json=dict(otp=CODE)).json["sensitive_token"]
    h["X-Sensitive-Token"] = grant
    assert c.get(path, headers=h).data.startswith(b"%PDF")
    assert c.get(path, headers={**login(c), "X-Sensitive-Token": grant}).status_code == 403
    now[0] += 301
    assert c.get(path, headers=h).status_code == 403


def test_unavailable_and_normal_traffic(config, tmp_path):
    @Request.application
    def echo(req):
        return Response(req.get_data())
    (tmp_path / "state.json").write_text("broken")
    for enabled, status in (("false", 403), ("true", 503)):
        c = Client(Gateway(echo, dict(config, DEMO_ENABLED=enabled), folder=tmp_path))
        assert c.post(AUTH+"request-otp", json=dict(email=ADDRESS)).status_code == status
        assert c.get(HOME, headers={"Authorization": "Bearer review~expired"}).status_code == status
        body = b'{"email":"real@example.invalid","otp":"000000"}'
        assert c.post(AUTH+"verify-otp", data=body, content_type="application/json").data == body
        assert c.post("/api/leave/apply", data=b"untouched").data == b"untouched"


def test_throttle_and_notifications(api):
    c, _ = api
    h = login(c)
    assert c.get("/api/leave/attendance/summary", headers=h).json["calendar"]
    assert c.get(AUTH+"employee/profile", headers=h).json["profile"]["admin"]["email"] == ADDRESS
    assert c.post("/api/notifications/mark-read", headers=h, json={"all": True}).status_code == 200
    assert c.get("/api/notifications/unread-count", headers=h).json["unread_count"] == 0
    for _ in range(12):
        result = c.post(AUTH+"request-otp", json=dict(email=ADDRESS))
    assert result.status_code == 429


def worker_punch(config, folder, headers, results):
    def forbid_live(*args):
        raise AssertionError("Production dispatch")
    worker = Client(Gateway(forbid_live, config, folder=folder), use_cookies=False)
    results.put(worker.post(AUTH+"employee/punch-in", headers=headers).status_code)


def test_shared_workers(config, tmp_path):
    live = Mock(side_effect=AssertionError("Production dispatch"))
    first = Client(Gateway(live, config, folder=tmp_path), use_cookies=False)
    second = Client(Gateway(live, config, folder=tmp_path), use_cookies=False)
    assert first.post(AUTH+"request-otp", json=dict(email=ADDRESS)).status_code == 200
    token = second.post(AUTH+"verify-otp", json=dict(email=ADDRESS, otp=CODE)).json["token"]
    headers = {"Authorization": "Bearer "+token}
    ctx = multiprocessing.get_context("spawn")
    results = ctx.Queue()
    workers = [ctx.Process(target=worker_punch, args=(config, tmp_path, headers, results))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(30)
        assert worker.exitcode == 0
    assert sorted(results.get(timeout=3) for _ in workers) == [200, 409]
    assert first.get(HOME, headers=headers).json["punch"]["has_open_session"]
    assert token not in (tmp_path / "state.json").read_text()
    assert second.post(AUTH+"logout", headers=headers).status_code == 200
    assert first.get(HOME, headers=headers).status_code == 401
    live.assert_not_called()


def test_invalid_configuration_isolated(config, tmp_path):
    live = Mock(side_effect=AssertionError("Production dispatch"))
    client = Client(Gateway(live, dict(config, DEMO_CODE_HASH=""), folder=tmp_path))
    assert client.post(AUTH+"request-otp", json=dict(email=ADDRESS)).status_code == 503
    live.assert_not_called()


def test_one_time_setup(tmp_path):
    path = tmp_path / ".env"
    path.write_text("EXISTING=keep")
    configure(path, ADDRESS, CODE)
    env = dotenv_values(path)
    assert env["EXISTING"] == "keep"
    assert env["DEMO_CODE_HASH"].startswith("scrypt:")
    assert CODE not in env.values()
    client = Client(Gateway(Mock(side_effect=AssertionError("Production dispatch")), env,
                            folder=tmp_path), use_cookies=False)
    login(client)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="already exist"):
        configure(path, ADDRESS, CODE)
    assert path.read_bytes() == original
