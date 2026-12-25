"""Domain hosts scan: which hosts are probed and what is saved as assets.
subfinder and the probe are replaced by fakes."""
import pytest

from assets.models import Asset
from core.clients.host_probe_client import ProbeResult
from core.clients.subfinder_client import SubfinderError
from core.services.domain_hosts_scan_orchestrator import DomainHostsScanOrchestrator
from findings.models import Finding
from scans.models import Scan

# Probes run in a thread pool, so the tests need real commits to be visible.
pytestmark = pytest.mark.django_db

DOMAIN = "example.com"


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


class FakeProbe:
    """Every host is live unless `states` says otherwise."""

    def __init__(self, states=None, cnames=None):
        self.states = states or {}
        self.cnames = cnames or {}
        self.calls = []

    def probe(self, host):
        self.calls.append(host)
        state = self.states.get(host, "live")
        if state == "live":
            return ProbeResult(
                host=host, state="live", ip="93.184.216.34", http_status=200,
                title=f"Title of {host}", server="nginx",
            )
        if state == "unreachable":
            return ProbeResult(host=host, state=state, ip="93.184.216.34", error="TimeoutError")
        return ProbeResult(host=host, state=state, cname=self.cnames.get(host, ""))


@pytest.fixture
def hosts_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)


def run(scan, subfinder, probe, **overrides):
    orchestrator = DomainHostsScanOrchestrator(
        scan=scan, subfinder_client=subfinder, probe_client=probe
    )
    for name, value in overrides.items():
        setattr(orchestrator, name, value)
    orchestrator.run()
    scan.refresh_from_db()
    return orchestrator


class TestHosts:
    def test_domain_and_every_subdomain_are_saved(self, hosts_scan, user):
        probe = FakeProbe()

        run(hosts_scan, FakeSubfinder(["api.example.com", "app.example.com"]), probe)

        assert sorted(probe.calls) == ["api.example.com", "app.example.com", DOMAIN]
        assert list(Asset.objects.values_list("host", flat=True)) == [
            "api.example.com", "app.example.com", DOMAIN,
        ]
        asset = Asset.objects.get(host="app.example.com")
        assert asset.user == user
        assert asset.scan == hosts_scan
        assert asset.domain == DOMAIN
        assert asset.state == "live"
        assert asset.ip == "93.184.216.34"
        assert asset.http_status == 200
        assert asset.title == "Title of app.example.com"
        assert asset.server == "nginx"
        assert asset.last_probed_at is not None

    def test_www_prefix_is_dropped_from_the_target(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value="www.example.com")
        subfinder = FakeSubfinder(["www.example.com"])

        run(scan, subfinder, FakeProbe())

        assert subfinder.calls == [DOMAIN]
        assert set(Asset.objects.values_list("domain", flat=True)) == {DOMAIN}

    def test_duplicate_names_are_probed_once(self, hosts_scan):
        probe = FakeProbe()

        run(hosts_scan, FakeSubfinder(["a.example.com", "a.example.com", DOMAIN]), probe)

        assert sorted(probe.calls) == ["a.example.com", DOMAIN]

    def test_hosts_that_do_not_answer_are_saved_with_their_state(self, hosts_scan):
        probe = FakeProbe(
            {
                "old.example.com": "unresolved",
                "vpn.example.com": "internal",
                "db.example.com": "unreachable",
            }
        )

        run(
            hosts_scan,
            FakeSubfinder(["old.example.com", "vpn.example.com", "db.example.com"]),
            probe,
        )

        states = dict(Asset.objects.values_list("host", "state"))
        assert states == {
            DOMAIN: "live",
            "old.example.com": "unresolved",
            "vpn.example.com": "internal",
            "db.example.com": "unreachable",
        }
        assert Asset.objects.get(host="db.example.com").error == "TimeoutError"
        assert Asset.objects.get(host="old.example.com").ip is None

    def test_cname_of_a_dead_host_is_saved(self, hosts_scan):
        probe = FakeProbe(
            {"old.example.com": "unresolved"},
            cnames={"old.example.com": "gone-app.herokuapp.com"},
        )

        run(hosts_scan, FakeSubfinder(["old.example.com"]), probe)

        assert Asset.objects.get(host="old.example.com").cname == "gone-app.herokuapp.com"
        assert Asset.objects.get(host=DOMAIN).cname == ""

    def test_counters(self, hosts_scan):
        probe = FakeProbe({"old.example.com": "unresolved", "db.example.com": "unreachable"})

        run(
            hosts_scan,
            FakeSubfinder(["old.example.com", "db.example.com", "app.example.com"]),
            probe,
        )

        assert hosts_scan.total_repositories == 4
        assert hosts_scan.scanned_repositories == 2
        assert hosts_scan.ignored_repositories == 2
        assert hosts_scan.total_findings == 0
        assert Finding.objects.count() == 0

    def test_hosts_over_the_limit_are_saved_without_a_probe(self, hosts_scan):
        probe = FakeProbe()
        names = [f"h{index}.example.com" for index in range(5)]

        run(hosts_scan, FakeSubfinder(names), probe, max_hosts=3)

        assert sorted(probe.calls) == [DOMAIN, "h0.example.com", "h1.example.com"]
        assert Asset.objects.count() == 6
        assert Asset.objects.filter(state="unprobed").count() == 3
        assert Asset.objects.get(host="h4.example.com").last_probed_at is None
        assert hosts_scan.total_repositories == 6
        assert hosts_scan.scanned_repositories == 3
        assert hosts_scan.ignored_repositories == 3

    def test_failed_lookup_fails_the_scan_and_saves_nothing(self, hosts_scan):
        probe = FakeProbe()

        with pytest.raises(SubfinderError):
            run(hosts_scan, FakeSubfinder(error=SubfinderError("timed out")), probe)

        assert probe.calls == []
        assert Asset.objects.count() == 0


