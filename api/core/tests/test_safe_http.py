"""The guarded HTTP client used for website scans.

The checks (scheme, port, hostname, resolved address, redirects, size, time)
are the only thing between a user-supplied hostname and the worker's own
network, so each one has a test. Requests go to a real HTTP server on the
loopback interface; the two seams that are replaced are the DNS lookup and the
port and TLS choice of the connection.
"""
import gzip
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.clients import safe_http
from core.clients.safe_http import (
    FetchError,
    SafeHttpClient,
    UnsafeUrlError,
    check_url,
    is_public_ipv4,
    normalize_hostname,
    resolve_public_ipv4,
)

LIMIT = 1024 * 1024


@pytest.fixture
def server():
    """A local HTTP server. Fill `server.routes` with path -> (status, headers, body)."""

    class Handler(BaseHTTPRequestHandler):
        routes = {}
        seen = []

        def do_GET(self):
            Handler.seen.append({"path": self.path, "headers": dict(self.headers)})
            status, headers, body = Handler.routes.get(self.path, (404, {}, b"not found"))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()

    Handler.port = httpd.server_address[1]
    yield Handler

    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=5)


@pytest.fixture
def client(server, monkeypatch):
    """A client whose every request lands on the local server, over plain HTTP."""
    http_client = SafeHttpClient(timeout=5)
    real_open = http_client._open_connection

    monkeypatch.setattr(safe_http, "resolve_public_ipv4", lambda host: "127.0.0.1")
    monkeypatch.setattr(
        http_client,
        "_open_connection",
        lambda address, host: real_open(address, host, port=server.port, use_tls=False),
    )
    return http_client


def fake_dns(monkeypatch, addresses=None, error=None):
    def getaddrinfo(host, port, family=0, type=0):
        if error:
            raise error
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)) for address in addresses]

    monkeypatch.setattr(safe_http.socket, "getaddrinfo", getaddrinfo)


class TestNormalizeHostname:
    @pytest.mark.parametrize(
        "value, expected",
        [
            ("app.example.com", "app.example.com"),
            ("  App.Example.COM  ", "app.example.com"),
            ("example.com.", "example.com"),
            ("a-b.example.co.uk", "a-b.example.co.uk"),
            ("xn--bcher-kva.example", "xn--bcher-kva.example"),
            ("example.xn--p1ai", "example.xn--p1ai"),
        ],
    )
    def test_accepts_public_dns_names(self, value, expected):
        assert normalize_hostname(value) == expected

    @pytest.mark.parametrize(
        "value",
        [
            "",
            None,
            "acme",
            "localhost",
            "127.0.0.1",
            "10.0.0.1",
            "169.254.169.254",
            "2130706433",
            "0x7f.0.0.1",
            "[::1]",
            "http://example.com",
            "example.com/path",
            "example.com:8443",
            "user@example.com",
            "exa mple.com",
            "example.com\n.evil.test",
            "-bad.example.com",
            "bad-.example.com",
            "a..example.com",
            "example.c",
            "пример.example",
            "a" * 64 + ".com",
            ".".join(["a" * 60] * 5) + ".com",
        ],
    )
    def test_rejects_everything_else(self, value):
        with pytest.raises(ValueError):
            normalize_hostname(value)


class TestIsPublicIpv4:
    @pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "93.184.216.34"])
    def test_public_addresses(self, address):
        assert is_public_ipv4(address) is True

    @pytest.mark.parametrize(
        "address",
        [
            "10.0.0.1",
            "172.16.5.4",
            "192.168.0.10",
            "127.0.0.1",
            "169.254.169.254",
            "100.64.0.1",
            "0.0.0.0",
            "192.0.2.1",
            "198.18.0.1",
            "224.0.0.1",
            "255.255.255.255",
            "::1",
            "::ffff:10.0.0.1",
            "not-an-ip",
            "",
        ],
    )
    def test_internal_reserved_and_invalid_addresses(self, address):
        assert is_public_ipv4(address) is False


