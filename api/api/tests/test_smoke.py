"""Proves the test settings load, the database is reachable and migrations apply."""
import pytest
from django.conf import settings


def test_test_settings_are_active():
    assert settings.SETTINGS_MODULE == "api.settings_test"
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


@pytest.mark.django_db
def test_home_endpoint_is_healthy(anon_client):
    response = anon_client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": "GitAlerts API",
        "version": "1.0.0",
        "status": "healthy",
    }
