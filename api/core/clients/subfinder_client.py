"""Finds the sub-domains of a domain with the subfinder CLI.

subfinder is passive: it asks public sources (certificate logs, DNS datasets)
what they know about the domain. It sends nothing to the domain itself.
"""
import subprocess
from logging import getLogger

from core.clients.safe_http import normalize_hostname

logger = getLogger(__name__)


class SubfinderError(Exception):
    """Raised when subfinder could not run to the end"""


class SubfinderClient:
    """Wrapper around the subfinder CLI"""

    # Minutes subfinder may spend asking its sources.
    max_minutes = 3

    def enumerate(self, domain: str) -> list[str]:
        """List the sub-domains public sources know for a domain

        Args:
            domain: a bare hostname such as `example.com`

        Returns:
            Sorted hostnames under the domain. The domain itself is not included.

        Raises:
            SubfinderError: subfinder is not installed, timed out or failed.
                An empty list is only returned when subfinder ran and found
                nothing, so a broken run is never read as "no sub-domains".
        """
        try:
            domain = normalize_hostname(domain)
        except ValueError as e:
            raise SubfinderError(f"invalid domain: {e}") from e

        logger.info(f"event=subfinder_started domain={domain}")

        command = [
            "subfinder",
            "-d",
            domain,
            "-silent",
            "-duc",
            "-max-time",
            str(self.max_minutes),
        ]
        timeout = self.max_minutes * 60 + 60

        try:
            output = subprocess.run(
                command, check=False, timeout=timeout, capture_output=True, text=True
            )
        except FileNotFoundError:
            logger.error("event=subfinder_not_installed")
            raise SubfinderError(
                "subfinder is not installed. Install it (brew install subfinder) "
                "to run a JavaScript domain scan."
            )
        except subprocess.TimeoutExpired:
            logger.warning(f"event=subfinder_timeout domain={domain} timeout={timeout}s")
            raise SubfinderError(f"subfinder timed out after {timeout}s")

        if output.returncode != 0:
            logger.error(
                f"event=subfinder_error domain={domain} returncode={output.returncode}"
            )
            raise SubfinderError(f"subfinder exited with code {output.returncode}")

        # The output comes from third-party datasets, so every line is checked:
        # it must be a plain hostname, and it must sit under the domain asked for.
        hosts = set()
        for line in output.stdout.splitlines():
            try:
                host = normalize_hostname(line)
            except ValueError:
                continue
            if host.endswith(f".{domain}"):
                hosts.add(host)

        logger.info(f"event=subfinder_completed domain={domain} hosts_count={len(hosts)}")
        return sorted(hosts)
