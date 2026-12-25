from logging import getLogger

from assets.models import Asset
from core.clients import dns_client
from core.clients.host_probe_client import clean_text
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

logger = getLogger(__name__)


class ExposureScanError(Exception):
    """Raised when an exposure scan cannot start"""


class ExposureScanOrchestrator:
    """Runs a `domain_exposures` scan: nuclei over the saved hosts of a domain

    The hosts come from the asset inventory, so a Host Discovery scan of the
    domain has to run first.

    First a check of our own, which only asks DNS: a host that is an alias
    (CNAME) for a name that has no address is saved as `dangling-cname`. nuclei
    only reports the case where the target name does not exist at all, and
    misses a target that exists with no address, which is what a removed
    CloudFront distribution looks like.

    Then two nuclei passes are made:

    - HTTP templates (takeovers, exposed files, misconfigurations) against the
      hosts that answered the last probe;
    - DNS takeover templates against the hosts that are an alias (CNAME) for
      another name, also the ones that no longer resolve.

    Each match is saved as a Finding of kind `exposure`, once per template,
    host and matcher for the user.

    How the Scan counters are used for this scan type:
    - total_repositories: the domain's hosts in the inventory
    - scanned_repositories: hosts given to nuclei
    - ignored_repositories: hosts not given to nuclei (not live and no CNAME,
      or over the limit)
    """

    # Hosts given to each nuclei pass. The rest are counted as ignored.
    max_hosts = 200

    http_templates = ("http/takeovers", "http/exposures", "http/misconfiguration")
    # `info` templates are left out: they are mostly technology and header notes.
    http_severities = ("low", "medium", "high", "critical")

    dns_templates = (
        "dns/detect-dangling-cname.yaml",
        "dns/azure-takeover-detection.yaml",
        "dns/elasticbeanstalk-takeover.yaml",
    )

    # The type of the findings made by our own DNS check.
    DANGLING_CNAME = "dangling-cname"

    def __init__(self, scan: Scan, nuclei_client, dns=None):
        self.scan = scan
        self.nuclei_client = nuclei_client
        # Anything with `cname_chain(host)` and `address_status(host)`.
        self.dns = dns or dns_client

    def run(self):
        """Main orchestrator entry point"""
        logger.info(
            f"event=exposure_scan_orchestrator_started scan_id={self.scan.id} "
            f"target={self.scan.value}"
        )
        try:
            self.handle_scan()
            logger.info(f"event=exposure_scan_orchestrator_completed scan_id={self.scan.id}")
        except Exception as e:
            logger.error(
                f"event=exposure_scan_orchestrator_failed scan_id={self.scan.id} error={e}",
                exc_info=True,
            )
            raise

    def handle_scan(self):
        """Pick the hosts, run the two passes, save the matches"""
        domain = self.scan.value
        if domain.startswith("www."):
            domain = domain[4:]

        assets = Asset.objects.filter(user=self.scan.user, domain=domain)
        total = assets.count()
        if total == 0:
            raise ExposureScanError(
                f"no assets for {domain}. Run a Host Discovery scan of it first."
            )

        live_hosts = list(
            assets.filter(state=Asset.State.LIVE)
            .order_by("host")
            .values_list("host", flat=True)[: self.max_hosts]
        )
        aliased_hosts = list(
            assets.exclude(cname="")
            .order_by("host")
            .values_list("host", flat=True)[: self.max_hosts]
        )
        targets = set(live_hosts) | set(aliased_hosts)

        self.scan.total_repositories = total
        self.scan.scanned_repositories = len(targets)
        self.scan.ignored_repositories = total - len(targets)
        self.scan.save()

        logger.info(
            f"event=exposure_scan_hosts scan_id={self.scan.id} domain={domain} "
            f"hosts_count={total} live_count={len(live_hosts)} aliased_count={len(aliased_hosts)}"
        )

        # Our own check runs first and is saved first: it takes seconds, and
        # its findings should not wait for the long nuclei run or be lost if
        # that run fails.
        candidates = list(
            assets.filter(state=Asset.State.UNRESOLVED)
            .exclude(cname="")
            .order_by("host")
            .values_list("host", flat=True)[: self.max_hosts]
        )
        self.save_findings(self.dangling_cnames(candidates), set(candidates))

        # A failed nuclei run raises, which fails the scan. Reporting it as
        # "no findings" would mark unscanned hosts as clean.
        results = []
        if live_hosts:
            results += self.nuclei_client.run(
                [f"https://{host}" for host in live_hosts],
                list(self.http_templates),
                severities=list(self.http_severities),
            )
        if aliased_hosts:
            results += self.nuclei_client.run(
                aliased_hosts, list(self.dns_templates), probe_bare_hosts=False
            )

        self.save_findings(results, targets)

    def dangling_cnames(self, hosts: list[str]) -> list[dict]:
        """Hosts that are an alias for a name with no address, as nuclei-shaped results

        The inventory says which hosts did not resolve at the last probe. DNS
        is asked again here, so a record fixed since then is not reported.
        Only DNS questions are sent; nothing is sent to the alias target.
        """
        results = []
        for host in hosts:
            chain = self.dns.cname_chain(host)
            if not chain:
                continue

            status = self.dns.address_status(host)
            if status == dns_client.NXDOMAIN:
                # The target name is gone. Someone may be able to register it.
                severity, reason = "medium", "a name that does not exist"
            elif status == dns_client.NODATA:
                severity, reason = "low", "a name that has no address"
            else:
                # It resolves again, or the lookup failed. Neither is a finding.
                continue

            results.append(
                {
                    "template-id": self.DANGLING_CNAME,
                    "info": {
                        "name": f"Dangling CNAME: the host is an alias for {reason}",
                        "severity": severity,
                    },
                    "host": host,
                    "matched-at": host,
                    "extracted-results": chain,
                }
            )

        logger.info(
            f"event=exposure_scan_dangling_cnames scan_id={self.scan.id} "
            f"candidates_count={len(hosts)} found_count={len(results)}"
        )
        return results

    def save_findings(self, results: list[dict], targets: set):
        """Save one Finding per template, host and matcher

        Every field of a result is untrusted text from a template file or
        from the target. It is cleaned and cut before it is stored, and a
        result for a host that was not a target is dropped.
        """
        ignored_types = set(IgnoreFindingType.objects.values_list("type", flat=True))
        severities = set(Finding.Severity.values)
        seen = set()

        for result in results:
            host = self.result_host(result)
            template_id = clean_text(str(result.get("template-id") or ""), 512)
            if host not in targets or not template_id:
                logger.info(
                    f"event=exposure_scan_result_dropped scan_id={self.scan.id} "
                    f"reason=unknown_host_or_template"
                )
                continue

            info = result.get("info") if isinstance(result.get("info"), dict) else {}
            matcher = clean_text(str(result.get("matcher-name") or ""), 255)
            matched_at = clean_text(str(result.get("matched-at") or ""), 512)
            extracted = result.get("extracted-results")
            if isinstance(extracted, list) and extracted:
                value = clean_text("; ".join(str(item) for item in extracted), 2000)
            else:
                value = matcher or matched_at or host

            repository = f"https://{host}"
            key = (template_id, repository, value)
            if key in seen:
                continue
            seen.add(key)

            if template_id in ignored_types:
                self.scan.ignored_findings += 1
                self.scan.save()
                continue

            # A rescan must not pile up copies of what the user already has.
            already_saved = Finding.objects.filter(
                scan__user=self.scan.user,
                kind=Finding.Kind.EXPOSURE,
                type=template_id,
                repository=repository,
                value=value,
            ).exists()
            if already_saved:
                self.scan.ignored_findings += 1
                self.scan.save()
                continue

            severity = str(info.get("severity") or "").lower()
            Finding.objects.create(
                scan=self.scan,
                kind=Finding.Kind.EXPOSURE,
                # A template without a known rating is kept, at the lowest one.
                severity=severity if severity in severities else Finding.Severity.INFO,
                repository=repository,
                type=template_id,
                value=value,
                description=clean_text(str(info.get("name") or ""), 512),
                file=matched_at or repository,
                line=None,
                email="",
                commit_hash="",
                commit_url=None,
            )
            self.scan.total_findings += 1
            self.scan.save()

        logger.info(
            f"event=exposure_scan_findings_saved scan={self.scan.id} "
            f"findings_count={self.scan.total_findings}"
        )

    @staticmethod
    def result_host(result: dict) -> str:
        """The bare hostname a result is about, in lower case"""
        host = str(result.get("host") or "").strip().lower()
        if "://" in host:
            host = host.split("://", 1)[1]
        host = host.split("/", 1)[0]
        return host.rsplit(":", 1)[0] if ":" in host else host
