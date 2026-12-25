"""JavaScript bundle scans: creating one over the API and running it in the
worker. Also proves this scan type never touches the GitHub path."""
from unittest import mock

import pytest

from core.clients.js_bundle_client import CollectedFile, JsCollectError, JsCollection
from findings.models import Finding
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

HOST = "app.example.com"


@pytest.fixture
def queue():
    """Capture the Celery dispatch so no broker is needed."""
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


@pytest.fixture
def js_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.JS_BUNDLES, value=HOST)


@pytest.fixture
def github_path(monkeypatch):
    """Fail the test if anything on the GitHub scan path is used."""
    used = []

    def forbidden(name):
        def call(*args, **kwargs):
            used.append(name)
            raise AssertionError(f"{name} must not be used for a js_bundles scan")

        return call

    monkeypatch.setattr("scans.tasks.ScanOrchestrator", forbidden("ScanOrchestrator"))
    monkeypatch.setattr("scans.tasks.GitHubClient", forbidden("GitHubClient"))
    monkeypatch.setattr(
        "scans.tasks.validate_github_integration", forbidden("validate_github_integration")
    )
    return used


@pytest.fixture
def js_orchestrator(monkeypatch):
    """Replace JsBundleScanOrchestrator. Set `.error` to make run() fail."""

    class Recorder:
        instances = []
        error = None

        def __init__(self, scan, collector, trufflehog_client):
            self.scan = scan
            self.collector = collector
            self.trufflehog_client = trufflehog_client
            Recorder.instances.append(self)

        def run(self):
            if Recorder.error:
                raise Recorder.error

    monkeypatch.setattr("scans.tasks.JsBundleScanOrchestrator", Recorder)
    return Recorder


