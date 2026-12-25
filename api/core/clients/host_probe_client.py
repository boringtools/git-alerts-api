"""Checks whether a hostname has a website that answers.

A DNS lookup for the address, one for the CNAME chain, and at most one
`GET https://<host>/` per host. The request is sent through
SafeHttpClient, so the same rules as a JavaScript scan apply: https on port
443 only, public IPv4 addresses only, certificate verified. A redirect is
recorded, not followed, so a probe never sends a request to another host.

Everything read from DNS or the response (CNAME, title, Server header,
Location) is untrusted text. It is stripped of control characters and cut to a fixed
length before it is returned.
"""
import re
from dataclasses import dataclass
from logging import getLogger
from typing import Optional
from urllib.parse import urljoin

from core.clients import dns_client
from core.clients.safe_http import (
    FetchError,
    SafeHttpClient,
    UnsafeUrlError,
    resolve_public_ipv4,
)

logger = getLogger(__name__)

# The four outcomes of a probe. The Asset model stores the same values.
LIVE = "live"
UNREACHABLE = "unreachable"
UNRESOLVED = "unresolved"
INTERNAL = "internal"

_TITLE_RE = re.compile(rb"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_SPACES_RE = re.compile(r"\s+")


def clean_text(value, limit: int) -> str:
    """Untrusted text as one printable line of at most `limit` characters"""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    text = _CONTROL_RE.sub(" ", value or "")
    return _SPACES_RE.sub(" ", text).strip()[:limit]


@dataclass
class ProbeResult:
    host: str
    state: str
    ip: Optional[str] = None
    http_status: Optional[int] = None
    title: str = ""
    server: str = ""
    redirect_to: str = ""
    error: str = ""
    # The names the host is an alias for, in order, joined by ", ".
    cname: str = ""


class HostProbeClient:
    """Probes one host at a time. Safe to share between threads."""

    # Bytes of the page read to find its title. The rest is left unread.
    max_bytes = 262144

    # Characters of the CNAME chain that are kept.
    max_cname = 1024

    def __init__(self, http_client=None, cname_lookup=None):
        self.http_client = http_client or SafeHttpClient(
            timeout=6, total_timeout=15, follow_redirects=False
        )
        self.cname_lookup = cname_lookup or dns_client.cname_chain

    def probe(self, host: str) -> ProbeResult:
        """Probe the host. Never raises: every failure is a state of the result.

        States:
            live: the host answered an HTTPS request, with any status code
            unreachable: the name resolves to a public address but HTTPS
                failed (closed port, timeout, bad certificate). `error` says why.
            unresolved: the name has no IPv4 address
            internal: the name resolves to a non-public address. It is not
                contacted.

        The CNAME chain is read for every state, also for a host that does
        not resolve.
        """
        result = self._probe(host)
        # Each name is cleaned on its own, so one odd name cannot blur into the next.
        names = [clean_text(name, 253) for name in self.cname_lookup(host)]
        result.cname = ", ".join(name for name in names if name)[: self.max_cname]
        return result

    def _probe(self, host: str) -> ProbeResult:
        try:
            ip = resolve_public_ipv4(host)
        except UnsafeUrlError:
            return ProbeResult(host=host, state=INTERNAL, error="non-public address")
        except FetchError:
            return ProbeResult(host=host, state=UNRESOLVED)

        url = f"https://{host}/"
        try:
            response = self.http_client.get(url, max_bytes=self.max_bytes, truncate=True)
        except (FetchError, UnsafeUrlError) as e:
            return ProbeResult(
                host=host, state=UNREACHABLE, ip=ip, error=clean_text(str(e), 255)
            )

        result = ProbeResult(
            host=host,
            state=LIVE,
            ip=ip,
            http_status=response.status,
            server=clean_text(response.headers.get("server", ""), 255),
        )

        location = response.headers.get("location")
        if location and 300 <= response.status < 400:
            try:
                result.redirect_to = clean_text(urljoin(url, location), 2048)
            except ValueError:
                result.redirect_to = ""

        match = _TITLE_RE.search(response.body)
        if match:
            result.title = clean_text(match.group(1), 255)

        return result
