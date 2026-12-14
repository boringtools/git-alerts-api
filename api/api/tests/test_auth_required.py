"""Every route must reject a request that carries no credentials.

DRF's default permission in this project is AllowAny, so a new view is public
unless its author sets `permission_classes`. This test walks the URL
configuration, so a route added later is checked without anyone editing this
file. If you really mean to add a public route, add its name to PUBLIC_ROUTES.
"""
import re

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

PUBLIC_ROUTES = {
    "home",  # health payload, no data
    "token_obtain_pair",  # login
    "token_refresh",
}

# Django admin has its own session login and is not a DRF view.
SKIPPED_PREFIXES = ("admin/",)

METHODS = ["get", "post", "put", "patch", "delete"]


def _routes(patterns=None, prefix=""):
    patterns = get_resolver().url_patterns if patterns is None else patterns
    for entry in patterns:
        route = prefix + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from _routes(entry.url_patterns, route)
        elif isinstance(entry, URLPattern):
            yield entry.name, route


def _protected_paths():
    for name, route in _routes():
        if route.startswith(SKIPPED_PREFIXES) or name in PUBLIC_ROUTES:
            continue
        path = "/" + re.sub(r"<[^>]+>", "1", route)
        yield pytest.param(path, id=name or route)


PROTECTED_PATHS = list(_protected_paths())


def test_route_discovery_finds_the_api():
    """Guards the guard: if discovery breaks, the checks below would pass on nothing."""
    paths = {param.values[0] for param in PROTECTED_PATHS}

    assert {
        "/scans/",
        "/scans/1/",
        "/scans/1/findings/",
        "/findings/",
        "/findings/1/",
        "/finding-ignores/types/",
        "/finding-ignores/types/1",
        "/finding-ignores/domains/",
        "/finding-ignores/domains/1",
        "/integrations/",
        "/integrations/1/validate/",
        "/settings/",
        "/api/schema/",
        "/api/docs/",
    } <= paths


@pytest.mark.django_db
@pytest.mark.parametrize("path", PROTECTED_PATHS)
@pytest.mark.parametrize("method", METHODS)
def test_route_rejects_requests_without_credentials(path, method):
    response = getattr(APIClient(), method)(path)

    assert response.status_code in (401, 403), (
        f"{method.upper()} {path} answered {response.status_code} without credentials. "
        "Add permission_classes = [IsAuthenticated] to the view, or list the route "
        "in PUBLIC_ROUTES if it is meant to be public."
    )


@pytest.mark.django_db
@pytest.mark.parametrize("path", PROTECTED_PATHS)
def test_route_rejects_an_invalid_bearer_token(path):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")

    assert client.get(path).status_code in (401, 403)
