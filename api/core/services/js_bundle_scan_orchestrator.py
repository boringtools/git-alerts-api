import os
import tempfile
from logging import getLogger

from core.models import SystemSettings
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

logger = getLogger(__name__)


class JsBundleScanOrchestrator:
    """Runs a `js_bundles` scan: collect a site's JavaScript, scan it for secrets

    Kept apart from ScanOrchestrator on purpose. That class is built around
    GitHub repositories (a token, a repository list, the skip window); none of
    it applies to a website, and sharing the code would put the GitHub flow at
    risk every time this one changes.

    How the Scan counters are used for this scan type:
    - total_repositories: the page plus the script URLs found on it
    - ignored_repositories: scripts not fetched (other domains, or over the cap)
    - scanned_repositories: the page and scripts that were downloaded
    """

    def __init__(self, scan: Scan, collector, trufflehog_client):
        self.scan = scan
        self.collector = collector
        self.trufflehog_client = trufflehog_client
        self.verified_only = SystemSettings.get_settings().verified_only

    def run(self):
        """Main orchestrator entry point"""
        logger.info(
            f"event=js_scan_orchestrator_started scan_id={self.scan.id} target={self.scan.value}"
        )
        try:
            self.handle_scan()
            logger.info(f"event=js_scan_orchestrator_completed scan_id={self.scan.id}")
        except Exception as e:
            logger.error(
                f"event=js_scan_orchestrator_failed scan_id={self.scan.id} error={e}",
                exc_info=True,
            )
            raise

    def handle_scan(self):
        """Collect into a temporary directory, scan it, save the findings"""
        # The directory and everything downloaded into it is removed on exit,
        # also when the scan fails.
        with tempfile.TemporaryDirectory(prefix="gitalerts-js-") as workdir:
            collection = self.collector.collect(self.scan.value, workdir)

            self.scan.total_repositories = collection.discovered
            self.scan.ignored_repositories = collection.skipped
            self.scan.scanned_repositories = sum(
                1 for item in collection.files if item.kind != "sourcemap"
            )
            self.scan.save()

            # A failed TruffleHog run raises, which fails the scan. Reporting it
            # as "no findings" would mark an unscanned site as clean.
            findings = self.trufflehog_client.scan_directory(
                path=workdir, only_verified=self.verified_only
            )

            self.save_findings(collection, findings)

    def save_findings(self, collection, findings: list[dict], seen: set = None):
        """Save the findings, once per secret

        `seen` holds the secrets already saved. A scan over several sites passes
        the same set each time, so a secret is saved once for the whole scan.
        """
        url_by_name = {
            os.path.basename(item.path): item.url for item in collection.files
        }
        ignored_types = set(IgnoreFindingType.objects.values_list("type", flat=True))

        # The same secret is usually in a script and again in its source map,
        # and often in several chunks. Sorting by file name puts the page first
        # and each script before its map, so the most direct location is kept.
        seen = set() if seen is None else seen
        for finding in sorted(findings, key=lambda item: item.get("file") or ""):
            finding_type = finding.get("type") or ""
            value = finding.get("value") or ""

            if (finding_type, value) in seen:
                continue
            seen.add((finding_type, value))

            if finding_type in ignored_types:
                logger.info(
                    f"event=js_scan_orchestrator_finding_ignored reason=type_match type={finding_type}"
                )
                self.scan.ignored_findings += 1
                self.scan.save()
                continue

            name = os.path.basename(finding.get("file") or "")
            Finding.objects.create(
                scan=self.scan,
                repository=collection.origin[:512],
                type=finding_type[:512],
                value=value,
                description=(finding.get("description") or "")[:512],
                # The URL the secret was served from. There is no committer and
                # no commit for a file taken from a website.
                file=url_by_name.get(name, name)[:512],
                line=finding.get("line"),
                email="",
                commit_hash="",
                commit_url=None,
            )
            self.scan.total_findings += 1
            self.scan.save()

        logger.info(
            f"event=js_scan_orchestrator_findings_saved scan={self.scan.id} "
            f"origin={collection.origin} findings_count={self.scan.total_findings}"
        )