class TestCreate:
    def test_needs_no_github_integration(self, auth_client, user, queue):
        response = auth_client.post(
            "/scans/", {"type": "js_bundles", "value": HOST}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.user == user
        assert scan.type == Scan.ScanTypes.JS_BUNDLES
        assert scan.value == HOST
        assert scan.status == Scan.ScanStatus.QUEUED
        queue.assert_called_once_with(scan.id)

    def test_hostname_is_stored_normalised(self, auth_client, queue):
        response = auth_client.post(
            "/scans/", {"type": "js_bundles", "value": " App.Example.COM. "}, format="json"
        )

        assert response.status_code == 201
        assert response.json()["value"] == HOST
        assert Scan.objects.get().value == HOST

    @pytest.mark.parametrize(
        "value",
        [
            "acme",
            "localhost",
            "127.0.0.1",
            "169.254.169.254",
            "[::1]",
            "https://app.example.com",
            "app.example.com/path",
            "app.example.com:8443",
            "user@app.example.com",
            "app.example.com?x=1",
            "app example.com",
            "app.example.com\nHost: evil",
            "-app.example.com",
        ],
    )
    def test_anything_but_a_public_hostname_is_rejected(self, auth_client, queue, value):
        response = auth_client.post(
            "/scans/", {"type": "js_bundles", "value": value}, format="json"
        )

        assert response.status_code == 400
        assert "must be a hostname" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    def test_duplicate_active_scan_is_matched_on_the_normalised_host(
        self, auth_client, user, make_scan, queue
    ):
        make_scan(user, type="js_bundles", value=HOST, status=Scan.ScanStatus.INPROGRESS)

        response = auth_client.post(
            "/scans/", {"type": "js_bundles", "value": "APP.example.com."}, format="json"
        )

        assert response.status_code == 400
        assert "already queued or in progress" in str(response.json())
        queue.assert_not_called()

    def test_another_users_active_scan_does_not_block(
        self, auth_client, other_user, make_scan, queue
    ):
        make_scan(other_user, type="js_bundles", value=HOST)

        response = auth_client.post(
            "/scans/", {"type": "js_bundles", "value": HOST}, format="json"
        )

        assert response.status_code == 201

    @pytest.mark.parametrize(
        "scan_type", [t for t in Scan.ScanTypes.values if not t.startswith(("js_", "gitlab_", "domain_", "postman_"))]
    )
    def test_github_scan_types_still_need_the_integration(
        self, auth_client, queue, scan_type
    ):
        response = auth_client.post(
            "/scans/", {"type": scan_type, "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    @pytest.mark.parametrize(
        "scan_type", [t for t in Scan.ScanTypes.values if not t.startswith(("js_", "gitlab_", "domain_", "postman_"))]
    )
    def test_github_scan_values_are_not_treated_as_hostnames(
        self, auth_client, connected_github_integration, queue, scan_type
    ):
        response = auth_client.post(
            "/scans/", {"type": scan_type, "value": "Acme-Corp"}, format="json"
        )

        assert response.status_code == 201
        assert Scan.objects.get().value == "Acme-Corp"


class TestTask:
    def test_completes_without_a_github_integration(
        self, js_scan, js_orchestrator, github_path
    ):
        run_scan_task(js_scan.id)

        js_scan.refresh_from_db()
        assert js_scan.status == Scan.ScanStatus.COMPLETED
        assert js_scan.completed_at is not None
        assert github_path == []

    def test_orchestrator_gets_the_scan_a_collector_and_trufflehog(
        self, js_scan, js_orchestrator, github_path
    ):
        from core.clients.js_bundle_client import JsBundleCollector
        from core.clients.trufflehog_client import TruffleHogClient

        run_scan_task(js_scan.id)

        (instance,) = js_orchestrator.instances
        assert instance.scan.id == js_scan.id
        assert isinstance(instance.collector, JsBundleCollector)
        assert isinstance(instance.trufflehog_client, TruffleHogClient)

    def test_github_integration_of_the_owner_is_left_alone(
        self, js_scan, js_orchestrator, github_path, connected_github_integration
    ):
        before = connected_github_integration.last_validated_at

        run_scan_task(js_scan.id)

        connected_github_integration.refresh_from_db()
        assert connected_github_integration.last_validated_at == before
        assert github_path == []

    def test_failure_marks_the_scan_failed(self, js_scan, js_orchestrator, github_path):
        js_orchestrator.error = JsCollectError("could not fetch https://app.example.com/")

        # Same as a GitHub scan: marked failed, then the error goes to Celery.
        with pytest.raises(JsCollectError):
            run_scan_task(js_scan.id)

        js_scan.refresh_from_db()
        assert js_scan.status == Scan.ScanStatus.FAILED
        assert js_scan.completed_at is None
        assert github_path == []

    def test_github_scan_does_not_use_the_js_orchestrator(
        self, scan, connected_github_integration, js_orchestrator, monkeypatch
    ):
        monkeypatch.setattr(
            "scans.tasks.validate_github_integration", lambda token: (True, "")
        )
        ran = []

        class GitHubRecorder:
            def __init__(self, scan, github_client, trufflehog_client):
                pass

            def run(self):
                ran.append(True)

        monkeypatch.setattr("scans.tasks.ScanOrchestrator", GitHubRecorder)

        run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert ran == [True]
        assert js_orchestrator.instances == []

    def test_whole_path_from_task_to_saved_finding(
        self, js_scan, github_path, monkeypatch, tmp_path
    ):
        """Real orchestrator, with only the download and the binary replaced."""

        def collect(self, hostname, dest_dir):
            path = f"{dest_dir}/0001.js"
            with open(path, "w") as handle:
                handle.write("x")
            return JsCollection(
                origin=f"https://{hostname}",
                files=[CollectedFile(f"https://{hostname}/main.js", path, "script")],
                discovered=2,
                skipped=1,
            )

        def scan_directory(self, path, only_verified=True):
            return [
                {
                    "file": f"{path}/0001.js",
                    "line": 4,
                    "type": "AWS",
                    "description": "AWS access key",
                    "value": "AKIAEXAMPLEEXAMPLE00",
                }
            ]

        monkeypatch.setattr(
            "core.clients.js_bundle_client.JsBundleCollector.collect", collect
        )
        monkeypatch.setattr(
            "core.clients.trufflehog_client.TruffleHogClient.scan_directory",
            scan_directory,
        )

        run_scan_task(js_scan.id)

        js_scan.refresh_from_db()
        finding = Finding.objects.get()
        assert js_scan.status == Scan.ScanStatus.COMPLETED
        assert js_scan.total_findings == 1
        assert js_scan.total_repositories == 2
        assert finding.repository == f"https://{HOST}"
        assert finding.file == f"https://{HOST}/main.js"


class TestDomainScan:
    """The `js_domain` type: same rules at the API, its own orchestrator in the worker."""

    @pytest.fixture
    def domain_orchestrator(self, monkeypatch):
        class Recorder:
            instances = []
            error = None

            def __init__(self, scan, subfinder_client, collector, trufflehog_client):
                self.scan = scan
                self.subfinder_client = subfinder_client
                self.collector = collector
                Recorder.instances.append(self)

            def run(self):
                if Recorder.error:
                    raise Recorder.error

        monkeypatch.setattr("scans.tasks.JsDomainScanOrchestrator", Recorder)
        return Recorder

    def test_is_created_without_a_github_integration(self, auth_client, queue):
        response = auth_client.post(
            "/scans/", {"type": "js_domain", "value": " Example.COM. "}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.type == Scan.ScanTypes.JS_DOMAIN
        assert scan.value == "example.com"
        queue.assert_called_once_with(scan.id)

    @pytest.mark.parametrize(
        "value", ["acme", "localhost", "10.0.0.1", "https://example.com", "example.com/x"]
    )
    def test_anything_but_a_public_hostname_is_rejected(self, auth_client, queue, value):
        response = auth_client.post(
            "/scans/", {"type": "js_domain", "value": value}, format="json"
        )

        assert response.status_code == 400
        assert "must be a hostname" in str(response.json())
        queue.assert_not_called()

    def test_same_host_can_have_a_site_scan_and_a_domain_scan(
        self, auth_client, user, make_scan, queue
    ):
        make_scan(user, type="js_bundles", value="example.com")

        response = auth_client.post(
            "/scans/", {"type": "js_domain", "value": "example.com"}, format="json"
        )

        assert response.status_code == 201

    def test_worker_uses_the_domain_orchestrator_only(
        self, user, make_scan, domain_orchestrator, js_orchestrator, github_path
    ):
        from core.clients.js_bundle_client import JsBundleCollector
        from core.clients.subfinder_client import SubfinderClient

        scan = make_scan(user, type=Scan.ScanTypes.JS_DOMAIN, value="example.com")

        run_scan_task(scan.id)

        scan.refresh_from_db()
        (instance,) = domain_orchestrator.instances
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert scan.completed_at is not None
        assert isinstance(instance.subfinder_client, SubfinderClient)
        assert isinstance(instance.collector, JsBundleCollector)
        assert instance.collector.http.timeout == 8
        assert js_orchestrator.instances == []
        assert github_path == []

    def test_site_scan_does_not_use_the_domain_orchestrator(
        self, js_scan, domain_orchestrator, js_orchestrator, github_path
    ):
        run_scan_task(js_scan.id)

        assert len(js_orchestrator.instances) == 1
        assert domain_orchestrator.instances == []

    def test_failure_marks_the_scan_failed(
        self, user, make_scan, domain_orchestrator, github_path
    ):
        from core.clients.subfinder_client import SubfinderError

        scan = make_scan(user, type=Scan.ScanTypes.JS_DOMAIN, value="example.com")
        domain_orchestrator.error = SubfinderError("subfinder is not installed")

        with pytest.raises(SubfinderError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