class TestResolvePublicIpv4:
    def test_returns_the_first_address_when_all_are_public(self, monkeypatch):
        fake_dns(monkeypatch, ["93.184.216.34", "8.8.8.8", "93.184.216.34"])

        assert resolve_public_ipv4("app.example.com") == "93.184.216.34"

    @pytest.mark.parametrize(
        "addresses",
        [["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["8.8.8.8", "192.168.0.10"]],
    )
    def test_one_internal_address_is_enough_to_refuse(self, monkeypatch, addresses):
        fake_dns(monkeypatch, addresses)

        with pytest.raises(UnsafeUrlError, match="non-public address"):
            resolve_public_ipv4("app.example.com")

    def test_a_failed_lookup_is_a_fetch_error(self, monkeypatch):
        fake_dns(monkeypatch, error=socket.gaierror("no such host"))

        with pytest.raises(FetchError, match="could not resolve"):
            resolve_public_ipv4("app.example.com")

    def test_an_empty_answer_is_a_fetch_error(self, monkeypatch):
        fake_dns(monkeypatch, [])

        with pytest.raises(FetchError, match="could not resolve"):
            resolve_public_ipv4("app.example.com")

    def test_only_ipv4_is_asked_for(self, monkeypatch):
        asked = {}

        def getaddrinfo(host, port, family=0, type=0):
            asked.update(host=host, port=port, family=family)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port))]

        monkeypatch.setattr(safe_http.socket, "getaddrinfo", getaddrinfo)
        resolve_public_ipv4("app.example.com")

        assert asked == {"host": "app.example.com", "port": 443, "family": socket.AF_INET}


class TestCheckUrl:
    @pytest.mark.parametrize(
        "url, expected",
        [
            ("https://app.example.com", ("app.example.com", "/")),
            ("https://App.Example.com:443/a/b.js?v=1#frag", ("app.example.com", "/a/b.js?v=1")),
            ("https://app.example.com/a b/ü.js", ("app.example.com", "/a%20b/%C3%BC.js")),
            ("https://app.example.com/a%20b.js", ("app.example.com", "/a%20b.js")),
        ],
    )
    def test_valid_urls(self, url, expected):
        assert check_url(url) == expected

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "http://app.example.com/",
            "ftp://app.example.com/",
            "//app.example.com/x.js",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "https://user:pw@app.example.com/",
            "https://user@app.example.com/",
            "https://app.example.com:8443/",
            "https://app.example.com:22/",
            "https://app.example.com:notaport/",
            "https://127.0.0.1/",
            "https://169.254.169.254/latest/meta-data/",
            "https://localhost/",
            "https://[::1]/",
            "https://[bad/x.js",
            "https:///x.js",
        ],
    )
    def test_urls_that_are_never_fetched(self, url):
        with pytest.raises(UnsafeUrlError):
            check_url(url)


