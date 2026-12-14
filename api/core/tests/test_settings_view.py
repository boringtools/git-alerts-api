"""System settings endpoint. These values change how every scan behaves."""
import pytest

from core.models import SystemSettings

pytestmark = pytest.mark.django_db


def test_returns_the_defaults_before_anything_is_saved(auth_client):
    response = auth_client.get("/settings/")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"skip_recent_days", "verified_only", "org_repos_only", "updated_at"}
    assert body["skip_recent_days"] == 15
    assert body["verified_only"] is True
    assert body["org_repos_only"] is False


def test_patch_updates_only_the_given_fields(auth_client):
    response = auth_client.patch("/settings/", {"skip_recent_days": 30}, format="json")

    assert response.status_code == 200
    settings = SystemSettings.get_settings()
    assert settings.skip_recent_days == 30
    assert settings.verified_only is True
    assert settings.org_repos_only is False


def test_put_replaces_all_fields(auth_client):
    response = auth_client.put(
        "/settings/",
        {"skip_recent_days": 0, "verified_only": False, "org_repos_only": True},
        format="json",
    )

    assert response.status_code == 200
    settings = SystemSettings.get_settings()
    assert (settings.skip_recent_days, settings.verified_only, settings.org_repos_only) == (
        0,
        False,
        True,
    )


def test_updated_at_cannot_be_set_by_the_client(auth_client):
    response = auth_client.patch(
        "/settings/", {"updated_at": "2000-01-01T00:00:00Z"}, format="json"
    )

    assert response.status_code == 200
    assert SystemSettings.get_settings().updated_at.year != 2000


@pytest.mark.parametrize(
    "payload",
    [{"skip_recent_days": "soon"}, {"verified_only": "maybe"}, {"skip_recent_days": None}],
)
def test_invalid_values_are_rejected(auth_client, payload):
    assert auth_client.patch("/settings/", payload, format="json").status_code == 400


def test_settings_cannot_be_deleted(auth_client):
    assert auth_client.delete("/settings/").status_code == 405


def test_settings_are_shared_by_all_users(auth_client, other_client):
    """B12 (pinned, design question): settings are global and any signed-in user
    can change them, for example switch verified_only off for everyone. Decide
    whether this should be admin-only."""
    other_client.patch("/settings/", {"verified_only": False}, format="json")

    assert auth_client.get("/settings/").json()["verified_only"] is False
