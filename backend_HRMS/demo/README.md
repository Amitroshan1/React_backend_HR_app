# Employee review on a single VPS

The existing Flask factory wraps its WSGI application in demo.gateway.Gateway. Matching requests go straight to the in-process review handler before production Flask hooks. No additional service, port, package, proxy rule, database migration or worker-count change is needed.

## First deployment

1. Include the whole demo directory (including .env.example) and website/__init__.py in the release. Keep the private backend .env out of Git. Confirm the review address is dedicated and has no live account. Prefer a random six-digit code before external review.
2. Pull the release as usual. From backend_HRMS, run the following with the existing Python virtual environment.

   ```sh
   source .venv/bin/activate
   python -m demo.configure
   ```

   Enter the review email and code at the prompts. This appends enabled DEMO_* settings, synthetic records and a salted code hash to the existing .env. No application is started. If the settings already exist, the command leaves them alone. Check that block, set DEMO_ENABLED=true and restart. Process environment overrides take precedence over .env.
3. Restart all existing backend workers normally. Later deployments use the normal pull and restart. Sign in by requesting an OTP, then entering the configured review code. No email is sent. Test dashboard, punches, leave, WFH, sensitive verification and PDF download on the actual iPhone. Log out and verify normal employee sign-in separately.
4. To disable, retain DEMO_EMAIL, set DEMO_ENABLED=false and restart all workers. Disabled review requests are rejected. To permanently invalidate prior sessions before re-enabling, replace DEMO_CODE_HASH with a fresh Werkzeug scrypt hash. A change to the hash or seed data selects a fresh state directory.

## Boundaries and limitations

- JSON POSTs to /api/auth/request-otp and /api/auth/verify-otp use the submitted identifier to choose the demo or regular login handler. When switching accounts, the gateway strips the old credentials from the login request. Regular OTP verification and any signed company selection still run through production authentication. After verification the client must use the newly issued token or updated cookie and clear stale sensitive grants. Protected requests still reject mixed credentials. Check anonymous and background calls in the mobile build before release.
- service.py enforces challenges, throttling, session refresh and separate five-minute payslip grants. Login request and verification must have the same WSGI remote address. A reverse proxy can cause a shared rate limit. The demo application shares the main process and its permissions. Its handlers do not call production services, SQL or external messaging.
- state.py uses an exclusive lock and atomic JSON replacement in a private directory under /dev/shm when present, otherwise the OS temporary directory. The fallback may use disk. All workers must share the same user, code path, configuration and temporary storage. Session and grant identifiers are hashed. Simulated edits, including leave reasons, can remain until logout or cleanup on the next request after expiry. Use fictional data only. State can survive a worker restart. Storage errors never redirect to live handlers.
- employee.py supports a read-only profile, dashboard, notifications, news, one punch pair per session, simplified attendance, holidays, leave and WFH submission and cancellation, and sample PDF payslips. Leave reserves calendar days. No real approval, payroll, GPS enforcement or push delivery runs. Other modules and unsupported paths are denied. Confirm all submitted iOS features and disclose simulated data to App Review.

## Local verification

From backend_HRMS run the following with the project virtual environment.

```sh
python -m pytest -q tests/test_employee_demo.py tests/test_session_timeout.py tests/test_platform_super_admin_and_plan_gates.py
```

Tests cover setup, worker concurrency, isolation, expiry, negative cases, simulated actions and normal request passthrough. They do not start the production application or validate iOS decoding.
