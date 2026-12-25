"""Exposure scan: which hosts go to nuclei and what is saved as findings.
nuclei is replaced by a fake."""
import pytest
from django.utils import timezone

from assets.models import Asset
from core.clients.nuclei_client import NucleiError
from core.services.exposure_scan_orchestrator import (
    ExposureScanError,
    ExposureScanOrchestrator,
)
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

pytestmark = pytest.mark.django_db

DOMAIN = "example.com"


class FakeNuclei:
    """Returns `http_results` for the pass with URLs and `dns_results` for the other."""

    def __init__(self, http_results=None, dns_results=None, error=None):
        self.http_results = http_results or []
        self.dns_results = dns_results or []
        self.error = error
        self.calls = []

    def run(self, targets, templates, severities=None, probe_bare_hosts=True):
        self.calls.append(
            {
                "targets": list(targets),
                "templates": list(templates),
                "severities": severities,
                "probe_bare_hosts": probe_bare_hosts,
            }
        )
        if self.error:
            raise self.error
        return list(self.http_results if probe_bare_hosts else self.dns_results)


class FakeDns:
    """`status` maps a host to its address status. Hosts not listed resolve."""

    def __init__(self, status=None, chains=None):
        self.status = status or {}
        self.chains = chains
        self.calls = []

    def cname_chain(self, host):
        self.calls.append(("cname", host))
        if self.chains is not None:
            return list(self.chains.get(host, []))
        asset = Asset.objects.filter(host=host).first()
        return [name for name in (asset.cname.split(", ") if asset else []) if name]

    def address_status(self, host):
        self.calls.append(("address", host))
        return self.status.get(host, "resolves")


def match(host, template="git-config", severity="medium", **extra):
    result = {
        "template-id": template,
        "info": {"name": f"Name of {template}", "severity": severity},
        "host": host,
        "matched-at": f"https://{host}/.git/config",
        "type": "http",
    }
    result.update(extra)
    return result


@pytest.fixture
def exposure_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)


@pytest.fixture
def make_asset(db):
    def _make(owner, host, state="live", cname="", domain=DOMAIN):
        return Asset.objects.create(
            user=owner, domain=domain, host=host, state=state, cname=cname,
            last_seen=timezone.now(),
        )

    return _make


@pytest.fixture
def inventory(user, make_asset):
    make_asset(user, "app.example.com")
    make_asset(user, "api.example.com", cname="api.cdn.net")
    make_asset(user, "old.example.com", state="unresolved", cname="gone.herokuapp.com")
    make_asset(user, "dead.example.com", state="unresolved")
    make_asset(user, "vpn.example.com", state="internal")
    make_asset(user, "db.example.com", state="unreachable")


def run(scan, nuclei, dns=None, **overrides):
    # No test asks real DNS: without a fake of its own, every host resolves.
    orchestrator = ExposureScanOrchestrator(
        scan=scan, nuclei_client=nuclei, dns=dns or FakeDns()
    )
    for name, value in overrides.items():
        setattr(orchestrator, name, value)
    orchestrator.run()
    scan.refresh_from_db()


