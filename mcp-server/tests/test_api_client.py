"""The HTTP client every MCP tool uses: login, token reuse and response handling.
`responses` intercepts all HTTP, so no GitAlerts API is needed."""
import json

import pytest
import requests
import responses

from config import ConfigError
from tests.conftest import API_BASE_URL
from utils.api_client import GitAlertsAPIClient, get_client

LOGIN = f"{API_BASE_URL}/api/token/"


@pytest.fixture
def http():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.post(LOGIN, json={"access": "access-1", "refresh": "refresh-1"})
        yield mock


def logins(http):
    return [call for call in http.calls if call.request.url == LOGIN]


class TestLogin:
    def test_logs_in_with_the_configured_credentials(self, http):
        http.get(f"{API_BASE_URL}/scans/", json=[])

        GitAlertsAPIClient().request("GET", "/scans/")

        (login,) = logins(http)
        assert json.loads(login.request.body) == {
            "username": "mcp-user",
            "password": "mcp-pass-123",
        }

    def test_password_is_sent_in_the_body_and_never_in_the_url(self, http):
        http.get(f"{API_BASE_URL}/scans/", json=[])

        GitAlertsAPIClient().request("GET", "/scans/")

        assert all("mcp-pass-123" not in call.request.url for call in http.calls)

    def test_requests_carry_the_access_token(self, http):
        http.get(f"{API_BASE_URL}/scans/", json=[])

        GitAlertsAPIClient().request("GET", "/scans/")

        assert http.calls[-1].request.headers["Authorization"] == "Bearer access-1"

    def test_one_client_logs_in_once_for_many_requests(self, http):
        http.get(f"{API_BASE_URL}/scans/", json=[])
        client = GitAlertsAPIClient()

        client.request("GET", "/scans/")
        client.request("GET", "/scans/")
        client.request("GET", "/scans/")

        assert len(logins(http)) == 1

    def test_logs_in_again_once_the_token_has_expired(self, http):
        http.get(f"{API_BASE_URL}/scans/", json=[])
        client = GitAlertsAPIClient()
        client.request("GET", "/scans/")

        client.access_token_expiry = 0
        client.request("GET", "/scans/")

        assert len(logins(http)) == 2

    def test_failed_login_raises_and_sends_no_api_request(self, http):
        http.replace(responses.POST, LOGIN, status=401, json={"detail": "No active account"})
        http.get(f"{API_BASE_URL}/scans/", json=[])

        with pytest.raises(requests.HTTPError):
            GitAlertsAPIClient().request("GET", "/scans/")

        assert len(http.calls) == 1

    @pytest.mark.parametrize(
        "missing", ["GITALERTS_API_BASE_URL", "GITALERTS_USERNAME", "GITALERTS_PASSWORD"]
    )
    def test_missing_configuration_raises(self, monkeypatch, missing):
        monkeypatch.delenv(missing)

        with pytest.raises(ConfigError, match=missing):
            GitAlertsAPIClient()


class TestRequest:
    def test_returns_the_parsed_json_body(self, http):
        http.get(f"{API_BASE_URL}/scans/7/", json={"id": 7})

        assert GitAlertsAPIClient().request("GET", "/scans/7/") == {"id": 7}

    def test_passes_json_and_query_parameters_through(self, http):
        http.post(f"{API_BASE_URL}/scans/", json={"id": 1}, status=201)
        http.get(f"{API_BASE_URL}/findings/", json=[])
        client = GitAlertsAPIClient()

        client.request("POST", "/scans/", json={"type": "org_repos", "value": "acme"})
        client.request("GET", "/findings/", params={"scan": 3})

        assert json.loads(http.calls[-2].request.body) == {"type": "org_repos", "value": "acme"}
        assert http.calls[-1].request.url == f"{API_BASE_URL}/findings/?scan=3"

    def test_no_content_returns_none(self, http):
        http.delete(f"{API_BASE_URL}/scans/7/", status=204)

        assert GitAlertsAPIClient().request("DELETE", "/scans/7/") is None

    def test_empty_body_returns_none(self, http):
        http.get(f"{API_BASE_URL}/scans/", body="", status=200)

        assert GitAlertsAPIClient().request("GET", "/scans/") is None

    @pytest.mark.parametrize("status", [400, 403, 404, 500])
    def test_error_status_raises(self, http, status):
        http.get(f"{API_BASE_URL}/scans/7/", status=status, json={"detail": "nope"})

        with pytest.raises(requests.HTTPError):
            GitAlertsAPIClient().request("GET", "/scans/7/")

    def test_requests_have_a_timeout(self, http, monkeypatch):
        seen = []
        real_request = requests.request

        def spy(**kwargs):
            seen.append(kwargs.get("timeout"))
            return real_request(**kwargs)

        monkeypatch.setattr("utils.api_client.requests.request", spy)
        http.get(f"{API_BASE_URL}/scans/", json=[])

        GitAlertsAPIClient().request("GET", "/scans/")

        assert seen == [15]


class TestRejectedToken:
    """The client is long-lived, so it must recover when the API stops
    accepting a token it still believes is valid."""

    def test_logs_in_again_and_retries_once_on_401(self, http):
        http.get(f"{API_BASE_URL}/scans/", status=401, json={"code": "token_not_valid"})
        http.get(f"{API_BASE_URL}/scans/", json=[{"id": 1}])
        client = GitAlertsAPIClient()

        assert client.request("GET", "/scans/") == [{"id": 1}]
        assert len(logins(http)) == 2

    def test_gives_up_after_one_retry(self, http):
        http.get(f"{API_BASE_URL}/scans/", status=401, json={"code": "token_not_valid"})
        client = GitAlertsAPIClient()

        with pytest.raises(requests.HTTPError):
            client.request("GET", "/scans/")

        assert len(logins(http)) == 2
        assert len([c for c in http.calls if c.request.url.endswith("/scans/")]) == 2

    def test_403_is_not_retried(self, http):
        http.get(f"{API_BASE_URL}/scans/", status=403, json={"detail": "nope"})
        client = GitAlertsAPIClient()

        with pytest.raises(requests.HTTPError):
            client.request("GET", "/scans/")

        assert len(logins(http)) == 1


class TestGetClient:
    def test_returns_the_same_client_every_time(self):
        assert get_client() is get_client()

    def test_a_configuration_error_is_not_cached(self, monkeypatch):
        monkeypatch.delenv("GITALERTS_PASSWORD")
        with pytest.raises(ConfigError):
            get_client()

        monkeypatch.setenv("GITALERTS_PASSWORD", "mcp-pass-123")

        assert get_client().password == "mcp-pass-123"
