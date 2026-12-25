"""Token validators called before a scan and when an integration is saved."""
import pytest
import requests
import responses

from integrations.tasks import (
    validate_github_integration,
    validate_gitlab_integration,
    validate_postman_integration,
    validate_slack_integration,
)

GITHUB_USER = "https://api.github.com/user"
SLACK_AUTH = "https://slack.com/api/auth.test"
GITLAB_USER = "https://gitlab.com/api/v4/user"
GITLAB_TOKEN = "glpat-exampletoken0123456789"
TOKEN = "ghp_exampletoken0123456789"


@pytest.fixture
def http():
    with responses.RequestsMock() as mock:
        yield mock


class TestValidateGithubIntegration:
    def test_valid_token(self, http):
        http.get(GITHUB_USER, json={"login": "alice"})

        assert validate_github_integration(TOKEN) == (True, "")
        assert http.calls[0].request.headers["Authorization"] == f"token {TOKEN}"

    @pytest.mark.parametrize(
        "status, message",
        [
            (401, "Token is invalid or expired"),
            (403, "Token lacks required permissions"),
            (500, "GitHub API error: 500"),
            (404, "GitHub API error: 404"),
        ],
    )
    def test_rejected_token(self, http, status, message):
        http.get(GITHUB_USER, status=status)

        assert validate_github_integration(TOKEN) == (False, message)

    def test_network_error_is_reported_and_not_raised(self, http):
        http.get(GITHUB_USER, body=requests.ConnectionError("no route"))

        is_valid, message = validate_github_integration(TOKEN)

        assert is_valid is False
        assert message.startswith("Network error")

    def test_error_message_never_contains_the_token(self, http):
        http.get(GITHUB_USER, body=requests.ConnectionError("no route"))

        _, message = validate_github_integration(TOKEN)

        assert TOKEN not in message


class TestValidateGitlabIntegration:
    def test_valid_token(self, http):
        http.get(GITLAB_USER, json={"username": "alice"})

        assert validate_gitlab_integration(GITLAB_TOKEN) == (True, "")
        assert http.calls[0].request.headers["PRIVATE-TOKEN"] == GITLAB_TOKEN

    @pytest.mark.parametrize(
        "status, message",
        [
            (401, "Token is invalid or expired"),
            (403, "Token lacks required permissions (read_api)"),
            (500, "GitLab API error: 500"),
            (404, "GitLab API error: 404"),
        ],
    )
    def test_rejected_token(self, http, status, message):
        http.get(GITLAB_USER, status=status)

        assert validate_gitlab_integration(GITLAB_TOKEN) == (False, message)

    def test_redirect_is_not_followed_with_the_token(self, http):
        http.get(GITLAB_USER, status=302, headers={"Location": "https://evil.example.com/"})

        assert validate_gitlab_integration(GITLAB_TOKEN) == (False, "GitLab API error: 302")
        assert len(http.calls) == 1

    def test_network_error_is_reported_and_not_raised(self, http):
        http.get(GITLAB_USER, body=requests.ConnectionError(f"no route for {GITLAB_TOKEN}"))

        is_valid, message = validate_gitlab_integration(GITLAB_TOKEN)

        assert is_valid is False
        assert message == "Network error: ConnectionError"
        assert GITLAB_TOKEN not in message


class TestValidateSlackIntegration:
    def test_valid_token(self, http):
        http.post(SLACK_AUTH, json={"ok": True})

        assert validate_slack_integration("xoxb-example-token") is True
        assert http.calls[0].request.headers["Authorization"] == "Bearer xoxb-example-token"

    def test_rejected_token(self, http):
        http.post(SLACK_AUTH, json={"ok": False, "error": "invalid_auth"})

        assert validate_slack_integration("xoxb-example-token") is False

    def test_response_without_ok_is_treated_as_invalid(self, http):
        http.post(SLACK_AUTH, json={})

        assert validate_slack_integration("xoxb-example-token") is False

    def test_network_error_is_treated_as_invalid(self, http):
        http.post(SLACK_AUTH, body=requests.ConnectionError("no route"))

        assert validate_slack_integration("xoxb-example-token") is False

    def test_non_json_response_is_treated_as_invalid(self, http):
        http.post(SLACK_AUTH, body="<html>gateway error</html>", status=502)

        assert validate_slack_integration("xoxb-example-token") is False


POSTMAN_ME = "https://api.postman.com/me"
POSTMAN_KEY = "PMAK-example-key-0123456789"


class TestValidatePostmanIntegration:
    def test_valid_key(self, http):
        http.get(POSTMAN_ME, json={"user": {"id": 1}})

        assert validate_postman_integration(POSTMAN_KEY) == (True, "")
        assert http.calls[0].request.headers["X-Api-Key"] == POSTMAN_KEY
        assert POSTMAN_KEY not in http.calls[0].request.url

    @pytest.mark.parametrize(
        "status, message",
        [
            (401, "API key is invalid or expired"),
            (403, "API key is invalid or expired"),
            (500, "Postman API error: 500"),
            (302, "Postman API error: 302"),
        ],
    )
    def test_rejected_key(self, http, status, message):
        http.get(POSTMAN_ME, status=status, headers={"Location": "https://evil.example.com/"})

        assert validate_postman_integration(POSTMAN_KEY) == (False, message)
        assert len(http.calls) == 1

    def test_network_error_does_not_carry_the_key(self, http):
        http.get(POSTMAN_ME, body=requests.ConnectionError(f"no route for {POSTMAN_KEY}"))

        is_valid, message = validate_postman_integration(POSTMAN_KEY)

        assert is_valid is False
        assert POSTMAN_KEY not in message