class TestGet:
    def test_returns_the_response_and_sends_the_real_hostname(self, client, server):
        server.routes["/static/app.js?v=1"] = (200, {"Content-Type": "text/javascript"}, b"var a=1;")

        response = client.get("https://app.example.com/static/app.js?v=1", LIMIT)

        assert response.status == 200
        assert response.body == b"var a=1;"
        assert response.url == "https://app.example.com/static/app.js?v=1"
        assert response.headers["content-type"] == "text/javascript"

        request = server.seen[0]
        assert request["path"] == "/static/app.js?v=1"
        assert request["headers"]["Host"] == "app.example.com"
        assert request["headers"]["User-Agent"] == safe_http.USER_AGENT
        assert request["headers"]["Accept-Encoding"] == "gzip"

    def test_a_non_200_answer_is_returned_not_raised(self, client, server):
        response = client.get("https://app.example.com/missing.js", LIMIT)

        assert response.status == 404

    def test_follows_a_relative_redirect(self, client, server):
        server.routes["/"] = (302, {"Location": "/home"}, b"")
        server.routes["/home"] = (200, {}, b"<html></html>")

        response = client.get("https://app.example.com/", LIMIT)

        assert response.status == 200
        assert response.url == "https://app.example.com/home"
        assert response.body == b"<html></html>"

    def test_follows_a_redirect_to_another_allowed_host(self, client, server):
        server.routes["/"] = (301, {"Location": "https://www.example.com/start"}, b"")
        server.routes["/start"] = (200, {}, b"ok")

        response = client.get(
            "https://example.com/", LIMIT, host_allowed=lambda host: host.endswith("example.com")
        )

        assert response.url == "https://www.example.com/start"
        assert [request["headers"]["Host"] for request in server.seen] == [
            "example.com",
            "www.example.com",
        ]

    @pytest.mark.parametrize(
        "location",
        [
            "http://app.example.com/plain",
            "https://127.0.0.1/admin",
            "https://169.254.169.254/latest/meta-data/",
            "https://localhost/",
            "https://app.example.com:8443/",
            "https://user:pw@app.example.com/",
            "file:///etc/passwd",
        ],
    )
    def test_a_redirect_is_checked_like_the_first_url(self, client, server, location):
        server.routes["/"] = (302, {"Location": location}, b"")

        with pytest.raises(UnsafeUrlError):
            client.get("https://app.example.com/", LIMIT)

        assert len(server.seen) == 1

    def test_a_redirect_off_the_target_is_refused(self, client, server):
        server.routes["/"] = (302, {"Location": "https://evil.test/collect"}, b"")

        with pytest.raises(UnsafeUrlError, match="outside the scan target"):
            client.get(
                "https://app.example.com/",
                LIMIT,
                host_allowed=lambda host: host == "app.example.com",
            )

        assert len(server.seen) == 1

    def test_a_host_that_is_not_allowed_is_never_contacted(self, client, server):
        with pytest.raises(UnsafeUrlError, match="outside the scan target"):
            client.get("https://evil.test/", LIMIT, host_allowed=lambda host: False)

        assert server.seen == []

    def test_gives_up_after_too_many_redirects(self, client, server):
        server.routes["/loop"] = (302, {"Location": "/loop"}, b"")

        with pytest.raises(FetchError, match="too many redirects"):
            client.get("https://app.example.com/loop", LIMIT)

        assert len(server.seen) == client.max_redirects + 1

    def test_a_redirect_status_without_a_location_is_returned(self, client, server):
        server.routes["/"] = (302, {}, b"moved")

        response = client.get("https://app.example.com/", LIMIT)

        assert response.status == 302
        assert response.body == b"moved"

    def test_gzip_is_decoded(self, client, server):
        server.routes["/app.js"] = (200, {"Content-Encoding": "gzip"}, gzip.compress(b"var a=1;" * 100))

        response = client.get("https://app.example.com/app.js", LIMIT)

        assert response.body == b"var a=1;" * 100

    def test_a_body_at_the_limit_is_accepted(self, client, server):
        server.routes["/app.js"] = (200, {}, b"a" * 500)

        assert len(client.get("https://app.example.com/app.js", 500).body) == 500

    def test_a_body_over_the_limit_is_refused(self, client, server):
        server.routes["/app.js"] = (200, {}, b"a" * 501)

        with pytest.raises(FetchError, match="larger than the size limit"):
            client.get("https://app.example.com/app.js", 500)

    def test_a_small_download_that_inflates_past_the_limit_is_refused(self, client, server):
        bomb = gzip.compress(b"a" * 5_000_000)
        assert len(bomb) < 10_000
        server.routes["/app.js"] = (200, {"Content-Encoding": "gzip"}, bomb)

        with pytest.raises(FetchError, match="larger than the size limit"):
            client.get("https://app.example.com/app.js", 10_000)

    def test_a_compressed_body_at_the_limit_is_accepted(self, client, server):
        server.routes["/app.js"] = (200, {"Content-Encoding": "gzip"}, gzip.compress(b"a" * 500))

        assert len(client.get("https://app.example.com/app.js", 500).body) == 500

    def test_an_unsupported_encoding_is_refused(self, client, server):
        server.routes["/app.js"] = (200, {"Content-Encoding": "br"}, b"\x00\x01")

        with pytest.raises(FetchError, match="unsupported content encoding"):
            client.get("https://app.example.com/app.js", LIMIT)

    def test_corrupt_gzip_is_a_fetch_error(self, client, server):
        server.routes["/app.js"] = (200, {"Content-Encoding": "gzip"}, b"this is not gzip")

        with pytest.raises(FetchError, match="request to app.example.com failed"):
            client.get("https://app.example.com/app.js", LIMIT)

    def test_a_request_past_the_total_timeout_is_stopped(self, server, monkeypatch):
        slow_client = SafeHttpClient(timeout=5, total_timeout=-1)
        real_open = slow_client._open_connection
        monkeypatch.setattr(safe_http, "resolve_public_ipv4", lambda host: "127.0.0.1")
        monkeypatch.setattr(
            slow_client,
            "_open_connection",
            lambda address, host: real_open(address, host, port=server.port, use_tls=False),
        )
        server.routes["/app.js"] = (200, {}, b"var a=1;")

        with pytest.raises(FetchError, match="took too long"):
            slow_client.get("https://app.example.com/app.js", LIMIT)

    def test_a_refused_connection_is_a_fetch_error(self, monkeypatch):
        # Bind a port and close it again, so nothing listens on it.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed_port = probe.getsockname()[1]

        http_client = SafeHttpClient(timeout=2)
        real_open = http_client._open_connection
        monkeypatch.setattr(safe_http, "resolve_public_ipv4", lambda host: "127.0.0.1")
        monkeypatch.setattr(
            http_client,
            "_open_connection",
            lambda address, host: real_open(address, host, port=closed_port, use_tls=False),
        )

        with pytest.raises(FetchError, match="request to app.example.com failed"):
            http_client.get("https://app.example.com/", LIMIT)

    def test_a_failed_tls_handshake_is_a_fetch_error(self, server, monkeypatch):
        # The local server speaks plain HTTP, so a TLS handshake with it fails.
        http_client = SafeHttpClient(timeout=2)
        real_open = http_client._open_connection
        monkeypatch.setattr(safe_http, "resolve_public_ipv4", lambda host: "127.0.0.1")
        monkeypatch.setattr(
            http_client,
            "_open_connection",
            lambda address, host: real_open(address, host, port=server.port),
        )

        with pytest.raises(FetchError, match="request to app.example.com failed"):
            http_client.get("https://app.example.com/", LIMIT)

    @pytest.mark.parametrize(
        "addresses", [["10.0.0.5"], ["127.0.0.1"], ["169.254.169.254"], ["8.8.8.8", "10.0.0.5"]]
    )
    def test_no_connection_is_opened_to_an_internal_address(self, monkeypatch, addresses):
        fake_dns(monkeypatch, addresses)
        http_client = SafeHttpClient()
        opened = []
        monkeypatch.setattr(
            http_client, "_open_connection", lambda address, host: opened.append(address)
        )

        with pytest.raises(UnsafeUrlError, match="non-public address"):
            http_client.get("https://internal.example.com/", LIMIT)

        assert opened == []

    def test_connects_to_the_address_that_was_checked(self, monkeypatch):
        fake_dns(monkeypatch, ["93.184.216.34"])
        http_client = SafeHttpClient()
        opened = []

        def refuse(address, host):
            opened.append((address, host))
            raise ConnectionRefusedError()

        monkeypatch.setattr(http_client, "_open_connection", refuse)

        with pytest.raises(FetchError):
            http_client.get("https://app.example.com/", LIMIT)

        assert opened == [("93.184.216.34", "app.example.com")]


