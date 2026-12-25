"""GitLab scans: creating one over the API and running it in the worker. Also
proves a GitLab scan never touches the GitHub path and that the optional token
is used for gitlab.com only."""
from unittest import mock

import pytest

from core.clients.gitlab_client import GitLabAuthError, GitLabNotFoundError
from integrations.models import UserIntegration
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

SELF_HOSTED = "gitlab.example.com"
GITLAB_TOKEN = "glpat-exampletoken0123456789"

Provider = UserIntegration.Provider
Status = UserIntegration.Status


@pytest.fixture
def queue():
    """Capture the Celery dispatch so no broker is needed."""
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


@pytest.fixture
def github_path(monkeypatch):
    """Fail the test if anything on the GitHub scan path is used."""

    def forbidden(name):
        def call(*args, **kwargs):
            raise AssertionError(f"{name} must not be used for a GitLab scan")

        return call

    monkeypatch.setattr("scans.tasks.ScanOrchestrator", forbidden("ScanOrchestrator"))
    monkeypatch.setattr("scans.tasks.GitHubClient", forbidden("GitHubClient"))
    monkeypatch.setattr(
        "scans.tasks.validate_github_integration", forbidden("validate_github_integration")
    )


@pytest.fixture
def gitlab(monkeypatch):
    """Replace the GitLab client and orchestrator. Set `.error` to make run() fail."""

    class Recorder:
        clients = []
        runs = []
        error = None

        def __init__(self, scan, gitlab_client, trufflehog_client):
            self.gitlab_client = gitlab_client

        def run(self):
            Recorder.runs.append(self)
            if Recorder.error:
                raise Recorder.error

    def client(host, token=None):
        Recorder.clients.append({"host": host, "token": token})
        return Recorder.clients[-1]

    monkeypatch.setattr("scans.tasks.GitLabScanOrchestrator", Recorder)
    monkeypatch.setattr("scans.tasks.GitLabClient", client)
    return Recorder


@pytest.fixture
def gitlab_integration(user, make_integration):
    return make_integration(user, provider=Provider.GITLAB, token=GITLAB_TOKEN)


def create(client, scan_type, value):
    return client.post("/scans/", {"type": scan_type, "value": value}, format="json")


class TestCreateGroupScan:
    def test_needs_no_integration_at_all(self, auth_client, user, queue):
        response = create(auth_client, "gitlab_group", "acme/platform")

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert (scan.user, scan.type, scan.value) == (user, "gitlab_group", "acme/platform")
        assert scan.status == Scan.ScanStatus.QUEUED
        queue.assert_called_once_with(scan.id)

    @pytest.mark.parametrize(
        "value, stored",
        [
            (" /acme/platform/ ", "acme/platform"),
            ("https://gitlab.com/groups/acme/platform", "acme/platform"),
            ("https://gitlab.com/acme/-/group_members", "acme"),
            ("https://GitLab.Example.com/acme/", "https://gitlab.example.com/acme"),
        ],
    )
    def test_value_is_stored_in_one_form(self, auth_client, queue, value, stored):
        response = create(auth_client, "gitlab_group", value)

        assert response.status_code == 201
        assert response.json()["value"] == stored
        assert Scan.objects.get().value == stored

    @pytest.mark.parametrize(
        "value",
        [
            "acme platform",
            "../admin",
            "acme?x=1",
            "http://gitlab.example.com/acme",
            "file://gitlab.example.com/acme",
            "https://user:pass@gitlab.example.com/acme",
            "https://gitlab.example.com:8443/acme",
            "https://gitlab.example.com",
            "https://localhost/acme",
            "https://127.0.0.1/acme",
            "https://169.254.169.254/acme",
        ],
    )
    def test_bad_value_is_rejected(self, auth_client, queue, value):
        response = create(auth_client, "gitlab_group", value)

        assert response.status_code == 400
        assert "must be a group path" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    def test_duplicate_active_scan_is_matched_on_the_stored_form(
        self, auth_client, user, make_scan, queue
    ):
        make_scan(user, type="gitlab_group", value="acme/platform")

        response = create(auth_client, "gitlab_group", "https://gitlab.com/groups/acme/platform")

        assert response.status_code == 400
        assert "already queued or in progress" in str(response.json())
        queue.assert_not_called()


class TestCreateInstanceScan:
    def test_needs_no_integration_at_all(self, auth_client, queue):
        response = create(auth_client, "gitlab_instance", " GitLab.Example.com. ")

        assert response.status_code == 201
        assert Scan.objects.get().value == SELF_HOSTED

    @pytest.mark.parametrize(
        "value",
        [
            "acme",
            "localhost",
            "127.0.0.1",
            "169.254.169.254",
            "[::1]",
            "https://gitlab.example.com",
            "gitlab.example.com/acme",
            "gitlab.example.com:8443",
            "user@gitlab.example.com",
        ],
    )
    def test_anything_but_a_public_hostname_is_rejected(self, auth_client, queue, value):
        response = create(auth_client, "gitlab_instance", value)

        assert response.status_code == 400
        assert "must be a hostname" in str(response.json())
        queue.assert_not_called()

    @pytest.mark.parametrize("value", ["gitlab.com", "GitLab.com", "gitlab.com."])
    def test_gitlab_com_as_a_whole_is_refused(self, auth_client, queue, value):
        response = create(auth_client, "gitlab_instance", value)

        assert response.status_code == 400
        assert "too large to scan as a whole" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()


