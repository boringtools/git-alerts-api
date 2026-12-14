"""Login, the token lifecycle, API docs and the throttle setting."""
import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db

CREDENTIALS = {"username": "alice", "password": "alice-pass-123"}


def login(client=None):
    client = client or APIClient()
    return client.post("/api/token/", CREDENTIALS, format="json")


class TestTokens:
    def test_login_returns_an_access_and_a_refresh_token(self, user):
        response = login()

        assert response.status_code == 200
        assert set(response.json()) == {"access", "refresh"}

    def test_wrong_password_is_rejected(self, user):
        response = APIClient().post(
            "/api/token/", {"username": "alice", "password": "wrong"}, format="json"
        )

        assert response.status_code == 401
        assert "access" not in response.json()

    def test_access_token_authenticates_api_calls(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login().json()['access']}")

        assert client.get("/scans/").status_code == 200

    def test_refresh_token_returns_a_new_access_token(self, user):
        refresh = login().json()["refresh"]

        response = APIClient().post("/api/token/refresh/", {"refresh": refresh}, format="json")

        assert response.status_code == 200
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
        assert client.get("/scans/").status_code == 200

    def test_refresh_token_cannot_be_used_as_an_access_token(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login().json()['refresh']}")

        assert client.get("/scans/").status_code in (401, 403)

    def test_invalid_refresh_token_is_rejected(self, user):
        response = APIClient().post(
            "/api/token/refresh/", {"refresh": "not-a-token"}, format="json"
        )

        assert response.status_code == 401

    @pytest.mark.xfail(
        strict=True,
        reason="B15: SessionAuthentication is listed first, so DRF answers 403 "
        "instead of 401 for a missing or expired token. The UI only refreshes "
        "its access token on 401, so an expired session never recovers.",
    )
    def test_expired_or_invalid_access_token_answers_401(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")

        assert client.get("/scans/").status_code == 401


class TestDocs:
    @pytest.mark.parametrize("path", ["/api/schema/", "/api/docs/"])
    def test_docs_need_a_signed_in_user(self, anon_client, path):
        assert anon_client.get(path).status_code in (401, 403)

    @pytest.mark.parametrize("path", ["/api/schema/", "/api/docs/"])
    def test_docs_are_served_to_a_signed_in_user(self, auth_client, path):
        assert auth_client.get(path).status_code == 200


class TestProductionSettings:
    def test_anonymous_requests_are_throttled_in_the_real_settings(self):
        """The test settings switch throttling off. This pins the production value,
        which is what limits password guessing on /api/token/."""
        from api import settings as production

        assert production.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"] == [
            "rest_framework.throttling.AnonRateThrottle"
        ]
        assert production.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] == {"anon": "10/min"}
