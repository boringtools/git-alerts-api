"""Login, the token lifecycle, API docs and the throttle setting."""
from datetime import timedelta

import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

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

        assert client.get("/scans/").status_code == 401

    def test_invalid_refresh_token_is_rejected(self, user):
        response = APIClient().post(
            "/api/token/refresh/", {"refresh": "not-a-token"}, format="json"
        )

        assert response.status_code == 401

    def test_invalid_access_token_answers_401(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")

        assert client.get("/scans/").status_code == 401

    def test_expired_access_token_answers_401_so_the_ui_can_refresh(self, user):
        """The UI refreshes its access token only when it sees a 401. A 403 here
        would leave a user with an expired token stuck until they log in again."""
        token = AccessToken.for_user(user)
        token.set_exp(lifetime=-timedelta(minutes=1))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        response = client.get("/scans/")

        assert response.status_code == 401
        assert response.json()["code"] == "token_not_valid"
        assert response.headers["WWW-Authenticate"].startswith("Bearer")

    def test_missing_token_answers_401(self, anon_client):
        assert anon_client.get("/scans/").status_code == 401

    def test_jwt_authentication_stays_first(self):
        """DRF takes the 401-or-403 decision from the first authentication class."""
        from api import settings as production

        assert production.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"][0] == (
            "rest_framework_simplejwt.authentication.JWTAuthentication"
        )


class TestDocs:
    @pytest.mark.parametrize("path", ["/api/schema/", "/api/docs/"])
    def test_docs_need_a_signed_in_user(self, anon_client, path):
        assert anon_client.get(path).status_code == 401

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
