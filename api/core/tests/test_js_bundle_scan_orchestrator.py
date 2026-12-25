"""JavaScript bundle scan: what ends up on the Scan and in the findings table.
The collector and TruffleHog are replaced by fakes; nothing is downloaded and
the real binary never runs."""
import os

import pytest

from core.clients.js_bundle_client import CollectedFile, JsCollectError, JsCollection
from core.clients.trufflehog_client import TruffleHogError
from core.models import RepoScanHistory, SystemSettings
from core.services.js_bundle_scan_orchestrator import JsBundleScanOrchestrator
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

pytestmark = pytest.mark.django_db

HOST = "app.example.com"
ORIGIN = f"https://{HOST}"
KEY = "AKIAEXAMPLEEXAMPLE00"


class FakeCollector:
    """Writes the given files into the work directory, like the real collector."""

    def __init__(self, files=None, discovered=None, skipped=0, error=None):
        self.files = (
            files
            if files is not None
            else [
                ("0000.html", f"{ORIGIN}/", "page"),
                ("0001.js", f"{ORIGIN}/assets/main.js", "script"),
                ("0001.js.map", f"{ORIGIN}/assets/main.js.map", "sourcemap"),
            ]
        )
        self.discovered = discovered if discovered is not None else len(self.files)
        self.skipped = skipped
        self.error = error
        self.calls = []

    def collect(self, hostname, dest_dir):
        self.calls.append((hostname, dest_dir))
        if self.error:
            raise self.error

        collection = JsCollection(
            origin=ORIGIN, discovered=self.discovered, skipped=self.skipped
        )
        for name, url, kind in self.files:
            path = os.path.join(dest_dir, name)
            with open(path, "w") as handle:
                handle.write("x")
            collection.files.append(CollectedFile(url=url, path=path, kind=kind))
        return collection

    @property
    def workdir(self):
        return self.calls[0][1]


class FakeTruffleHog:
    """Returns findings for files by name; the path is built from the scanned directory."""

    def __init__(self, findings=None, error=None):
        self.findings = findings or []
        self.error = error
        self.calls = []

    def scan_directory(self, path, only_verified=True):
        self.calls.append({"path": path, "only_verified": only_verified})
        self.existed_during_scan = sorted(os.listdir(path))
        if self.error:
            raise self.error

        results = []
        for finding in self.findings:
            finding = dict(finding)
            if finding.get("file"):
                finding["file"] = os.path.join(path, finding["file"])
            results.append(finding)
        return results


def found(file="0001.js", **overrides):
    data = {
        "file": file,
        "line": 7,
        "type": "AWS",
        "description": "AWS access key",
        "value": KEY,
    }
    data.update(overrides)
    return data


@pytest.fixture
def js_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.JS_BUNDLES, value=HOST)


def run(scan, collector=None, trufflehog=None):
    collector = collector or FakeCollector()
    trufflehog = trufflehog or FakeTruffleHog()
    JsBundleScanOrchestrator(scan, collector, trufflehog).run()
    scan.refresh_from_db()
    return collector, trufflehog


class TestRun:
    def test_collects_the_scan_value_then_scans_the_same_directory(self, js_scan):
        collector, trufflehog = run(js_scan)

        assert collector.calls[0][0] == HOST
        assert trufflehog.calls[0]["path"] == collector.workdir
        assert trufflehog.existed_during_scan == ["0000.html", "0001.js", "0001.js.map"]

    def test_counters_describe_what_was_found_and_downloaded(self, js_scan):
        run(js_scan, FakeCollector(discovered=9, skipped=4))

        assert js_scan.total_repositories == 9
        assert js_scan.ignored_repositories == 4
        # The page and one script. The source map is not counted on its own.
        assert js_scan.scanned_repositories == 2
        assert js_scan.total_findings == 0

    def test_downloaded_files_are_removed_after_the_scan(self, js_scan):
        collector, _ = run(js_scan)

        assert not os.path.exists(collector.workdir)

    def test_verified_only_is_the_default(self, js_scan):
        _, trufflehog = run(js_scan)

        assert trufflehog.calls[0]["only_verified"] is True

    def test_verified_only_setting_reaches_trufflehog(self, js_scan):
        settings = SystemSettings.get_settings()
        settings.verified_only = False
        settings.save()

        _, trufflehog = run(js_scan)

        assert trufflehog.calls[0]["only_verified"] is False

    def test_no_repository_scan_history_is_written(self, js_scan):
        run(js_scan, trufflehog=FakeTruffleHog([found()]))

        assert RepoScanHistory.objects.count() == 0


