"""JavaScript domain scan: which hosts are scanned and what ends up on the Scan.
subfinder, DNS, the collector and TruffleHog are replaced by fakes."""
import os

import pytest

from core.clients.js_bundle_client import CollectedFile, JsCollectError, JsCollection
from core.clients.safe_http import FetchError, UnsafeUrlError
from core.clients.subfinder_client import SubfinderError
from core.clients.trufflehog_client import TruffleHogError
from core.services.js_domain_scan_orchestrator import JsDomainScanOrchestrator
from findings.models import Finding
from scans.models import Scan

pytestmark = pytest.mark.django_db

DOMAIN = "example.com"
KEY = "AKIAEXAMPLEEXAMPLE00"


class FakeSubfinder:
    def __init__(self, hosts=None, error=None):
        self.hosts = hosts or []
        self.error = error
        self.calls = []

    def enumerate(self, domain):
        self.calls.append(domain)
        if self.error:
            raise self.error
        return list(self.hosts)


class FakeCollector:
    """Writes one script per host. `no_site` hosts fail, `same_page` hosts are duplicates."""

    def __init__(self, no_site=(), same_page=()):
        self.no_site = set(no_site)
        self.same_page = set(same_page)
        self.calls = []
        self.workdirs = []

    def collect(self, hostname, dest_dir, scope_host=None, seen_urls=None):
        self.calls.append(
            {"host": hostname, "scope_host": scope_host, "seen_urls": seen_urls}
        )
        self.workdirs.append(dest_dir)
        if hostname in self.no_site:
            raise JsCollectError(f"could not fetch https://{hostname}/")

        collection = JsCollection(origin=f"https://{hostname}", discovered=2)
        if hostname in self.same_page:
            collection.duplicate = True
            return collection

        path = os.path.join(dest_dir, "0001.js")
        with open(path, "w") as handle:
            handle.write("x")
        collection.files.append(
            CollectedFile(url=f"https://{hostname}/main.js", path=path, kind="script")
        )
        return collection

    @property
    def hosts(self):
        return [call["host"] for call in self.calls]


class FakeTruffleHog:
    """`secrets` maps a host to the secret values found in its files."""

    def __init__(self, secrets=None, error=None):
        self.secrets = secrets or {}
        self.error = error
        self.calls = []
        self.host_of = {}

    def scan_directory(self, path, only_verified=True):
        self.calls.append({"path": path, "only_verified": only_verified})
        if self.error:
            raise self.error
        host = self.host_of[path]
        return [
            {
                "file": os.path.join(path, "0001.js"),
                "line": 1,
                "type": "AWS",
                "description": "AWS access key",
                "value": value,
            }
            for value in self.secrets.get(host, [])
        ]


@pytest.fixture
def dns(monkeypatch):
    """Every host resolves, except the ones put in `dns.dead` or `dns.private`."""

    class Dns:
        dead = set()
        private = set()
        asked = []

    def resolve(host):
        Dns.asked.append(host)
        if host in Dns.dead:
            raise FetchError(f"could not resolve {host}")
        if host in Dns.private:
            raise UnsafeUrlError(f"{host} resolves to a non-public address")
        return "93.184.216.34"

    monkeypatch.setattr(
        "core.services.js_domain_scan_orchestrator.resolve_public_ipv4", resolve
    )
    return Dns


@pytest.fixture
def domain_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.JS_DOMAIN, value=DOMAIN)


def run(scan, subfinder=None, collector=None, trufflehog=None, max_hosts=None):
    subfinder = subfinder or FakeSubfinder()
    collector = collector or FakeCollector()
    trufflehog = trufflehog or FakeTruffleHog()

    # Let the fake TruffleHog know which host a directory belongs to.
    real_collect = collector.collect

    def collect(hostname, dest_dir, **kwargs):
        trufflehog.host_of[dest_dir] = hostname
        return real_collect(hostname, dest_dir, **kwargs)

    collector.collect = collect

    orchestrator = JsDomainScanOrchestrator(scan, subfinder, collector, trufflehog)
    if max_hosts is not None:
        orchestrator.max_hosts = max_hosts
    orchestrator.run()
    scan.refresh_from_db()
    return subfinder, collector, trufflehog


