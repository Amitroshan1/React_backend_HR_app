"""Route marked requests before production Flask hooks or JWT processing."""
import json
import logging
import os
from io import BytesIO

from werkzeug.wrappers import Request, Response
from werkzeug.exceptions import HTTPException as RequestError

PREFIX = "review~"
COOKIE = "hrms_access"
LOGIN = {"/api/auth/request-otp", "/api/auth/verify-otp"}
LIMIT = 65536


def normalize(value):
    return "".join(value.lower().split()) if isinstance(value, str) else ""


def error(status):
    return Response('{"success":false,"message":"Review request unavailable"}',
                    status, content_type="application/json", headers={"Cache-Control": "no-store"})


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return dict(pairs)


class Gateway:
    def __init__(self, production, env=os.environ, **options):
        self.production = production
        self.email = normalize(env.get("DEMO_EMAIL"))
        self.enabled = env.get("DEMO_ENABLED") == "true"
        self.demo = None
        if self.enabled and self.email:
            try:
                from .service import create_service
                self.demo = create_service(env, **options)
            except Exception:
                # A broken demo must never prevent real employees signing in.
                logging.getLogger(__name__).error("Review disabled: check DEMO_* settings and temp storage")
        elif self.enabled:
            logging.getLogger(__name__).error("Review disabled: missing DEMO_EMAIL")

    def __call__(self, environ, start_response):
        req = Request(environ)
        auth = req.headers.get("Authorization", "")
        sensitive = req.headers.get("X-Sensitive-Token", "")
        cookies = req.cookies.getlist(COOKIE)
        marked = any(PREFIX in t for t in [auth, sensitive, *cookies])
        json_post = req.method == "POST" and req.is_json
        login = json_post and req.path in LOGIN and (bool(self.email) or marked)
        selection = marked and json_post and req.path == "/api/auth/select-tenant"
        if not marked and not login:
            return self.production(environ, start_response)
        demo_login = regular_login = False
        req.max_content_length = LIMIT
        try:
            body = req.get_data()
            if login or selection:
                data = json.loads(body, object_pairs_hook=unique)
                if not isinstance(data, dict):
                    raise ValueError()
            if login:
                values = {normalize(data[k]) for k in ("email", "identifier") if data.get(k)}
                demo_login = self.email in values and bool(self.email)
                if (marked or demo_login) and (len(values) != 1 or "" in values):
                    raise ValueError()
                regular_login = not demo_login
            if selection:
                # A multi-company login has no new cookie until the final exchange.
                # Production verifies the signed selection token and tenant membership.
                token = data.get("selection_token")
                regular_login = isinstance(token, str) and token.count(".") == 2 and PREFIX not in token
        except (RequestError, ValueError, RecursionError):
            return error(400)(environ, start_response)
        environ["wsgi.input"] = BytesIO(body)
        if demo_login or (marked and regular_login):
            # A fresh login is identified by the submitted account, never by
            # the previous session. Do not pass old credentials across handlers.
            environ = environ.copy()
            for header in ("HTTP_AUTHORIZATION", "HTTP_COOKIE", "HTTP_X_SENSITIVE_TOKEN"):
                environ.pop(header, None)
        if regular_login:
            return self.production(environ, start_response)
        if not self.enabled:
            return error(403)(environ, start_response)
        if not demo_login and (
            len(cookies) > 1 or any(not value.startswith(PREFIX) for value in cookies)
            or (auth and not (auth.lower().startswith("bearer ") and auth[7:].startswith(PREFIX)))
            or (sensitive and not sensitive.startswith(PREFIX))
        ):
            return error(401)(environ, start_response)
        if self.demo is None:
            return error(503)(environ, start_response)
        return self.demo(environ, start_response)