class TestTargets:
    def test_live_hosts_get_http_templates_and_aliased_hosts_get_dns_templates(
        self, exposure_scan, inventory
    ):
        nuclei = FakeNuclei()

        run(exposure_scan, nuclei)

        http_call, dns_call = nuclei.calls
        assert http_call["targets"] == ["https://api.example.com", "https://app.example.com"]
        assert http_call["templates"] == list(ExposureScanOrchestrator.http_templates)
        assert http_call["severities"] == ["low", "medium", "high", "critical"]
        assert http_call["probe_bare_hosts"] is True
        assert dns_call["targets"] == ["api.example.com", "old.example.com"]
        assert dns_call["templates"] == list(ExposureScanOrchestrator.dns_templates)
        assert dns_call["probe_bare_hosts"] is False

    def test_hosts_that_do_not_answer_never_get_http_requests(self, exposure_scan, inventory):
        nuclei = FakeNuclei()

        run(exposure_scan, nuclei)

        http_targets = " ".join(nuclei.calls[0]["targets"])
        for host in ("old.", "dead.", "vpn.", "db."):
            assert host not in http_targets

    def test_counters(self, exposure_scan, inventory):
        run(exposure_scan, FakeNuclei())

        assert exposure_scan.total_repositories == 6
        assert exposure_scan.scanned_repositories == 3
        assert exposure_scan.ignored_repositories == 3

    def test_only_the_users_own_hosts_of_that_domain_are_used(
        self, exposure_scan, user, other_user, make_asset
    ):
        make_asset(user, "app.example.com")
        make_asset(user, "app.example.org", domain="example.org")
        make_asset(other_user, "secret.example.com")
        nuclei = FakeNuclei()

        run(exposure_scan, nuclei)

        assert [call["targets"] for call in nuclei.calls] == [["https://app.example.com"]]

    def test_host_limit(self, exposure_scan, user, make_asset):
        for index in range(5):
            make_asset(user, f"h{index}.example.com")
        nuclei = FakeNuclei()

        run(exposure_scan, nuclei, max_hosts=2)

        assert nuclei.calls[0]["targets"] == ["https://h0.example.com", "https://h1.example.com"]
        assert exposure_scan.scanned_repositories == 2
        assert exposure_scan.ignored_repositories == 3

    def test_www_prefix_is_dropped(self, user, make_scan, make_asset):
        make_asset(user, "app.example.com")
        scan = make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value="www.example.com")
        nuclei = FakeNuclei()

        run(scan, nuclei)

        assert nuclei.calls[0]["targets"] == ["https://app.example.com"]

    def test_domain_without_assets_fails_and_does_not_run_nuclei(self, exposure_scan):
        nuclei = FakeNuclei()

        with pytest.raises(ExposureScanError, match="Host Discovery"):
            run(exposure_scan, nuclei)

        assert nuclei.calls == []

    def test_failed_nuclei_run_fails_the_scan(self, exposure_scan, inventory):
        with pytest.raises(NucleiError):
            run(exposure_scan, FakeNuclei(error=NucleiError("nuclei exited with code 1")))

        assert Finding.objects.count() == 0