class TestRequestHeaders:
    """Extra headers, used for API tokens."""

    def test_extra_headers_are_sent(self, client, server):
        server.routes["/api"] = (200, {}, b"{}")

        client.get(
            "https://api.example.com/api", 1000, headers={"PRIVATE-TOKEN": "tok-123"}
        )

        sent = {k.lower(): v for k, v in server.seen[0]["headers"].items()}
        assert sent["private-token"] == "tok-123"
        assert sent["user-agent"] == safe_http.USER_AGENT

    def test_user_agent_and_accept_can_be_replaced(self, client, server):
        server.routes["/api"] = (200, {}, b"{}")

        client.get(
            "https://api.example.com/api",
            1000,
            headers={"user-agent": "Custom/1.0", "ACCEPT": "application/json"},
        )

        sent = {k.lower(): v for k, v in server.seen[0]["headers"].items()}
        assert sent["user-agent"] == "Custom/1.0"
        assert sent["accept"] == "application/json"
        # Replaced, not sent twice.
        assert len(sent) == len(server.seen[0]["headers"])

    def test_headers_the_client_depends_on_cannot_be_replaced(self, client, server):
        server.routes["/api"] = (200, {}, b"{}")

        client.get(
            "https://api.example.com/api",
            1000,
            headers={"Host": "evil.test", "Connection": "keep-alive", "Accept-Encoding": "br"},
        )

        sent = server.seen[0]["headers"]
        assert sent["Host"] == "api.example.com"
        assert sent["Connection"] == "close"
        assert sent["Accept-Encoding"] == "gzip"

    def test_headers_follow_a_redirect_on_the_same_host(self, client, server):
        server.routes["/old"] = (302, {"Location": "/new"}, b"")
        server.routes["/new"] = (200, {}, b"{}")

        client.get("https://api.example.com/old", 1000, headers={"PRIVATE-TOKEN": "tok-123"})

        assert [r["headers"].get("PRIVATE-TOKEN") for r in server.seen] == ["tok-123", "tok-123"]

    def test_headers_are_not_sent_to_another_host_on_redirect(self, client, server):
        server.routes["/old"] = (302, {"Location": "https://other.example.com/new"}, b"")
        server.routes["/new"] = (200, {}, b"{}")

        client.get("https://api.example.com/old", 1000, headers={"PRIVATE-TOKEN": "tok-123"})

        first, second = server.seen
        assert first["headers"].get("PRIVATE-TOKEN") == "tok-123"
        assert second["headers"]["Host"] == "other.example.com"
        assert "PRIVATE-TOKEN" not in second["headers"]

    def test_headers_do_not_come_back_after_leaving_the_first_host(self, client, server):
        server.routes["/a"] = (302, {"Location": "https://other.example.com/b"}, b"")
        server.routes["/b"] = (302, {"Location": "https://other.example.com/c"}, b"")
        server.routes["/c"] = (200, {}, b"{}")

        client.get("https://api.example.com/a", 1000, headers={"PRIVATE-TOKEN": "tok-123"})

        assert [("PRIVATE-TOKEN" in r["headers"]) for r in server.seen] == [True, False, False]

    @pytest.mark.parametrize("value", ["tok\r\nX-Injected: 1", "tok\nX-Injected: 1"])
    def test_a_header_value_with_a_line_break_is_refused(self, client, server, value):
        with pytest.raises(FetchError):
            client.get("https://api.example.com/api", 1000, headers={"PRIVATE-TOKEN": value})

        assert all("X-Injected" not in r["headers"] for r in server.seen)


