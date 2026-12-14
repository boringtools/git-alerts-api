"""The Celery scan task: status transitions of the scan and of the GitHub
integration for every way a scan can end. The task is called directly, with
the token validator and the orchestrator replaced."""
import pytest

from core.clients.github_client import GitHubAuthError
from integrations.models import UserIntegration
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

TOKEN = "ghp_test_token_0123456789"


@pytest.fixture
def valid_token(monkeypatch):
    seen = []

    def validate(token):
        seen.append(token)
        return (True, "")

    monkeypatch.setattr("scans.tasks.validate_github_integration", validate)
    return seen


@pytest.fixture
def orchestrator(monkeypatch):
    """Replace ScanOrchestrator. Set `orchestrator.error` to make run() fail."""

    class Recorder:
        instances = []
        error = None

        def __init__(self, scan, github_client, trufflehog_client):
            self.scan = scan
            self.github_client = github_client
            self.trufflehog_client = trufflehog_client
            Recorder.instances.append(self)

        def run(self):
            if Recorder.error:
                raise Recorder.error

    monkeypatch.setattr("scans.tasks.ScanOrchestrator", Recorder)
    return Recorder


def test_successful_scan_is_marked_completed(
    scan, connected_github_integration, valid_token, orchestrator
):
    run_scan_task(scan.id)

    scan.refresh_from_db()
    connected_github_integration.refresh_from_db()
    assert scan.status == Scan.ScanStatus.COMPLETED
    assert scan.completed_at is not None
    assert connected_github_integration.status == UserIntegration.Status.CONNECTED
    assert connected_github_integration.last_validated_at is not None


def test_orchestrator_gets_the_decrypted_token_of_the_scan_owner(
    scan, connected_github_integration, valid_token, orchestrator, other_user, make_integration
):
    make_integration(other_user, token="ghp_other_users_token_999")

    run_scan_task(scan.id)

    assert valid_token == [TOKEN]
    (instance,) = orchestrator.instances
    assert instance.scan == scan
    assert instance.github_client.token == TOKEN


def test_invalid_token_fails_the_scan_before_any_scanning(
    scan, connected_github_integration, orchestrator, monkeypatch
):
    monkeypatch.setattr(
        "scans.tasks.validate_github_integration",
        lambda token: (False, "Token is invalid or expired"),
    )

    with pytest.raises(ValueError, match="Token is invalid or expired"):
        run_scan_task(scan.id)

    scan.refresh_from_db()
    connected_github_integration.refresh_from_db()
    assert scan.status == Scan.ScanStatus.FAILED
    assert connected_github_integration.status == UserIntegration.Status.FAILED
    assert connected_github_integration.error_message == "Token is invalid or expired"
    assert orchestrator.instances == []


def test_token_revoked_mid_scan_fails_scan_and_integration(
    scan, connected_github_integration, valid_token, orchestrator
):
    orchestrator.error = GitHubAuthError("Invalid GitHub token")

    with pytest.raises(GitHubAuthError):
        run_scan_task(scan.id)

    scan.refresh_from_db()
    connected_github_integration.refresh_from_db()
    assert scan.status == Scan.ScanStatus.FAILED
    assert scan.completed_at is None
    assert connected_github_integration.status == UserIntegration.Status.FAILED
    assert connected_github_integration.error_message == "GitHub token is invalid or expired"


def test_other_errors_fail_the_scan_but_keep_the_integration(
    scan, connected_github_integration, valid_token, orchestrator
):
    orchestrator.error = RuntimeError("database went away")

    with pytest.raises(RuntimeError):
        run_scan_task(scan.id)

    scan.refresh_from_db()
    connected_github_integration.refresh_from_db()
    assert scan.status == Scan.ScanStatus.FAILED
    assert connected_github_integration.status == UserIntegration.Status.CONNECTED


def test_scan_without_a_github_integration_fails(scan, valid_token, orchestrator):
    with pytest.raises(Exception):
        run_scan_task(scan.id)

    scan.refresh_from_db()
    assert scan.status == Scan.ScanStatus.FAILED
    assert orchestrator.instances == []


def test_slack_integration_is_not_used_as_the_github_token(
    scan, user, make_integration, valid_token, orchestrator
):
    make_integration(user, provider=UserIntegration.Provider.SLACK, token="xoxb-slack-token-1")

    with pytest.raises(Exception):
        run_scan_task(scan.id)

    assert valid_token == []


def test_unknown_scan_id_raises(db, valid_token, orchestrator):
    with pytest.raises(Scan.DoesNotExist):
        run_scan_task(999_999)