class TestHosts:
    def test_scans_the_domain_and_every_subdomain(self, domain_scan, dns):
        subfinder = FakeSubfinder(["b.example.com", "a.example.com"])

        _, collector, trufflehog = run(domain_scan, subfinder)

        assert subfinder.calls == [DOMAIN]
        assert collector.hosts == [DOMAIN, "a.example.com", "b.example.com"]
        assert len(trufflehog.calls) == 3
        assert domain_scan.total_repositories == 3
        assert domain_scan.scanned_repositories == 3
        assert domain_scan.ignored_repositories == 0

    def test_domain_alone_is_scanned_when_no_subdomain_is_known(self, domain_scan, dns):
        _, collector, _ = run(domain_scan)

        assert collector.hosts == [DOMAIN]
        assert domain_scan.total_repositories == 1
        assert domain_scan.scanned_repositories == 1

    def test_shorter_names_go_first_and_repeats_are_dropped(self, domain_scan, dns):
        subfinder = FakeSubfinder(
            ["x.y.example.com", "b.example.com", DOMAIN, "b.example.com", "a.example.com"]
        )

        _, collector, _ = run(domain_scan, subfinder)

        assert collector.hosts == [
            DOMAIN, "a.example.com", "b.example.com", "x.y.example.com",
        ]

    def test_www_target_is_scanned_as_its_domain(self, user, make_scan, dns):
        scan = make_scan(user, type=Scan.ScanTypes.JS_DOMAIN, value="www.example.com")
        subfinder = FakeSubfinder(["www.example.com"])

        _, collector, _ = run(scan, subfinder)

        assert subfinder.calls == [DOMAIN]
        assert collector.hosts == [DOMAIN, "www.example.com"]

    def test_every_host_is_collected_with_the_domain_as_scope(self, domain_scan, dns):
        _, collector, _ = run(domain_scan, FakeSubfinder(["a.example.com"]))

        assert [call["scope_host"] for call in collector.calls] == [DOMAIN, DOMAIN]

    def test_hosts_share_one_set_of_collected_urls(self, domain_scan, dns):
        _, collector, _ = run(domain_scan, FakeSubfinder(["a.example.com"]))

        first, second = (call["seen_urls"] for call in collector.calls)
        assert isinstance(first, set)
        assert first is second

    def test_hosts_over_the_limit_are_counted_as_ignored(self, domain_scan, dns):
        subfinder = FakeSubfinder([f"h{i}.example.com" for i in range(5)])

        _, collector, _ = run(domain_scan, subfinder, max_hosts=2)

        assert collector.hosts == [DOMAIN, "h0.example.com"]
        assert domain_scan.total_repositories == 6
        assert domain_scan.scanned_repositories == 2
        assert domain_scan.ignored_repositories == 4

    def test_downloaded_files_are_removed_after_each_host(self, domain_scan, dns):
        _, collector, _ = run(domain_scan, FakeSubfinder(["a.example.com"]))

        assert len(set(collector.workdirs)) == 2
        for workdir in collector.workdirs:
            assert not os.path.exists(workdir)


class TestSkippedHosts:
    def test_host_that_does_not_resolve_is_ignored_without_a_request(
        self, domain_scan, dns
    ):
        dns.dead = {"old.example.com"}

        _, collector, _ = run(domain_scan, FakeSubfinder(["old.example.com"]))

        assert collector.hosts == [DOMAIN]
        assert domain_scan.scanned_repositories == 1
        assert domain_scan.ignored_repositories == 1

    def test_host_on_a_private_address_is_ignored_without_a_request(
        self, domain_scan, dns
    ):
        dns.private = {"intranet.example.com"}

        _, collector, _ = run(domain_scan, FakeSubfinder(["intranet.example.com"]))

        assert collector.hosts == [DOMAIN]
        assert domain_scan.ignored_repositories == 1

    def test_host_without_a_website_is_ignored_and_the_scan_goes_on(
        self, domain_scan, dns
    ):
        collector = FakeCollector(no_site={"api.example.com"})
        subfinder = FakeSubfinder(["api.example.com", "app.example.com"])

        _, collector, trufflehog = run(domain_scan, subfinder, collector)

        assert collector.hosts == [DOMAIN, "api.example.com", "app.example.com"]
        assert len(trufflehog.calls) == 2
        assert domain_scan.scanned_repositories == 2
        assert domain_scan.ignored_repositories == 1

    def test_host_serving_an_already_scanned_page_is_ignored(self, domain_scan, dns):
        collector = FakeCollector(same_page={"www.example.com"})

        _, _, trufflehog = run(domain_scan, FakeSubfinder(["www.example.com"]), collector)

        assert len(trufflehog.calls) == 1
        assert domain_scan.scanned_repositories == 1
        assert domain_scan.ignored_repositories == 1

    def test_even_the_domain_itself_may_have_no_website(self, domain_scan, dns):
        dns.dead = {DOMAIN}

        run(domain_scan, FakeSubfinder(["app.example.com"]))

        assert domain_scan.status != Scan.ScanStatus.FAILED
        assert domain_scan.scanned_repositories == 1
        assert domain_scan.ignored_repositories == 1


class TestFailures:
    def test_subfinder_failure_fails_the_scan_before_any_request(self, domain_scan, dns):
        collector = FakeCollector()
        subfinder = FakeSubfinder(error=SubfinderError("subfinder is not installed"))

        with pytest.raises(SubfinderError):
            JsDomainScanOrchestrator(
                domain_scan, subfinder, collector, FakeTruffleHog()
            ).run()

        assert collector.calls == []
        assert dns.asked == []

    def test_trufflehog_failure_fails_the_scan(self, domain_scan, dns):
        trufflehog = FakeTruffleHog(error=TruffleHogError("exited with code 1"))

        with pytest.raises(TruffleHogError):
            run(domain_scan, trufflehog=trufflehog)

        assert Finding.objects.count() == 0


class TestFindings:
    def test_finding_names_the_subdomain_it_was_served_from(self, domain_scan, dns):
        trufflehog = FakeTruffleHog({"app.example.com": [KEY]})

        run(domain_scan, FakeSubfinder(["app.example.com"]), trufflehog=trufflehog)

        finding = Finding.objects.get()
        assert finding.scan == domain_scan
        assert finding.repository == "https://app.example.com"
        assert finding.file == "https://app.example.com/main.js"
        assert finding.email == ""
        assert domain_scan.total_findings == 1

    def test_same_secret_on_several_hosts_is_saved_once(self, domain_scan, dns):
        trufflehog = FakeTruffleHog(
            {DOMAIN: [KEY], "a.example.com": [KEY], "b.example.com": [KEY, "other-secret"]}
        )

        run(
            domain_scan,
            FakeSubfinder(["a.example.com", "b.example.com"]),
            trufflehog=trufflehog,
        )

        assert sorted(f.value for f in Finding.objects.all()) == sorted([KEY, "other-secret"])
        assert Finding.objects.get(value=KEY).repository == f"https://{DOMAIN}"
        assert domain_scan.total_findings == 2
