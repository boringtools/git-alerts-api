"""HTTP GET for URLs that come from user input or from pages we fetched.

The target of a JS bundle scan is a hostname typed by a user, and the script
URLs come from that site's HTML. Both are untrusted, and the worker usually
sits inside a private network, so a plain `requests.get` here would be a
server-side request forgery hole. This client:

- accepts `https` on port 443 only, with no credentials in the URL;
- resolves the host itself, refuses the request unless every address is a
  public IPv4 address, and connects to the address it checked, so a second DNS
  answer cannot swap in an internal one;
- follows redirects by hand and applies the same checks to every hop;
- caps the response size (after decompression) and the total time.

IPv6 is not used on purpose: it keeps address ranges that embed an IPv4
address (NAT64, 6to4) out of the picture.
"""
import http.client
import ipaddress
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass, field
from logging import getLogger
from typing import Callable, Optional
from urllib.parse import quote, urljoin, urlsplit

logger = getLogger(__name__)

USER_AGENT = "GitAlerts-JS-Scanner/1.0"
REDIRECT_STATUSES = {301, 302, 303, 307, 308}

# A public DNS name: dot-separated labels and an alphabetic (or punycode) TLD.
# An IP address, `localhost` and single-label names do not match.
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)"
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$"
)

# Characters left as they are when a URL path is sent. `%` is in the list so an
# already encoded path is not encoded twice.
_PATH_SAFE = "%/?&=:@!$'()*+,;~[]"


class UnsafeUrlError(Exception):
    """The URL must not be fetched (wrong scheme, internal address, off target)."""


class FetchError(Exception):
    """The URL was allowed but could not be fetched."""


class _BodyFull(Exception):
    """Internal: a truncated read has reached its size limit."""


@dataclass
class SafeResponse:
    url: str
    status: int
    headers: dict = field(default_factory=dict)
    body: bytes = b""


def normalize_hostname(value: str) -> str:
    """Return the hostname in lower case, or raise ValueError if it is not one."""
    host = (value or "").strip().lower().rstrip(".")
    if not _HOSTNAME_RE.match(host):
        raise ValueError("not a valid public hostname")
    return host


