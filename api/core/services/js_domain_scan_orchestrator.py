import tempfile
from logging import getLogger

from core.clients.js_bundle_client import JsCollectError
from core.clients.safe_http import FetchError, UnsafeUrlError, resolve_public_ipv4
from core.services.js_bundle_scan_orchestrator import JsBundleScanOrchestrator
from scans.models import Scan

logger = getLogger(__name__)


class JsDomainScanOrchestrator(JsBundleScanOrchestrator):
    """Runs a `js_domain` scan: find a domain's sub-domains, scan each one's JavaScript

    The same steps as a `js_bundles` scan, repeated for the domain and every
    sub-domain subfinder knows. The whole domain is first-party here, so a
    sub-domain may redirect to a sibling or load its scripts from one.

    How the Scan counters are used for this scan type:
    - total_repositories: the domain plus the sub-domains found
    - scanned_repositories: hosts whose page was downloaded and scanned
    - ignored_repositories: hosts not scanned (no public address, no website,
      the same page as an earlier host, or over the host limit)
    """

    # Hosts scanned in one scan. The rest are counted as ignored.
    max_hosts = 200

    def __init__(self, scan: Scan, subfinder_client, collector, trufflehog_client):
        super().__init__(scan, collector, trufflehog_client)
        self.subfinder_client = subfinder_client

    def handle_scan(self):
        """Find the hosts, then collect and scan them one at a time"""
        domain = self.scan.value
        if domain.startswith("www."):
            domain = domain[4:]

        # A failed lookup raises, which fails the scan. Scanning only the
        # domain itself would look like a finished scan of all of it.
        subdomains = self.subfinder_client.enumerate(domain)

        # The domain first, then the shortest names: `app.` before `a.b.c.`.
        hosts = [domain] + sorted(
            (host for host in set(subdomains) if host != domain),
            key=lambda host: (host.count("."), host),
        )

        self.scan.total_repositories = len(hosts)
        self.scan.ignored_repositories = max(0, len(hosts) - self.max_hosts)
        self.scan.scanned_repositories = 0
        self.scan.save()

        logger.info(
            f"event=js_domain_scan_hosts scan_id={self.scan.id} domain={domain} "
            f"hosts_count={len(hosts)} limit={self.max_hosts}"
        )

        seen_urls = set()
        seen_secrets = set()

        for host in hosts[: self.max_hosts]:
            if self.scan_host(host, domain, seen_urls, seen_secrets):
                self.scan.scanned_repositories += 1
            else:
                self.scan.ignored_repositories += 1
            self.scan.save()

    def scan_host(self, host, domain, seen_urls, seen_secrets) -> bool:
        """Collect and scan one host. Returns False when there was nothing to scan."""
        # Most names in public datasets no longer exist. Checking the address
        # first avoids waiting for a connection that cannot succeed.
        try:
            resolve_public_ipv4(host)
        except (FetchError, UnsafeUrlError) as e:
            logger.info(f"event=js_domain_scan_host_skipped host={host} reason={e}")
            return False

        with tempfile.TemporaryDirectory(prefix="gitalerts-js-") as workdir:
            try:
                collection = self.collector.collect(
                    host, workdir, scope_host=domain, seen_urls=seen_urls
                )
            except JsCollectError as e:
                # One host without a website does not fail the whole domain.
                logger.info(f"event=js_domain_scan_host_skipped host={host} reason={e}")
                return False

            if collection.duplicate:
                return False

            # A failed TruffleHog run raises and fails the scan, as in a
            # single-site scan: an unscanned host is never reported clean.
            findings = self.trufflehog_client.scan_directory(
                path=workdir, only_verified=self.verified_only
            )
            self.save_findings(collection, findings, seen_secrets)

        return True
