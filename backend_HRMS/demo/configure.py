"""One-time setup from backend_HRMS with python -m demo.configure."""
import re
from getpass import getpass
from pathlib import Path

from dotenv import dotenv_values
from werkzeug.security import generate_password_hash

from .service import create_service


def configure(path, email, code):
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}", email):
        raise ValueError("Enter a valid dedicated email address")
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("Enter a six-digit code")
    if not path.is_file():
        raise ValueError("Existing backend .env required")
    if any(k.startswith("DEMO_") for k in dotenv_values(path, interpolate=False)):
        raise ValueError("DEMO_* settings already exist. Edit those entries instead.")
    template = Path(__file__).with_name(".env.example")
    settings = dict(dotenv_values(template, interpolate=False), DEMO_ENABLED="true",
                    DEMO_EMAIL=email, DEMO_CODE_HASH=generate_password_hash(code))
    # Validate only. The runtime worker must own its private state directory.
    create_service(settings, folder=path.parent)
    block = "".join(f"{key}='{value}'\n" for key, value in settings.items())
    with path.open("a", encoding="utf-8") as out:
        out.write("\n# Employee review demo\n" + block)


if __name__ == "__main__":
    address = input("Reserved review email: ").strip().lower()
    secret = getpass("Six-digit review code: ")
    if secret != getpass("Confirm code: "):
        raise SystemExit("Codes do not match")
    try:
        configure(Path(__file__).resolve().parents[1] / ".env", address, secret)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print("Review settings added. Restart the existing backend to enable.")
