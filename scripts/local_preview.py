"""Loopback-only, disposable development preview with synthetic records."""
import argparse
import os
import secrets
import tempfile
from pathlib import Path

import django
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management import call_command
from django.db import connections
from django.test import Client


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Check the fixture and exit")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nasil-preview-") as temp:
        root = Path(temp)
        os.environ.update(
            PYTHON_DOTENV_DISABLED="1", DJANGO_SETTINGS_MODULE="backend.settings",
            DJANGO_DEBUG="true", DJANGO_ALLOWED_HOSTS="127.0.0.1",
            DJANGO_DB_ENGINE="sqlite", DJANGO_SQLITE_PATH=str(root / "preview.sqlite3"),
            DJANGO_SECRET_KEY=secrets.token_urlsafe(60),
            SECURITY_ENCRYPTION_KEYS=Fernet.generate_key().decode(),
            SECURITY_REQUIRE_STAFF_MFA="true", DJANGO_TRUST_PROXY="false", VERCEL="0",
            MEDIA_STORAGE_BACKEND="filesystem", HEALTHCHECK_BROKER="false",
            CELERY_BROKER_URL="memory://", PUBLIC_SITE_URL="http://127.0.0.1:8010",
            NOTIFICATIONS_DELIVERY_ENABLED="false", INTEGRATIONS_DELIVERY_ENABLED="false",
        )
        settings.MEDIA_ROOT = root / "media"
        django.setup()
        if settings.DATABASES["default"]["NAME"] != str(root / "preview.sqlite3"):
            raise RuntimeError("Unexpected preview database")
        from core.test_commercial_fixtures import CommercialFixtureMixin

        try:
            call_command("migrate", interactive=False, verbosity=0)
            call_command("seed_roles", verbosity=0)
            sample = CommercialFixtureMixin()
            sample.setUp()
            if args.verify:
                client = Client(HTTP_HOST="127.0.0.1")
                for route in ("/", "/healthz", "/readyz", "/accounts/login/", "/portal/login/"):
                    if client.get(route).status_code != 200:
                        raise RuntimeError(f"Preview check failed for {route}")
                print("Synthetic preview verified")
                return
            call_command("changepassword", sample.approver.username)
            print("Sign in as commercial-approver at http://127.0.0.1:8010/accounts/login/")
            print("Use synthetic records only. All preview changes expire on shutdown.")
            call_command("runserver", "127.0.0.1:8010", use_reloader=False, use_threading=False)
        finally:
            connections.close_all()


if __name__ == "__main__":
    main()
