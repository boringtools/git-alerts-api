"""Domain hosts scans: creating one over the API and running it in the worker.
Also proves this scan type never touches the GitHub, JavaScript or TruffleHog paths."""
from unittest import mock

import pytest

from core.clients.subfinder_client import SubfinderError
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

DOMAIN = "example.com"


@pytest.fixture
def queue():
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


@pytest.fixture
def hosts_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)


@pytest.fixture
def other_paths(monkeypatch):
    """Fail the test if another scan type's code is used."""

    def forbidden(name):
        def call(*args, **kwargs):
            raise AssertionError(f"{name} must not be used for a domain_hosts scan")

        return call

    for name in (
        "ScanOrchestrator",
        "GitHubClient",
        "validate_github_integration",
        "JsBundleScanOrchestrator",
        "JsDomainScanOrchestrator",
        "GitLabScanOrchestrator",
        "TruffleHogClient",
    ):
        monkeypatch.setattr(f"scans.tasks.{name}", forbidden(name))


@pytest.fixture
def hosts_orchestrator(monkeypatch):
    class Recorder:
        instances = []
        error = None

        def __init__(self, scan, subfinder_client, probe_client):
            self.scan = scan
            self.subfinder_client = subfinder_client
            self.probe_client = probe_client
            Recorder.instances.append(self)

        def run(self):
            if Recorder.error:
                raise Recorder.error

    monkeypatch.setattr("scans.tasks.DomainHostsScanOrchestrator", Recorder)
    return Recorder


class TestCreate:
    def test_needs_no_github_integration(self, auth_client, user, queue):
        response = auth_client.post(
            "/scans/", {"type": "domain_hosts", "value": " Example.COM. "}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.type == Scan.ScanTypes.DOMAIN_HOSTS
        assert scan.value == DOMAIN
        queue.assert_called_once_with(scan.id)

    @pytest.mark.parametrize(
        "value",
        [
            "acme",
            "localhost",
            "127.0.0.1",
            "169.254.169.254",
            "https://example.com",
            "example.com/path",
            "example.com:8443",
            "user@example.com",
            "example.com\nHost: evil",
        ],
    )
    def test_anything_but_a_public_hostname_is_rejected(self, auth_client, queue, value):
        response = auth_client.post(
            "/scans/", {"type": "domain_hosts", "value": value}, format="json"
        )

        assert response.status_code == 400
        assert "must be a domain" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    def test_github_scan_types_still_need_the_integration(self, auth_client, queue):
        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        assert "GitHub integration is not connected" in str(response.json())


class TestWorker:
    def test_completes_with_the_hosts_orchestrator_only(
        self, hosts_scan, hosts_orchestrator, other_paths
    ):
        run_scan_task(hosts_scan.id)

        hosts_scan.refresh_from_db()
        assert hosts_scan.status == Scan.ScanStatus.COMPLETED
        assert hosts_scan.completed_at is not None
        (instance,) = hosts_orchestrator.instances
        assert instance.scan == hosts_scan
        assert type(instance.subfinder_client).__name__ == "SubfinderClient"
        assert type(instance.probe_client).__name__ == "HostProbeClient"

    def test_failure_marks_the_scan_failed(self, hosts_scan, hosts_orchestrator, other_paths):
        hosts_orchestrator.error = SubfinderError("subfinder timed out")

        with pytest.raises(SubfinderError):
            run_scan_task(hosts_scan.id)

        hosts_scan.refresh_from_db()
        assert hosts_scan.status == Scan.ScanStatus.FAILED

    def test_js_domain_scan_does_not_use_the_hosts_orchestrator(
        self, user, make_scan, hosts_orchestrator, monkeypatch
    ):
        js_scan = make_scan(user, type=Scan.ScanTypes.JS_DOMAIN, value=DOMAIN)
        monkeypatch.setattr(
            "scans.tasks.JsDomainScanOrchestrator", lambda **kwargs: mock.Mock()
        )

        run_scan_task(js_scan.id)

        assert hosts_orchestrator.instances == []
