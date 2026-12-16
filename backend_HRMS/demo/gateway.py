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
        login = req.method == "POST" and req.path in LOGIN and self.email and req.is_json
        if not marked and not login:
            return self.production(environ, start_response)
        demo_login = False
        req.max_content_length = LIMIT
        try:
            body = req.get_data()
            if login:
                data = json.loads(body, object_pairs_hook=unique)
                if not isinstance(data, dict):
                    raise ValueError()
                values = {normalize(data[k]) for k in ("email", "identifier") if data.get(k)}
                if self.email in values:
                    if len(values) != 1:
                        raise ValueError()
                    demo_login = True
        except (RequestError, ValueError, RecursionError):
            return error(400)(environ, start_response)
        environ["wsgi.input"] = BytesIO(body)
        if not marked and not demo_login:
            return self.production(environ, start_response)
        if not self.enabled:
            return error(403)(environ, start_response)
        if demo_login:
            # Start a fresh challenge/session only for the unambiguous reserved
            # address. Keep the original WSGI headers intact for outer middleware.
            environ = environ.copy()
            for header in ("HTTP_AUTHORIZATION", "HTTP_COOKIE", "HTTP_X_SENSITIVE_TOKEN"):
                environ.pop(header, None)
        elif (len(cookies) > 1 or any(not value.startswith(PREFIX) for value in cookies)
                or (auth and not (auth.lower().startswith("bearer ") and auth[7:].startswith(PREFIX)))
                or (sensitive and not sensitive.startswith(PREFIX))):
            return error(401)(environ, start_response)
        if self.demo is None:
            return error(503)(environ, start_response)
        return self.demo(environ, start_response)