def is_public_ipv4(address: str) -> bool:
    """True only for an IPv4 address that is routable on the public internet."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return ip.is_global and not ip.is_multicast


def resolve_public_ipv4(host: str) -> str:
    """Resolve the host and return one address, only if every address is public."""
    try:
        infos = socket.getaddrinfo(
            host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM
        )
    except OSError as e:
        raise FetchError(f"could not resolve {host}") from e

    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses:
        raise FetchError(f"could not resolve {host}")

    # One internal address among public ones is enough to refuse: the caller
    # cannot control which one a later lookup would return.
    for address in addresses:
        if not is_public_ipv4(address):
            raise UnsafeUrlError(f"{host} resolves to a non-public address")

    return addresses[0]


def check_url(url: str) -> tuple[str, str]:
    """Validate the URL and return (hostname, path with query)."""
    try:
        parts = urlsplit(url)
        port = parts.port
        hostname = parts.hostname or ""
    except ValueError as e:
        raise UnsafeUrlError("malformed URL") from e

    if parts.scheme != "https":
        raise UnsafeUrlError("only https URLs are fetched")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrlError("URLs with credentials are not fetched")
    if port not in (None, 443):
        raise UnsafeUrlError("only port 443 is fetched")

    try:
        host = normalize_hostname(hostname)
    except ValueError as e:
        raise UnsafeUrlError("the URL host is not a public hostname") from e

    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"

    return host, quote(path, safe=_PATH_SAFE)


# Request headers a caller of SafeHttpClient.get cannot set.
_FIXED_HEADERS = frozenset(
    {"host", "connection", "accept-encoding", "content-length", "transfer-encoding"}
)


class SafeHttpClient:
    """GET-only HTTP client with the SSRF checks described in the module docstring"""

    def __init__(
        self,
        timeout: int = 15,
        total_timeout: int = 60,
        max_redirects: int = 5,
        follow_redirects: bool = True,
    ):
        self.timeout = timeout
        self.total_timeout = total_timeout
        self.max_redirects = max_redirects
        # False returns a redirect as the response, with its `location` header,
        # so the caller sends exactly one request and never leaves the host.
        self.follow_redirects = follow_redirects
        self._ssl_context = ssl.create_default_context()

    def get(
        self,
        url: str,
        max_bytes: int,
        host_allowed: Optional[Callable[[str], bool]] = None,
        headers: Optional[dict] = None,
        truncate: bool = False,
    ) -> SafeResponse:
        """Fetch the URL

        Args:
            url: the URL to fetch
            max_bytes: largest accepted body, counted after decompression
            host_allowed: optional extra check on the hostname of every hop
            headers: extra request headers, for example an API token. They are
                sent to the host of `url` only. A redirect to another host is
                followed without them, so a token never leaves its own host.
            truncate: when True a body over `max_bytes` is cut at the limit
                instead of failing the request. For callers that only need
                the start of a page.

        Raises:
            UnsafeUrlError: the URL, or a redirect on the way, is not allowed
            FetchError: the request failed or the body is over the limit
        """
        deadline = time.monotonic() + self.total_timeout
        current = url
        first_host = None

        for _ in range(self.max_redirects + 1):
            host, path = check_url(current)
            if first_host is None:
                first_host = host

            if host_allowed is not None and not host_allowed(host):
                raise UnsafeUrlError(f"{host} is outside the scan target")

            address = resolve_public_ipv4(host)
            extra = headers if host == first_host else None
            status, response_headers, body = self._request(
                address, host, path, max_bytes, deadline, extra, truncate
            )

            location = response_headers.get("location")
            if self.follow_redirects and status in REDIRECT_STATUSES and location:
                current = urljoin(current, location)
                continue

            return SafeResponse(
                url=current, status=status, headers=response_headers, body=body
            )

        raise FetchError("too many redirects")

    def _request(
        self, address, host, path, max_bytes, deadline, extra_headers=None, truncate=False
    ):
        """Send one GET to the checked address and return (status, headers, body)"""
        # The caller may replace User-Agent and Accept and add its own headers.
        # The headers this client depends on cannot be replaced.
        by_lower_name = {"user-agent": ("User-Agent", USER_AGENT), "accept": ("Accept", "*/*")}
        for name, value in (extra_headers or {}).items():
            if name.lower() not in _FIXED_HEADERS:
                by_lower_name[name.lower()] = (name, value)
        request_headers = dict(by_lower_name.values())

        connection = None
        try:
            connection = self._open_connection(address, host)
            connection.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
            connection.putheader("Host", host)
            for name, value in request_headers.items():
                connection.putheader(name, value)
            connection.putheader("Accept-Encoding", "gzip")
            connection.putheader("Connection", "close")
            connection.endheaders()

            response = connection.getresponse()
            headers = {name.lower(): value for name, value in response.getheaders()}

            # The body of a redirect is never used, so it is not read.
            if response.status in REDIRECT_STATUSES and headers.get("location"):
                return response.status, headers, b""

            body = self._read_body(response, headers, max_bytes, deadline, truncate)
            return response.status, headers, body

        except (OSError, http.client.HTTPException, zlib.error, ValueError) as e:
            raise FetchError(f"request to {host} failed: {type(e).__name__}") from e

        finally:
            if connection is not None:
                connection.close()

    def _open_connection(self, address, host, port=443, use_tls=True):
        """Connect to the checked address, with TLS verified against the hostname"""
        sock = socket.create_connection((address, port), timeout=self.timeout)
        try:
            if use_tls:
                sock = self._ssl_context.wrap_socket(sock, server_hostname=host)
        except Exception:
            sock.close()
            raise

        # The socket is already connected, so http.client never resolves `host`.
        connection = http.client.HTTPConnection(host, port, timeout=self.timeout)
        connection.sock = sock
        return connection

    @staticmethod
    def _read_body(response, headers, max_bytes, deadline, truncate=False) -> bytes:
        """Read the body in chunks, decompressing as it goes, up to max_bytes

        A body over the limit fails the request, or with `truncate` is cut at
        the limit and the rest is left unread.
        """
        encoding = headers.get("content-encoding", "").strip().lower()

        if encoding in ("", "identity"):
            decoder = None
        elif encoding in ("gzip", "x-gzip", "deflate"):
            decoder = zlib.decompressobj(32 + zlib.MAX_WBITS)
        else:
            raise FetchError(f"unsupported content encoding: {encoding[:32]}")

        chunks = []
        size = 0

        def keep(data: bytes):
            nonlocal size
            size += len(data)
            if size > max_bytes:
                if not truncate:
                    raise FetchError("the response is larger than the size limit")
                chunks.append(data[: max_bytes - (size - len(data))])
                raise _BodyFull()
            chunks.append(data)

        try:
            while True:
                if time.monotonic() > deadline:
                    raise FetchError("the request took too long")

                raw = response.read(65536)
                if not raw:
                    break

                if decoder is None:
                    keep(raw)
                else:
                    # Ask for one byte more than what is left, so a body that would
                    # go over the limit is noticed without inflating all of it.
                    keep(decoder.decompress(raw, max_bytes - size + 1))

            if decoder is not None:
                keep(decoder.flush())
        except _BodyFull:
            pass

        return b"".join(chunks)
