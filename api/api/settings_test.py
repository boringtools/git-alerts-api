"""Settings for the test suite.

Fills in every variable that `settings.py` requires so the tests run without a
`.env` file, and skips the `trufflehog` binary check (tests never run the real
binary). A local `.env` still wins, so you can point the tests at your own
Postgres.
"""
import os
from unittest import mock

from dotenv import load_dotenv

load_dotenv()

_TEST_ENV_DEFAULTS = {
    "SECRET_KEY": "test-only-secret-key-not-for-production",
    # Throwaway Fernet key, used only to encrypt fixtures in the test database.
    "ENCRYPTION_KEY": "CqjV_Vna_IjUSn_GAWw-WtFDmF0aPNl0t9r4ErsGAuQ=",
    "DEBUG": "False",
    "ALLOWED_HOSTS": "localhost,127.0.0.1,testserver",
    "CORS_ALLOWED_ORIGINS": "http://localhost:5173",
    "TIME_ZONE": "UTC",
    "DB_NAME": "git_alerts_db",
    "DB_USER": "postgres",
    "DB_PASSWORD": "postgres",
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "CELERY_BROKER_URL": "memory://",
    "CELERY_RESULT_BACKEND": "cache+memory://",
    "CELERY_TIMEZONE": "UTC",
}

for _key, _value in _TEST_ENV_DEFAULTS.items():
    os.environ.setdefault(_key, _value)

with mock.patch("shutil.which", return_value="/usr/local/bin/trufflehog"):
    from .settings import *  # noqa: F401,F403
    from .settings import REST_FRAMEWORK as _BASE_REST_FRAMEWORK

# Anonymous throttling (10/min) would make the suite flaky. The production value
# is asserted separately against `api.settings`.
REST_FRAMEWORK = {
    **_BASE_REST_FRAMEWORK,
    "DEFAULT_THROTTLE_CLASSES": [],
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