class TestFindings:
    def test_match_is_saved_as_an_exposure(self, exposure_scan, inventory):
        nuclei = FakeNuclei(http_results=[match("app.example.com", severity="high")])

        run(exposure_scan, nuclei)

        finding = Finding.objects.get()
        assert finding.scan == exposure_scan
        assert finding.kind == "exposure"
        assert finding.severity == "high"
        assert finding.type == "git-config"
        assert finding.repository == "https://app.example.com"
        assert finding.file == "https://app.example.com/.git/config"
        assert finding.description == "Name of git-config"
        assert finding.email == ""
        assert finding.commit_hash == ""
        assert finding.validated is False
        assert exposure_scan.total_findings == 1

    def test_value_prefers_extracted_results_then_matcher_name(self, exposure_scan, inventory):
        nuclei = FakeNuclei(
            http_results=[
                match("app.example.com", template="a", **{"extracted-results": ["x", "y"]}),
                match("app.example.com", template="b", **{"matcher-name": "aws-bucket"}),
                match("app.example.com", template="c"),
            ]
        )

        run(exposure_scan, nuclei)

        values = dict(Finding.objects.values_list("type", "value"))
        assert values == {
            "a": "x; y",
            "b": "aws-bucket",
            "c": "https://app.example.com/.git/config",
        }

    def test_dns_match_on_a_dead_host_is_saved(self, exposure_scan, inventory):
        nuclei = FakeNuclei(
            dns_results=[
                match("old.example.com", template="detect-dangling-cname", severity="info",
                      **{"matched-at": "old.example.com", "type": "dns"})
            ]
        )

        run(exposure_scan, nuclei)

        finding = Finding.objects.get()
        assert finding.repository == "https://old.example.com"
        assert finding.type == "detect-dangling-cname"
        assert finding.severity == "info"

    @pytest.mark.parametrize("host", ["APP.example.com", "app.example.com:443", "https://app.example.com/x"])
    def test_host_is_normalised(self, exposure_scan, inventory, host):
        run(exposure_scan, FakeNuclei(http_results=[match(host)]))

        assert Finding.objects.get().repository == "https://app.example.com"

    @pytest.mark.parametrize(
        "result",
        [
            match("evil.example.net"),
            match("dead.example.com"),
            match(""),
            {"host": "app.example.com"},
            {"template-id": "git-config"},
        ],
    )
    def test_result_for_a_host_that_was_not_a_target_is_dropped(
        self, exposure_scan, inventory, result
    ):
        run(exposure_scan, FakeNuclei(http_results=[result]))

        assert Finding.objects.count() == 0
        assert exposure_scan.total_findings == 0

    def test_same_match_twice_in_a_run_is_saved_once(self, exposure_scan, inventory):
        nuclei = FakeNuclei(
            http_results=[match("app.example.com"), match("app.example.com")],
        )

        run(exposure_scan, nuclei)

        assert Finding.objects.count() == 1

    def test_same_template_on_two_hosts_is_two_findings(self, exposure_scan, inventory):
        nuclei = FakeNuclei(http_results=[match("app.example.com"), match("api.example.com")])

        run(exposure_scan, nuclei)

        assert Finding.objects.count() == 2

    def test_rescan_does_not_duplicate_an_existing_finding(
        self, exposure_scan, inventory, user, make_scan
    ):
        run(exposure_scan, FakeNuclei(http_results=[match("app.example.com")]))

        second = make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)
        run(
            second,
            FakeNuclei(http_results=[match("app.example.com"), match("api.example.com")]),
        )

        assert Finding.objects.count() == 2
        assert second.total_findings == 1
        assert second.ignored_findings == 1

    def test_another_users_finding_does_not_hide_a_match(
        self, exposure_scan, inventory, other_user, make_scan, make_asset
    ):
        make_asset(other_user, "app.example.com")
        other_scan = make_scan(other_user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)
        run(other_scan, FakeNuclei(http_results=[match("app.example.com")]))

        run(exposure_scan, FakeNuclei(http_results=[match("app.example.com")]))

        assert Finding.objects.filter(scan=exposure_scan).count() == 1

    def test_ignored_template_is_counted_and_not_saved(self, exposure_scan, inventory):
        IgnoreFindingType.objects.create(type="git-config")

        run(exposure_scan, FakeNuclei(http_results=[match("app.example.com")]))

        assert Finding.objects.count() == 0
        assert exposure_scan.ignored_findings == 1

    def test_unknown_severity_is_kept_as_info(self, exposure_scan, inventory):
        run(exposure_scan, FakeNuclei(http_results=[match("app.example.com", severity="unknown")]))

        assert Finding.objects.get().severity == "info"

    def test_untrusted_text_is_cleaned_and_cut(self, exposure_scan, inventory):
        result = match(
            "app.example.com",
            template="t\x00id",
            **{
                "matched-at": "https://app.example.com/\x1b[31m" + "a" * 2000,
                "extracted-results": ["line1\nline2", "b" * 5000],
            },
        )
        result["info"]["name"] = "n" * 2000

        run(exposure_scan, FakeNuclei(http_results=[result]))

        finding = Finding.objects.get()
        assert finding.type == "t id"
        assert len(finding.file) == 512
        assert "\x1b" not in finding.file
        assert finding.value.startswith("line1 line2; bbb")
        assert len(finding.value) == 2000
        assert len(finding.description) == 512

    def test_result_with_odd_field_types_does_not_fail_the_scan(self, exposure_scan, inventory):
        result = match("app.example.com")
        result["info"] = "not a dict"
        result["extracted-results"] = "not a list"
        result["matcher-name"] = 7

        run(exposure_scan, FakeNuclei(http_results=[result]))

        finding = Finding.objects.get()
        assert finding.severity == "info"
        assert finding.value == "7"


