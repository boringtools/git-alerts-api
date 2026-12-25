"""The Celery task that validates a saved integration token."""
import pytest

from integrations.models import UserIntegration
from integrations.tasks import run_validation_task

pytestmark = pytest.mark.django_db

Status = UserIntegration.Status
Provider = UserIntegration.Provider


@pytest.fixture
def github_says(monkeypatch):
    def _set(result):
        seen = []

        def validate(token):
            seen.append(token)
            return result

        monkeypatch.setattr("integrations.tasks.validate_github_integration", validate)
        return seen

    return _set


@pytest.fixture
def slack_says(monkeypatch):
    def _set(result):
        monkeypatch.setattr("integrations.tasks.validate_slack_integration", lambda token: result)

    return _set


def test_valid_github_token_connects_the_integration(user, make_integration, github_says):
    seen = github_says((True, ""))
    integration = make_integration(user, status=Status.FAILED, token="ghp_new_token_0123456789")
    integration.error_message = "Token is invalid or expired"
    integration.save()

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert seen == ["ghp_new_token_0123456789"]
    assert integration.status == Status.CONNECTED
    assert integration.error_message == ""
    assert integration.last_validated_at is not None


def test_invalid_github_token_fails_the_integration(user, make_integration, github_says):
    github_says((False, "Token lacks required permissions"))
    integration = make_integration(user, status=Status.CONNECTED)

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.FAILED
    assert integration.error_message == "Token lacks required permissions"
    assert integration.last_validated_at is not None


@pytest.fixture
def gitlab_says(monkeypatch):
    def _set(result):
        seen = []

        def validate(token):
            seen.append(token)
            return result

        monkeypatch.setattr("integrations.tasks.validate_gitlab_integration", validate)
        return seen

    return _set


def test_valid_gitlab_token_connects_the_integration(user, make_integration, gitlab_says):
    seen = gitlab_says((True, ""))
    integration = make_integration(
        user, provider=Provider.GITLAB, status=Status.FAILED, token="glpat-new-token-0123456789"
    )
    integration.error_message = "Token is invalid or expired"
    integration.save()

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert seen == ["glpat-new-token-0123456789"]
    assert integration.status == Status.CONNECTED
    assert integration.error_message == ""
    assert integration.last_validated_at is not None


def test_invalid_gitlab_token_fails_the_integration(user, make_integration, gitlab_says):
    gitlab_says((False, "Token is invalid or expired"))
    integration = make_integration(user, provider=Provider.GITLAB)

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.FAILED
    assert integration.error_message == "Token is invalid or expired"


def test_gitlab_token_is_not_checked_against_github(
    user, make_integration, gitlab_says, github_says
):
    github_seen = github_says((True, ""))
    gitlab_says((True, ""))
    integration = make_integration(user, provider=Provider.GITLAB)

    run_validation_task(integration.id)

    assert github_seen == []


def test_valid_slack_token_connects_the_integration(user, make_integration, slack_says):
    slack_says(True)
    integration = make_integration(user, provider=Provider.SLACK, status=Status.DISCONNECTED)

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.CONNECTED
    assert integration.error_message == ""


def test_invalid_slack_token_fails_the_integration(user, make_integration, slack_says):
    slack_says(False)
    integration = make_integration(user, provider=Provider.SLACK)

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.FAILED
    assert integration.error_message == "Slack token validation failed"


def test_unknown_provider_fails_the_integration(user, make_integration):
    integration = make_integration(user, provider="bitbucket")

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.FAILED
    assert integration.error_message == "Unknown provider"


def test_unknown_integration_id_raises(db):
    with pytest.raises(UserIntegration.DoesNotExist):
        run_validation_task(999_999)


def test_validator_crash_is_raised_and_leaves_the_integration_pending(
    user, make_integration, monkeypatch
):
    def crash(token):
        raise RuntimeError("unexpected")

    monkeypatch.setattr("integrations.tasks.validate_github_integration", crash)
    integration = make_integration(user, status=Status.CONNECTED)

    with pytest.raises(RuntimeError):
        run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.PENDING


@pytest.fixture
def postman_says(monkeypatch):
    def _set(result):
        seen = []

        def validate(token):
            seen.append(token)
            return result

        monkeypatch.setattr("integrations.tasks.validate_postman_integration", validate)
        return seen

    return _set


def test_valid_postman_key_connects_the_integration(user, make_integration, postman_says):
    seen = postman_says((True, ""))
    integration = make_integration(
        user, provider=Provider.POSTMAN, status=Status.FAILED, token="PMAK-new-key-0123456789"
    )
    integration.error_message = "API key is invalid or expired"
    integration.save()

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert seen == ["PMAK-new-key-0123456789"]
    assert integration.status == Status.CONNECTED
    assert integration.error_message == ""


def test_invalid_postman_key_fails_the_integration(
    user, make_integration, postman_says, github_says
):
    github_seen = github_says((True, ""))
    postman_says((False, "API key is invalid or expired"))
    integration = make_integration(user, provider=Provider.POSTMAN)

    run_validation_task(integration.id)

    integration.refresh_from_db()
    assert integration.status == Status.FAILED
    assert integration.error_message == "API key is invalid or expired"
    assert github_seen == []
