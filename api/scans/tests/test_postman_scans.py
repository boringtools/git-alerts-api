"""Postman scans: creating one over the API and running it in the worker."""
from unittest import mock

import pytest

from core.clients.postman_client import PostmanAuthError
from integrations.models import UserIntegration
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

KEY = "PMAK-example-key-0123456789"
ID_1 = "11111111-1111-4111-8111-111111111111"
Provider = UserIntegration.Provider
Status = UserIntegration.Status


@pytest.fixture
def queue():
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


@pytest.fixture
def postman(user, make_integration):
    return make_integration(user, provider=Provider.POSTMAN, token=KEY)


@pytest.fixture
def postman_orchestrator(monkeypatch):
    class Recorder:
        instances = []
        error = None

        def __init__(self, scan, postman_client, trufflehog_client, token):
            self.scan = scan
            self.postman_client = postman_client
            self.token = token
            Recorder.instances.append(self)

        def run(self):
            if Recorder.error:
                raise Recorder.error

    monkeypatch.setattr("scans.tasks.PostmanScanOrchestrator", Recorder)
    return Recorder


class TestCreate:
    def test_search_is_created_without_a_github_integration(self, auth_client, postman, queue):
        response = auth_client.post(
            "/scans/", {"type": "postman_search", "value": "  Acme   Pay "}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.type == Scan.ScanTypes.POSTMAN_SEARCH
        assert scan.value == "Acme Pay"
        queue.assert_called_once_with(scan.id)

    @pytest.mark.parametrize(
        "value", [ID_1.upper(), f"https://go.postman.co/workspace/{ID_1}/overview"]
    )
    def test_workspace_value_is_stored_as_the_id(self, auth_client, postman, queue, value):
        response = auth_client.post(
            "/scans/", {"type": "postman_workspace", "value": value}, format="json"
        )

        assert response.status_code == 201
        assert Scan.objects.get().value == ID_1

    @pytest.mark.parametrize(
        "value", ["acme", f"https://evil.example.com/workspace/{ID_1}", f"{ID_1} --json"]
    )
    def test_workspace_value_that_is_not_an_id_is_rejected(
        self, auth_client, postman, queue, value
    ):
        response = auth_client.post(
            "/scans/", {"type": "postman_workspace", "value": value}, format="json"
        )

        assert response.status_code == 400
        assert "workspace id" in str(response.json())
        queue.assert_not_called()

    def test_search_term_that_is_too_short_is_rejected(self, auth_client, postman, queue):
        response = auth_client.post(
            "/scans/", {"type": "postman_search", "value": "a"}, format="json"
        )

        assert response.status_code == 400
        assert "search term" in str(response.json())
        queue.assert_not_called()

    @pytest.mark.parametrize("scan_type", ["postman_search", "postman_workspace"])
    def test_needs_a_connected_postman_integration(
        self, auth_client, connected_github_integration, queue, scan_type
    ):
        value = ID_1 if scan_type == "postman_workspace" else "acme"

        response = auth_client.post("/scans/", {"type": scan_type, "value": value}, format="json")

        assert response.status_code == 400
        assert "Postman integration is not connected" in str(response.json())
        queue.assert_not_called()

    def test_failed_postman_integration_does_not_count(self, auth_client, make_integration, user, queue):
        make_integration(user, provider=Provider.POSTMAN, status=Status.FAILED, token=KEY)

        response = auth_client.post(
            "/scans/", {"type": "postman_search", "value": "acme"}, format="json"
        )

        assert response.status_code == 400

    def test_another_users_postman_integration_does_not_count(
        self, other_client, postman, queue
    ):
        response = other_client.post(
            "/scans/", {"type": "postman_search", "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        queue.assert_not_called()


class TestWorker:
    def test_completes_with_the_users_key_and_no_github(
        self, user, make_scan, postman, postman_orchestrator, monkeypatch
    ):
        for name in ("ScanOrchestrator", "GitHubClient", "SubfinderClient", "NucleiClient"):
            monkeypatch.setattr(
                f"scans.tasks.{name}", mock.Mock(side_effect=AssertionError(name))
            )
        scan = make_scan(user, type=Scan.ScanTypes.POSTMAN_SEARCH, value="acme")

        run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert scan.completed_at is not None
        (instance,) = postman_orchestrator.instances
        assert instance.token == KEY
        assert instance.postman_client.token == KEY

    def test_another_users_key_is_never_used(
        self, other_user, make_scan, postman, postman_orchestrator
    ):
        scan = make_scan(other_user, type=Scan.ScanTypes.POSTMAN_WORKSPACE, value=ID_1)

        with pytest.raises(ValueError, match="not connected"):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
        assert postman_orchestrator.instances == []

    def test_refused_key_fails_the_scan_and_the_integration(
        self, user, make_scan, postman, postman_orchestrator
    ):
        postman_orchestrator.error = PostmanAuthError("refused")
        scan = make_scan(user, type=Scan.ScanTypes.POSTMAN_SEARCH, value="acme")

        with pytest.raises(PostmanAuthError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        postman.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
        assert postman.status == Status.FAILED
        assert postman.error_message == "Postman API key is invalid or expired"
        assert postman.last_validated_at is not None

    def test_other_failure_leaves_the_integration_connected(
        self, user, make_scan, postman, postman_orchestrator
    ):
        postman_orchestrator.error = RuntimeError("boom")
        scan = make_scan(user, type=Scan.ScanTypes.POSTMAN_WORKSPACE, value=ID_1)

        with pytest.raises(RuntimeError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        postman.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
        assert postman.status == Status.CONNECTED
