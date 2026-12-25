from concurrent.futures import ThreadPoolExecutor
from logging import getLogger

from django.utils import timezone

from assets.models import Asset
from core.clients.host_probe_client import LIVE
from scans.models import Scan

logger = getLogger(__name__)


class DomainHostsScanOrchestrator:
    """Runs a `domain_hosts` scan: list a domain's sub-domains, probe each, save them

    The result is the asset inventory, not findings. Every host subfinder
    knows is saved as an Asset, with what one HTTPS request to it showed.
    Hosts that do not answer are saved too: a name that still exists in DNS
    with nothing behind it is what a later takeover check starts from.

    How the Scan counters are used for this scan type:
    - total_repositories: the domain plus the sub-domains found
    - scanned_repositories: hosts that answered (state `live`)
    - ignored_repositories: hosts that did not answer, or were over the
      probe limit and saved without a probe
    """

    # Hosts probed in one scan. The rest are saved as `unprobed`.
    max_hosts = 3000

    # Probes in flight at once. Each is one DNS lookup and one request.
    workers = 10

    # The scan row is saved after this many hosts, so progress is visible.
    progress_every = 25

    def __init__(self, scan: Scan, subfinder_client, probe_client):
        self.scan = scan
        self.subfinder_client = subfinder_client
        self.probe_client = probe_client

    def run(self):
        """Main orchestrator entry point"""
        logger.info(
            f"event=domain_hosts_orchestrator_started scan_id={self.scan.id} "
            f"target={self.scan.value}"
        )
        try:
            self.handle_scan()
            logger.info(f"event=domain_hosts_orchestrator_completed scan_id={self.scan.id}")
        except Exception as e:
            logger.error(
                f"event=domain_hosts_orchestrator_failed scan_id={self.scan.id} error={e}",
                exc_info=True,
            )
            raise

    def handle_scan(self):
        """Find the hosts, probe them, save one Asset per host"""
        domain = self.scan.value
        if domain.startswith("www."):
            domain = domain[4:]

        # A failed lookup raises, which fails the scan. Saving only the domain
        # itself would look like a finished inventory of all of it.
        subdomains = self.subfinder_client.enumerate(domain)

        # The domain first, then the shortest names: `app.` before `a.b.c.`.
        hosts = [domain] + sorted(
            (host for host in set(subdomains) if host != domain),
            key=lambda host: (host.count("."), host),
        )
        to_probe = hosts[: self.max_hosts]
        unprobed = hosts[self.max_hosts :]

        self.scan.total_repositories = len(hosts)
        self.scan.scanned_repositories = 0
        self.scan.ignored_repositories = 0
        self.scan.save()

        logger.info(
            f"event=domain_hosts_scan_hosts scan_id={self.scan.id} domain={domain} "
            f"hosts_count={len(hosts)} limit={self.max_hosts}"
        )

        # The probes run in threads. Every database write stays in this thread.
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for done, result in enumerate(pool.map(self.probe_client.probe, to_probe), 1):
                self.save_probed(domain, result)
                if result.state == LIVE:
                    self.scan.scanned_repositories += 1
                else:
                    self.scan.ignored_repositories += 1
                if done % self.progress_every == 0:
                    self.scan.save()

        for host in unprobed:
            self.save_unprobed(domain, host)
            self.scan.ignored_repositories += 1

        self.scan.save()

    def save_probed(self, domain, result):
        """Create or update the host's Asset with what the probe saw"""
        now = timezone.now()
        Asset.objects.update_or_create(
            user=self.scan.user,
            host=result.host,
            defaults={
                "scan": self.scan,
                "domain": domain,
                "state": result.state,
                "ip": result.ip,
                "cname": result.cname,
                "http_status": result.http_status,
                "title": result.title,
                "server": result.server,
                "redirect_to": result.redirect_to,
                "error": result.error,
                "last_seen": now,
                "last_probed_at": now,
            },
        )

    def save_unprobed(self, domain, host):
        """Record that the host was seen. An earlier probe's result is kept."""
        now = timezone.now()
        asset, created = Asset.objects.get_or_create(
            user=self.scan.user,
            host=host,
            defaults={"scan": self.scan, "domain": domain, "last_seen": now},
        )
        if not created:
            asset.scan = self.scan
            asset.last_seen = now
            asset.save(update_fields=["scan", "last_seen"])