class TestRescan:
    def test_second_scan_updates_the_same_rows(self, hosts_scan, user, make_scan):
        run(hosts_scan, FakeSubfinder(["app.example.com"]), FakeProbe())
        first = Asset.objects.get(host="app.example.com")

        second_scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)
        run(
            second_scan,
            FakeSubfinder(["app.example.com"]),
            FakeProbe({"app.example.com": "unresolved"}),
        )

        assert Asset.objects.count() == 2
        again = Asset.objects.get(host="app.example.com")
        assert again.id == first.id
        assert again.first_seen == first.first_seen
        assert again.last_seen > first.last_seen
        assert again.scan == second_scan
        assert again.state == "unresolved"
        # A host that stopped answering does not keep the old page details.
        assert again.http_status is None
        assert again.title == ""
        assert again.ip is None

    def test_host_missing_from_a_later_scan_is_kept(self, hosts_scan, user, make_scan):
        run(hosts_scan, FakeSubfinder(["gone.example.com"]), FakeProbe())

        second_scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)
        run(second_scan, FakeSubfinder([]), FakeProbe())

        gone = Asset.objects.get(host="gone.example.com")
        assert gone.scan == hosts_scan
        assert gone.state == "live"

    def test_unprobed_host_keeps_an_earlier_probe_result(self, hosts_scan, user, make_scan):
        run(hosts_scan, FakeSubfinder(["z.example.com"]), FakeProbe())

        second_scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)
        run(second_scan, FakeSubfinder(["z.example.com"]), FakeProbe(), max_hosts=1)

        asset = Asset.objects.get(host="z.example.com")
        assert asset.state == "live"
        assert asset.http_status == 200
        assert asset.scan == second_scan

    def test_each_user_has_their_own_inventory(self, hosts_scan, other_user, make_scan):
        run(hosts_scan, FakeSubfinder([]), FakeProbe())

        other_scan = make_scan(other_user, type=Scan.ScanTypes.DOMAIN_HOSTS, value=DOMAIN)
        run(other_scan, FakeSubfinder([]), FakeProbe({DOMAIN: "unresolved"}))

        assert Asset.objects.filter(host=DOMAIN).count() == 2
        assert Asset.objects.get(user=hosts_scan.user, host=DOMAIN).state == "live"
        assert Asset.objects.get(user=other_user, host=DOMAIN).state == "unresolved"

    def test_deleting_the_scan_keeps_the_assets(self, hosts_scan):
        run(hosts_scan, FakeSubfinder(["app.example.com"]), FakeProbe())

        hosts_scan.delete()

        assert Asset.objects.count() == 2
        assert set(Asset.objects.values_list("scan", flat=True)) == {None}