class TestNoRedirectAndTruncate:
    """The two opt-in options used by the host probe. Defaults are tested above."""

    @pytest.fixture
    def probe_client(self, server, monkeypatch):
        http_client = SafeHttpClient(timeout=5, follow_redirects=False)
        real_open = http_client._open_connection

        monkeypatch.setattr(safe_http, "resolve_public_ipv4", lambda host: "127.0.0.1")
        monkeypatch.setattr(
            http_client,
            "_open_connection",
            lambda address, host: real_open(address, host, port=server.port, use_tls=False),
        )
        return http_client

    def test_a_redirect_is_returned_and_not_followed(self, probe_client, server):
        server.routes = {
            "/": (302, {"Location": "https://other.example.net/login"}, b""),
        }

        response = probe_client.get("https://app.example.com/", max_bytes=LIMIT)

        assert response.status == 302
        assert response.headers["location"] == "https://other.example.net/login"
        assert response.url == "https://app.example.com/"
        assert [entry["path"] for entry in server.seen] == ["/"]

    def test_a_redirect_to_an_internal_address_is_never_requested(self, probe_client, server):
        server.routes = {"/": (301, {"Location": "https://169.254.169.254/latest"}, b"")}

        response = probe_client.get("https://app.example.com/", max_bytes=LIMIT)

        assert response.status == 301
        assert len(server.seen) == 1

    def test_truncate_cuts_a_large_body_at_the_limit(self, client, server):
        server.routes = {"/": (200, {}, b"a" * 5000)}

        response = client.get("https://app.example.com/", max_bytes=1000, truncate=True)

        assert response.status == 200
        assert response.body == b"a" * 1000

    def test_truncate_cuts_a_compressed_body_at_the_limit(self, client, server):
        body = gzip.compress(b"b" * 500000)
        server.routes = {"/": (200, {"Content-Encoding": "gzip"}, body)}

        response = client.get("https://app.example.com/", max_bytes=1000, truncate=True)

        assert response.body == b"b" * 1000

    def test_truncate_leaves_a_small_body_whole(self, client, server):
        server.routes = {"/": (200, {}, b"small")}

        response = client.get("https://app.example.com/", max_bytes=1000, truncate=True)

        assert response.body == b"small"

    def test_without_truncate_a_large_body_still_fails(self, client, server):
        server.routes = {"/": (200, {}, b"a" * 5000)}

        with pytest.raises(FetchError, match="larger than the size limit"):
            client.get("https://app.example.com/", max_bytes=1000)