class TestFailures:
    def test_collection_failure_is_raised_and_trufflehog_does_not_run(self, js_scan):
        collector = FakeCollector(error=JsCollectError("could not fetch"))
        trufflehog = FakeTruffleHog()

        with pytest.raises(JsCollectError):
            JsBundleScanOrchestrator(js_scan, collector, trufflehog).run()

        assert trufflehog.calls == []
        assert Finding.objects.count() == 0
        assert not os.path.exists(collector.workdir)

    def test_trufflehog_failure_is_raised_not_reported_as_clean(self, js_scan):
        collector = FakeCollector()
        trufflehog = FakeTruffleHog(error=TruffleHogError("exited with code 1"))

        with pytest.raises(TruffleHogError):
            JsBundleScanOrchestrator(js_scan, collector, trufflehog).run()

        assert Finding.objects.count() == 0
        assert not os.path.exists(collector.workdir)


class TestFindings:
    def test_finding_points_at_the_url_the_secret_was_served_from(self, js_scan):
        run(js_scan, trufflehog=FakeTruffleHog([found()]))

        finding = Finding.objects.get()
        assert finding.scan == js_scan
        assert finding.repository == ORIGIN
        assert finding.file == f"{ORIGIN}/assets/main.js"
        assert finding.line == 7
        assert finding.type == "AWS"
        assert finding.value == KEY
        assert finding.description == "AWS access key"
        assert finding.email == ""
        assert finding.commit_hash == ""
        assert finding.commit_url is None
        assert js_scan.total_findings == 1

    def test_same_secret_in_script_and_map_is_saved_once_at_the_script(self, js_scan):
        trufflehog = FakeTruffleHog([found("0001.js.map"), found("0001.js")])

        run(js_scan, trufflehog=trufflehog)

        assert Finding.objects.get().file == f"{ORIGIN}/assets/main.js"
        assert js_scan.total_findings == 1

    def test_different_secrets_are_each_saved(self, js_scan):
        trufflehog = FakeTruffleHog(
            [
                found("0000.html", value="AKIAEXAMPLEEXAMPLE01"),
                found("0001.js", value="AKIAEXAMPLEEXAMPLE02"),
                found("0001.js", type="Stripe", value="AKIAEXAMPLEEXAMPLE02"),
            ]
        )

        run(js_scan, trufflehog=trufflehog)

        assert Finding.objects.count() == 3
        assert js_scan.total_findings == 3

    def test_ignored_types_are_counted_and_not_saved(self, js_scan):
        IgnoreFindingType.objects.create(type="AWS")
        trufflehog = FakeTruffleHog(
            [found(), found(type="Stripe", value="sk_live_example")]
        )

        run(js_scan, trufflehog=trufflehog)

        assert [f.type for f in Finding.objects.all()] == ["Stripe"]
        assert js_scan.ignored_findings == 1
        assert js_scan.total_findings == 1

    def test_finding_in_an_unknown_file_keeps_the_file_name(self, js_scan):
        run(js_scan, trufflehog=FakeTruffleHog([found("9999.js")]))

        assert Finding.objects.get().file == "9999.js"

    def test_finding_with_missing_fields_is_still_saved(self, js_scan):
        trufflehog = FakeTruffleHog(
            [{"file": None, "line": None, "type": None, "description": None, "value": None}]
        )

        run(js_scan, trufflehog=trufflehog)

        finding = Finding.objects.get()
        assert finding.file == ""
        assert finding.type == ""
        assert finding.value == ""
        assert finding.line is None

    def test_long_values_are_cut_to_the_column_size(self, js_scan):
        long_url = f"{ORIGIN}/assets/" + "a" * 600 + ".js"
        collector = FakeCollector([("0001.js", long_url, "script")])
        trufflehog = FakeTruffleHog([found(description="d" * 600, type="t" * 600)])

        run(js_scan, collector, trufflehog)

        finding = Finding.objects.get()
        assert len(finding.file) == 512
        assert len(finding.description) == 512
        assert len(finding.type) == 512

    def test_findings_belong_to_this_scan_only(self, js_scan, user, make_scan):
        other = make_scan(user, type=Scan.ScanTypes.ORG_REPOS, value="acme")

        run(js_scan, trufflehog=FakeTruffleHog([found()]))

        other.refresh_from_db()
        assert other.total_findings == 0
        assert Finding.objects.filter(scan=other).count() == 0
