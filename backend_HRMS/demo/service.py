"""In-process Flask handler isolated from production routes and hooks."""
import json
import os
import secrets
import time

from flask import Flask, jsonify, request
from werkzeug.security import check_password_hash

from .employee import Employee
from .state import digest, private_directory, transaction
from .gateway import COOKIE, LOGIN, PREFIX, normalize


def failure(message, status=403):
    return jsonify(success=False, message=message), status


def create_service(env=os.environ, clock=time.time, folder=None):
    email = normalize(env["DEMO_EMAIL"])
    code_hash = env["DEMO_CODE_HASH"]
    minutes = int(env["DEMO_SESSION_MINUTES"])
    capacity = int(env["DEMO_MAX_SESSIONS"])
    if (env["DEMO_ENABLED"] != "true" or not email or not code_hash.startswith("scrypt:")
            or code_hash.count("$") != 2 or not 1 <= minutes <= 120 or not 1 <= capacity <= 100):
        raise ValueError("Invalid or disabled review configuration")
    names = ("company employee schedule attendance leave_balances leave_requests "
             "wfh_requests holidays payslips notifications news").split()
    seed = {name: json.loads(env["DEMO_" + name.upper()]) for name in names}
    Employee(seed, email)  # reject missing seed fields before serving
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 65536
    if folder is None:
        namespace = json.dumps([os.path.abspath(__file__), email, code_hash, seed], sort_keys=True)
        folder = private_directory(namespace)

    @app.errorhandler(OSError)
    @app.errorhandler(json.JSONDecodeError)
    def storage_unavailable(exc):
        return failure("Review temporarily unavailable", 503)

    @app.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    def login_response(token, employee):
        response = jsonify(success=True, token=token, session_timeout_minutes=minutes,
                           tenant_id=employee.user["tenant_id"], emp_type="Employee",
                           email=email, user=employee.user, **employee.plan)
        response.set_cookie(COOKIE, token, max_age=minutes * 60, secure=True,
                            httponly=True, samesite="Lax")
        return response

    def challenge(key, send, data, now, challenges, attempts):
        # Global limits protect the single shared review identity across IPs.
        while attempts and now - attempts[0][0] >= 300:
            attempts.popleft()
        if len(attempts) >= 40 or sum(source == key for _, source in attempts) >= 12:
            return failure("Try again later", 429)
        attempts.append((now, key))
        if send:
            challenges[key] = now + 300
            return jsonify(success=True, expires_in=300, message="Enter the review code")
        code = str(data.get("otp") or data.get("otp_code") or "").strip()
        if (key not in challenges or not 4 <= len(code) <= 8 or not code.isdigit()
                or not check_password_hash(code_hash, code)):
            return failure("Request a code and enter the correct OTP", 400)
        del challenges[key]
        return None

    @app.route("/<path:path>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def route(path):
        auth = request.headers.get("Authorization", "")
        cookies = request.cookies.getlist(COOKIE)
        token = auth[7:] if auth.lower().startswith("bearer ") else ""
        if (len(cookies) > 1 or (auth and not token) or
                (cookies and auth and cookies[0] != token)):
            return failure("Conflicting credentials", 401)
        token = token or (cookies[0] if cookies else "")
        grant = request.headers.get("X-Sensitive-Token", "")
        if any(value and not value.startswith(PREFIX) for value in (token, grant)):
            return failure("Invalid credentials", 401)
        # Mobile clients can set JSON headers on every request, even without a body.
        data = {}
        if request.method == "POST" and request.is_json and request.get_data():
            data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return failure("Invalid JSON", 400)
        session_id = digest(token)
        with transaction(folder, seed, email) as (sessions, challenges, attempts):
            now = clock()
            for key in list(sessions):
                if sessions[key].expires <= now:
                    del sessions[key]
            for key in list(challenges):
                if challenges[key] <= now:
                    del challenges[key]
            if request.method == "POST" and request.path in LOGIN:
                if {normalize(data[k]) for k in ("identifier", "email") if data.get(k)} != {email}:
                    return failure("Invalid review account")
                source = digest(request.remote_addr or "unknown")
                result = challenge("login:" + source, path.endswith("request-otp"), data, now, challenges, attempts)
                if result is not None:
                    return result
                if len(sessions) >= capacity:
                    return failure("Review sessions busy", 429)
                token = PREFIX + secrets.token_urlsafe(32)
                employee = sessions[digest(token)] = Employee(seed, email)
                employee.expires = now + minutes * 60
                return login_response(token, employee)

            employee = sessions.get(session_id)
            if not employee:
                return failure("Session expired", 401)
            if request.method == "POST":
                if path == "api/auth/logout":
                    del sessions[session_id]
                    response = jsonify(success=True, message="Logged out")
                    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="Lax")
                    return response
                if path == "api/auth/session/refresh":
                    employee.expires = now + minutes * 60
                    return login_response(token, employee)
                if path == "api/auth/sensitive/revoke":
                    employee.grant = None
                    challenges.pop("sensitive:" + session_id, None)
                    return jsonify(success=True)
                if path in {"api/auth/sensitive/" + suffix for suffix in
                            ("request-otp", "verify", "verify-otp")}:
                    result = challenge("sensitive:" + session_id, path.endswith("request-otp"), data, now, challenges, attempts)
                    if result is not None:
                        return result
                    grant = PREFIX + secrets.token_urlsafe(32)
                    employee.grant = digest(grant)
                    employee.grant_until = now + 300
                    return jsonify(success=True, sensitive_token=grant,
                                   expires_in=300, expires_minutes=5)
            unlocked = bool(employee.grant and employee.grant == digest(grant) and now < employee.grant_until)
            return employee.handle(request.method, path, data, unlocked)

    return app