class TestDanglingCname:
    def test_alias_for_a_name_that_does_not_exist_is_a_medium_finding(
        self, exposure_scan, inventory
    ):
        dns = FakeDns(status={"old.example.com": "nxdomain"})

        run(exposure_scan, FakeNuclei(), dns=dns)

        finding = Finding.objects.get()
        assert finding.kind == "exposure"
        assert finding.type == "dangling-cname"
        assert finding.severity == "medium"
        assert finding.repository == "https://old.example.com"
        assert finding.file == "old.example.com"
        assert finding.value == "gone.herokuapp.com"
        assert "does not exist" in finding.description
        assert exposure_scan.total_findings == 1

    def test_alias_for_a_name_without_an_address_is_a_low_finding(
        self, exposure_scan, inventory
    ):
        """The removed CloudFront distribution case, which nuclei does not report."""
        dns = FakeDns(status={"old.example.com": "nodata"})

        run(exposure_scan, FakeNuclei(), dns=dns)

        finding = Finding.objects.get()
        assert finding.severity == "low"
        assert "no address" in finding.description

    def test_whole_alias_chain_is_the_value(self, exposure_scan, inventory):
        dns = FakeDns(
            status={"old.example.com": "nxdomain"},
            chains={"old.example.com": ["x.cdn.net", "gone.elb.amazonaws.com"]},
        )

        run(exposure_scan, FakeNuclei(), dns=dns)

        assert Finding.objects.get().value == "x.cdn.net; gone.elb.amazonaws.com"

    @pytest.mark.parametrize("status", ["resolves", "unknown"])
    def test_host_that_resolves_again_or_a_failed_lookup_is_not_a_finding(
        self, exposure_scan, inventory, status
    ):
        run(exposure_scan, FakeNuclei(), dns=FakeDns(status={"old.example.com": status}))

        assert Finding.objects.count() == 0

    def test_host_whose_alias_is_gone_is_not_a_finding(self, exposure_scan, inventory):
        dns = FakeDns(status={"old.example.com": "nxdomain"}, chains={})

        run(exposure_scan, FakeNuclei(), dns=dns)

        assert Finding.objects.count() == 0
        assert ("address", "old.example.com") not in dns.calls

    def test_only_unresolved_hosts_with_a_cname_are_checked(self, exposure_scan, inventory):
        dns = FakeDns()

        run(exposure_scan, FakeNuclei(), dns=dns)

        assert dns.calls == [("cname", "old.example.com"), ("address", "old.example.com")]

    def test_is_saved_even_when_nuclei_fails(self, exposure_scan, inventory):
        dns = FakeDns(status={"old.example.com": "nxdomain"})

        with pytest.raises(NucleiError):
            run(exposure_scan, FakeNuclei(error=NucleiError("failed")), dns=dns)

        assert Finding.objects.get().type == "dangling-cname"

    def test_rescan_does_not_duplicate_it(self, exposure_scan, inventory, user, make_scan):
        dns = FakeDns(status={"old.example.com": "nxdomain"})
        run(exposure_scan, FakeNuclei(), dns=dns)

        second = make_scan(user, type=Scan.ScanTypes.DOMAIN_EXPOSURES, value=DOMAIN)
        run(second, FakeNuclei(), dns=dns)

        assert Finding.objects.count() == 1
        assert second.ignored_findings == 1

    def test_can_be_ignored_by_type(self, exposure_scan, inventory):
        IgnoreFindingType.objects.create(type="dangling-cname")

        run(exposure_scan, FakeNuclei(), dns=FakeDns(status={"old.example.com": "nxdomain"}))

        assert Finding.objects.count() == 0
        assert exposure_scan.ignored_findings == 1
