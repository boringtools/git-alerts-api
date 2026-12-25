from logging import getLogger

from core.clients.host_probe_client import clean_text
from core.clients.postman_client import workspace_url
from core.clients.trufflehog_client import TruffleHogError
from core.models import SystemSettings
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

logger = getLogger(__name__)


class PostmanScanError(Exception):
    """Raised when no workspace of the scan could be read"""


class PostmanScanOrchestrator:
    """Runs a Postman scan: pick public workspaces, scan each one for secrets

    A `postman_workspace` scan reads the one workspace named in the scan. A
    `postman_search` scan first asks Postman for the public workspaces that
    match the search term. TruffleHog then reads each workspace through the
    Postman API with the user's key.

    Workspace, collection and request names are written by the workspace
    owner. They are untrusted text: cleaned, cut to length and only stored.

    How the Scan counters are used for this scan type:
    - total_repositories: workspaces picked for the scan
    - scanned_repositories: workspaces TruffleHog read
    - ignored_repositories: workspaces that could not be read
    """

    # Workspaces scanned by one search scan. A search with more is cut here.
    max_search_workspaces = 50

    def __init__(self, scan: Scan, postman_client, trufflehog_client, token: str):
        self.scan = scan
        self.postman_client = postman_client
        self.trufflehog_client = trufflehog_client
        self.token = token
        self.verified_only = SystemSettings.get_settings().verified_only

    def run(self):
        """Main orchestrator entry point"""
        logger.info(
            f"event=postman_scan_orchestrator_started scan_id={self.scan.id} type={self.scan.type}"
        )
        try:
            self.handle_scan()
            logger.info(f"event=postman_scan_orchestrator_completed scan_id={self.scan.id}")
        except Exception as e:
            logger.error(
                f"event=postman_scan_orchestrator_failed scan_id={self.scan.id} error={e}",
                exc_info=True,
            )
            raise

    def handle_scan(self):
        if self.scan.type == Scan.ScanTypes.POSTMAN_WORKSPACE:
            workspace_ids = [self.scan.value]
        elif self.scan.type == Scan.ScanTypes.POSTMAN_SEARCH:
            workspaces = self.postman_client.search_public_workspaces(
                self.scan.value, limit=self.max_search_workspaces
            )
            workspace_ids = [workspace["id"] for workspace in workspaces]
        else:
            raise ValueError(f"Unsupported scan type: {self.scan.type}")

        self.scan.total_repositories = len(workspace_ids)
        self.scan.save()

        # The same secret is often saved in several workspaces of one team.
        # It is kept once for the whole scan.
        seen = set()
        for workspace_id in workspace_ids:
            try:
                findings = self.trufflehog_client.scan_postman_workspace(
                    workspace_id=workspace_id,
                    token=self.token,
                    only_verified=self.verified_only,
                )
            except TruffleHogError as e:
                # One unreadable workspace must not end a search scan. It is
                # counted, so the scan never shows it as scanned and clean.
                logger.warning(
                    f"event=postman_scan_workspace_failed scan_id={self.scan.id} "
                    f"workspace={workspace_id} error={e}"
                )
                self.scan.ignored_repositories += 1
                self.scan.save()
                continue

            self.scan.scanned_repositories += 1
            self.scan.save()
            self.save_findings(workspace_id, findings, seen)

        if workspace_ids and self.scan.scanned_repositories == 0:
            raise PostmanScanError(
                "No Postman workspace could be read. Check that the workspace is "
                "public and that the Postman API key is valid."
            )

    def save_findings(self, workspace_id: str, findings: list[dict], seen: set):
        """Save the findings of one workspace, once per secret"""
        ignored_types = set(IgnoreFindingType.objects.values_list("type", flat=True))
        repository = workspace_url(workspace_id)

        for finding in findings:
            finding_type = clean_text(finding.get("type") or "", 512)
            value = finding.get("value") or ""

            if not value or (finding_type, value) in seen:
                continue
            seen.add((finding_type, value))

            if finding_type in ignored_types:
                logger.info(
                    f"event=postman_scan_finding_ignored reason=type_match type={finding_type}"
                )
                self.scan.ignored_findings += 1
                self.scan.save()
                continue

            Finding.objects.create(
                scan=self.scan,
                repository=repository,
                type=finding_type,
                value=value,
                description=self.describe(finding),
                # The Postman link of the item the secret is saved in. There is
                # no committer and no commit for a Postman finding.
                file=self.item_link(finding.get("link"), repository),
                line=None,
                email="",
                commit_hash="",
                commit_url=None,
            )
            self.scan.total_findings += 1
            self.scan.save()

        logger.info(
            f"event=postman_scan_findings_saved scan={self.scan.id} "
            f"workspace={workspace_id} findings_count={self.scan.total_findings}"
        )

    @staticmethod
    def item_link(link, fallback: str) -> str:
        """The link TruffleHog reports, if it is a plain Postman link"""
        text = clean_text(link or "", 512)
        if text.startswith("https://go.postman.co/") and " " not in text:
            return text
        return fallback

    @staticmethod
    def describe(finding: dict) -> str:
        parts = [
            clean_text(finding.get("description") or "", 300),
            f"Workspace: {clean_text(finding.get('workspace_name') or '', 100)}"
            if finding.get("workspace_name")
            else "",
            f"Found in: {clean_text(finding.get('location') or '', 80)}"
            if finding.get("location")
            else "",
        ]
        return " | ".join(part for part in parts if part)[:512]
