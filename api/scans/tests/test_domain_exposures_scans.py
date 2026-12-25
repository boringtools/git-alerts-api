"""Exposure scans: creating one over the API and running it in the worker."""
from unittest import mock

import pytest
from django.utils import timezone

from assets.models import Asset
from core.clients.nuclei_client import NucleiError
from scans.models import Scan
from scans.tasks import run_scan_task

pytestmark = pytest.mark.django_db

DOMAIN = "example.com"


@pytest.fixture
def queue():
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


@pytest.fixture
def asset(user):
    return Asset.objects.create(
        user=user, domain=DOMAIN, host="app.example.com", state="live",
        last_seen=timezone.now(),
    )


@pytest.fixture
def exposure_orchestrator(monkeypatch):
    class Recorder:
        instances = []
        error = None

        def __init__(self, scan, nuclei_client):
            self.scan = scan
            self.nuclei_client = nuclei_client
            Recorder.instances.append(self)

        def run(self):
            if Recorder.error:
                raise Recorder.error

    monkeypatch.setattr("scans.tasks.ExposureScanOrchestrator", Recorder)
    return Recorder


class TestCreate:
    def test_is_created_for_a_domain_with_saved_hosts(self, auth_client, asset, queue):
        response = auth_client.post(
            "/scans/", {"type": "domain_exposures", "value": " Example.COM. "}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.type == Scan.ScanTypes.DOMAIN_EXPOSURES
        assert scan.value == DOMAIN
        queue.assert_called_once_with(scan.id)

    def test_www_form_of_the_domain_is_accepted(self, auth_client, asset, queue):
        response = auth_client.post(
            "/scans/", {"type": "domain_exposures", "value": "www.example.com"}, format="json"
        )

        assert response.status_code == 201

    def test_domain_without_saved_hosts_is_rejected(self, auth_client, queue):
        response = auth_client.post(
            "/scans/", {"type": "domain_exposures", "value": DOMAIN}, format="json"
        )

        assert response.status_code == 400
        assert "Host Discovery" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    def test_another_users_hosts_do_not_count(self, other_client, asset, queue):
        response = other_client.post(
            "/scans/", {"type": "domain_exposures", "value": DOMAIN}, format="json"
        )

        assert response.status_code == 400
        queue.assert_not_called()

    @pytest.mark.parametrize(
        "value", ["acme", "127.0.0.1", "https://example.com", "example.com/path", "example.com:8443"]
    )
    def test_anything_but_a_public_hostname_is_rejected(self, auth_client, asset, queue, value):
        response = auth_client.post(
            "/scans/", {"type": "domain_exposures", "value": value}, format="json"
        )

        assert response.status_code == 400
        assert "must be a domain" in str(response.json())
        queue.assert_not_called()


class TestWorker:
    def test_completes_with_the_exposure_orchestrator_and_no_github(
        self, user, make_scan, exposure_orchestrator, monkeypatch
    ):
        for name in ("ScanOrchestrator", "GitHubClient", "TruffleHogClient", "SubfinderClient"):
            monkeypatch.setattr(
                f"scans.tasks.{name}", mock.Mock(side_effect=AssertionError(name))
            )
        scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)

        run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.COMPLETED
        assert scan.completed_at is not None
        (instance,) = exposure_orchestrator.instances
        assert type(instance.nuclei_client).__name__ == "NucleiClient"

    def test_failure_marks_the_scan_failed(self, user, make_scan, exposure_orchestrator):
        exposure_orchestrator.error = NucleiError("nuclei exited with code 1")
        scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)

        with pytest.raises(NucleiError):
            run_scan_task(scan.id)

        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.FAILED