class TestCreateSearchScan:
    def test_needs_no_integration_at_all(self, auth_client, queue):
        response = create(auth_client, "gitlab_search_projects", "  deploy   scripts ")

        assert response.status_code == 201
        assert Scan.objects.get().value == "deploy scripts"
        queue.assert_called_once()

    def test_topic_form_is_kept(self, auth_client, queue):
        response = create(auth_client, "gitlab_search_projects", "Topic: ansible")

        assert response.status_code == 201
        assert Scan.objects.get().value == "topic:ansible"

    @pytest.mark.parametrize("value", ["ab", "topic:", "topic:ab", "a" * 101])
    def test_bad_term_is_rejected(self, auth_client, queue, value):
        response = create(auth_client, "gitlab_search_projects", value)

        assert response.status_code == 400
        assert "must be a search term" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()


class TestRun:
    def test_group_scan_completes_without_any_integration(self, user, make_scan, github_path, gitlab):
        scan = make_scan(user, type="gitlab_group", value="acme/platform")

        run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert scan.completed_at is not None
        assert gitlab.clients == [{"host": "gitlab.com", "token": None}]
        assert len(gitlab.runs) == 1

    def test_gitlab_com_scan_uses_the_users_token(
        self, user, make_scan, github_path, gitlab, gitlab_integration
    ):
        scan = make_scan(user, type="gitlab_group", value="acme")

        run_scan_task(scan.id)

        assert gitlab.clients == [{"host": "gitlab.com", "token": GITLAB_TOKEN}]

    def test_search_scan_runs_on_gitlab_com_with_the_users_token(
        self, user, make_scan, github_path, gitlab, gitlab_integration
    ):
        # Even a hostname as the search term is only a term: the host stays gitlab.com.
        scan = make_scan(user, type="gitlab_search_projects", value=SELF_HOSTED)

        run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert gitlab.clients == [{"host": "gitlab.com", "token": GITLAB_TOKEN}]

    @pytest.mark.parametrize(
        "scan_type, value",
        [
            ("gitlab_group", f"https://{SELF_HOSTED}/acme"),
            ("gitlab_instance", SELF_HOSTED),
        ],
    )
    def test_token_is_never_given_to_a_self_hosted_client(
        self, user, make_scan, github_path, gitlab, gitlab_integration, scan_type, value
    ):
        scan = make_scan(user, type=scan_type, value=value)

        run_scan_task(scan.id)

        assert gitlab.clients == [{"host": SELF_HOSTED, "token": None}]

    @pytest.mark.parametrize("status", [Status.FAILED, Status.PENDING])
    def test_token_that_is_not_connected_is_not_used(
        self, user, make_scan, make_integration, github_path, gitlab, status
    ):
        make_integration(user, provider=Provider.GITLAB, status=status, token=GITLAB_TOKEN)
        scan = make_scan(user, type="gitlab_group", value="acme")

        run_scan_task(scan.id)

        assert gitlab.clients == [{"host": "gitlab.com", "token": None}]

    def test_another_users_token_is_not_used(
        self, user, other_user, make_scan, make_integration, github_path, gitlab
    ):
        make_integration(other_user, provider=Provider.GITLAB, token=GITLAB_TOKEN)
        scan = make_scan(user, type="gitlab_group", value="acme")

        run_scan_task(scan.id)

        assert gitlab.clients == [{"host": "gitlab.com", "token": None}]

    def test_github_token_is_not_used_as_a_gitlab_token(
        self, user, make_scan, github_path, gitlab, connected_github_integration
    ):
        scan = make_scan(user, type="gitlab_group", value="acme")

        run_scan_task(scan.id)

        assert gitlab.clients == [{"host": "gitlab.com", "token": None}]
        connected_github_integration.refresh_from_db()
        assert connected_github_integration.last_validated_at is None

    def test_rejected_token_fails_the_scan_and_the_integration(
        self, user, make_scan, github_path, gitlab, gitlab_integration
    ):
        gitlab.error = GitLabAuthError("Invalid GitLab token")
        scan = make_scan(user, type="gitlab_group", value="acme")

        with pytest.raises(GitLabAuthError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        gitlab_integration.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
        assert gitlab_integration.status == Status.FAILED
        assert gitlab_integration.error_message == "GitLab token is invalid or expired"
        assert gitlab_integration.last_validated_at is not None

    def test_other_failure_fails_the_scan_and_keeps_the_integration(
        self, user, make_scan, github_path, gitlab, gitlab_integration
    ):
        gitlab.error = GitLabNotFoundError("not found on gitlab.com, or not public")
        scan = make_scan(user, type="gitlab_group", value="acme")

        with pytest.raises(GitLabNotFoundError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        gitlab_integration.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
        assert gitlab_integration.status == Status.CONNECTED
