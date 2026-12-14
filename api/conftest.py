"""Shared fixtures for the API test suite."""
import pytest
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from findings.models import Finding
from integrations.models import UserIntegration
from scans.models import Scan


@pytest.fixture
def user(db):
    return User.objects.create_user(username="alice", password="alice-pass-123")


@pytest.fixture
def other_user(db):
    """A second tenant, used to prove one user cannot reach another's data."""
    return User.objects.create_user(username="mallory", password="mallory-pass-123")


@pytest.fixture
def anon_client():
    return APIClient()


@pytest.fixture
def auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def other_client(other_user):
    client = APIClient()
    client.force_authenticate(user=other_user)
    return client


@pytest.fixture
def make_integration(db):
    def _make(owner, provider=UserIntegration.Provider.GITHUB,
              status=UserIntegration.Status.CONNECTED, token="ghp_test_token_0123456789"):
        integration = UserIntegration(user=owner, provider=provider, status=status)
        integration.set_token(token)
        integration.save()
        return integration

    return _make


@pytest.fixture
def connected_github_integration(user, make_integration):
    return make_integration(user)


@pytest.fixture
def make_scan(db):
    def _make(owner, **kwargs):
        kwargs.setdefault("type", Scan.ScanTypes.ORG_REPOS)
        kwargs.setdefault("value", "acme")
        return Scan.objects.create(user=owner, **kwargs)

    return _make


@pytest.fixture
def scan(user, make_scan):
    return make_scan(user)


@pytest.fixture
def make_finding(db):
    def _make(for_scan, **kwargs):
        defaults = {
            "repository": "https://github.com/acme/app",
            "type": "AWS",
            "value": "AKIAEXAMPLEEXAMPLE00",
            "description": "AWS access key",
            "file": "config/settings.py",
            "line": 12,
            "email": "Dev One <dev@acme.test>",
            "commit_hash": "a" * 40,
            "commit_url": "https://github.com/acme/app/commit/" + "a" * 40,
        }
        defaults.update(kwargs)
        return Finding.objects.create(scan=for_scan, **defaults)

    return _make


@pytest.fixture
def finding(scan, make_finding):
    return make_finding(scan)


@pytest.fixture
def no_sleep(monkeypatch):
    """Record `time.sleep` calls instead of waiting."""
    calls = []
    monkeypatch.setattr("time.sleep", lambda seconds: calls.append(seconds))
    return calls
