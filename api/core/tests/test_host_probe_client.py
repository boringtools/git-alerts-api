"""Host probe: the four states and the cleaning of text taken from a response.
DNS and the HTTP client are replaced by fakes, nothing leaves the machine."""
import pytest

from core.clients import dns_client, host_probe_client
from core.clients.host_probe_client import HostProbeClient, clean_text
from core.clients.safe_http import FetchError, SafeResponse, UnsafeUrlError

HOST = "app.example.com"


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch):
    """Hosts have no CNAME unless a test passes its own lookup."""
    monkeypatch.setattr(dns_client, "cname_chain", lambda host: [])


class FakeHttp:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, max_bytes, truncate=False):
        self.calls.append({"url": url, "max_bytes": max_bytes, "truncate": truncate})
        if self.error:
            raise self.error
        return self.response


def dns(monkeypatch, address="93.184.216.34", error=None):
    def resolve(host):
        if error:
            raise error
        return address

    monkeypatch.setattr(host_probe_client, "resolve_public_ipv4", resolve)


def page(status=200, headers=None, body=b""):
    return SafeResponse(url=f"https://{HOST}/", status=status, headers=headers or {}, body=body)


class TestStates:
    def test_live_host(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(page(headers={"server": "nginx"}, body=b"<html><title>Hello</title>"))

        result = HostProbeClient(http_client=http).probe(HOST)

        assert result.state == "live"
        assert result.ip == "93.184.216.34"
        assert result.http_status == 200
        assert result.title == "Hello"
        assert result.server == "nginx"
        assert result.error == ""
        assert http.calls == [
            {"url": f"https://{HOST}/", "max_bytes": HostProbeClient.max_bytes, "truncate": True}
        ]

    @pytest.mark.parametrize("status", [401, 403, 404, 500, 503])
    def test_any_status_code_is_live(self, monkeypatch, status):
        dns(monkeypatch)

        result = HostProbeClient(http_client=FakeHttp(page(status=status))).probe(HOST)

        assert result.state == "live"
        assert result.http_status == status

    def test_redirect_is_recorded(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(page(status=302, headers={"location": "/login?next=%2F"}))

        result = HostProbeClient(http_client=http).probe(HOST)

        assert result.state == "live"
        assert result.http_status == 302
        assert result.redirect_to == f"https://{HOST}/login?next=%2F"

    def test_location_on_a_non_redirect_is_ignored(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(page(status=201, headers={"location": "https://x.example.net/"}))

        assert HostProbeClient(http_client=http).probe(HOST).redirect_to == ""

    def test_unresolved_host_is_not_requested(self, monkeypatch):
        dns(monkeypatch, error=FetchError(f"could not resolve {HOST}"))
        http = FakeHttp(page())

        result = HostProbeClient(http_client=http).probe(HOST)

        assert result.state == "unresolved"
        assert result.ip is None
        assert http.calls == []

    def test_internal_host_is_not_requested(self, monkeypatch):
        dns(monkeypatch, error=UnsafeUrlError(f"{HOST} resolves to a non-public address"))
        http = FakeHttp(page())

        result = HostProbeClient(http_client=http).probe(HOST)

        assert result.state == "internal"
        assert result.ip is None
        assert http.calls == []

    @pytest.mark.parametrize(
        "error",
        [
            FetchError(f"request to {HOST} failed: SSLCertVerificationError"),
            FetchError(f"request to {HOST} failed: TimeoutError"),
            UnsafeUrlError(f"{HOST} resolves to a non-public address"),
        ],
    )
    def test_failed_request_is_unreachable_with_the_reason(self, monkeypatch, error):
        dns(monkeypatch)

        result = HostProbeClient(http_client=FakeHttp(error=error)).probe(HOST)

        assert result.state == "unreachable"
        assert result.ip == "93.184.216.34"
        assert result.http_status is None
        assert result.error == str(error)


class TestCname:
    def lookup(self, chain):
        calls = []

        def cname_lookup(host):
            calls.append(host)
            return list(chain)

        cname_lookup.calls = calls
        return cname_lookup

    def test_chain_is_stored_in_order_for_a_live_host(self, monkeypatch):
        dns(monkeypatch)
        lookup = self.lookup(["example.cdn.net", "lb-1.elb.amazonaws.com"])

        result = HostProbeClient(http_client=FakeHttp(page()), cname_lookup=lookup).probe(HOST)

        assert result.state == "live"
        assert result.cname == "example.cdn.net, lb-1.elb.amazonaws.com"
        assert lookup.calls == [HOST]

    def test_unresolved_host_keeps_its_cname(self, monkeypatch):
        """What a takeover check needs: the alias of a name that no longer resolves."""
        dns(monkeypatch, error=FetchError(f"could not resolve {HOST}"))
        http = FakeHttp(page())
        lookup = self.lookup(["gone-app.herokuapp.com"])

        result = HostProbeClient(http_client=http, cname_lookup=lookup).probe(HOST)

        assert result.state == "unresolved"
        assert result.cname == "gone-app.herokuapp.com"
        assert http.calls == []

    def test_internal_and_unreachable_hosts_keep_their_cname(self, monkeypatch):
        lookup = self.lookup(["vpn.corp.example.net"])

        dns(monkeypatch, error=UnsafeUrlError("non-public"))
        internal = HostProbeClient(http_client=FakeHttp(page()), cname_lookup=lookup).probe(HOST)
        dns(monkeypatch)
        unreachable = HostProbeClient(
            http_client=FakeHttp(error=FetchError("failed")), cname_lookup=lookup
        ).probe(HOST)

        assert (internal.state, internal.cname) == ("internal", "vpn.corp.example.net")
        assert (unreachable.state, unreachable.cname) == ("unreachable", "vpn.corp.example.net")

    def test_host_without_a_cname(self, monkeypatch):
        dns(monkeypatch)

        assert HostProbeClient(http_client=FakeHttp(page())).probe(HOST).cname == ""

    def test_cname_is_cleaned_and_cut(self, monkeypatch):
        dns(monkeypatch)
        lookup = self.lookup(["a\x00b.example.net\n", "c" * 5000])

        result = HostProbeClient(http_client=FakeHttp(page()), cname_lookup=lookup).probe(HOST)

        # Each name is cleaned and cut to the length of a DNS name on its own.
        assert result.cname == "a b.example.net, " + "c" * 253

    def test_whole_chain_is_cut_to_the_column_size(self, monkeypatch):
        dns(monkeypatch)
        lookup = self.lookup([letter * 253 for letter in "abcdefgh"])

        result = HostProbeClient(http_client=FakeHttp(page()), cname_lookup=lookup).probe(HOST)

        assert len(result.cname) == 1024


class TestUntrustedText:
    def test_title_is_one_clean_line(self, monkeypatch):
        dns(monkeypatch)
        body = b"<TITLE lang='en'>\n  Admin\x00 \x1b[31m panel\r\n</TITLE >"

        result = HostProbeClient(http_client=FakeHttp(page(body=body))).probe(HOST)

        assert result.title == "Admin [31m panel"

    def test_title_and_server_are_cut_to_the_column_size(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(
            page(headers={"server": "s" * 1000}, body=b"<title>" + b"t" * 1000 + b"</title>")
        )

        result = HostProbeClient(http_client=http).probe(HOST)

        assert len(result.title) == 255
        assert len(result.server) == 255

    def test_bytes_that_are_not_utf8_do_not_fail_the_probe(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(page(body=b"<title>caf\xe9</title>"))

        assert HostProbeClient(http_client=http).probe(HOST).title == "caf\ufffd"

    def test_page_without_a_title(self, monkeypatch):
        dns(monkeypatch)

        assert HostProbeClient(http_client=FakeHttp(page(body=b"ok"))).probe(HOST).title == ""

    def test_redirect_target_is_cleaned_and_cut(self, monkeypatch):
        dns(monkeypatch)
        http = FakeHttp(page(status=301, headers={"location": "/a\x00b" + "c" * 5000}))

        result = HostProbeClient(http_client=http).probe(HOST)

        assert "\x00" not in result.redirect_to
        assert len(result.redirect_to) == 2048

    def test_clean_text(self):
        assert clean_text("  a\tb\n\nc  ", 10) == "a b c"
        assert clean_text(None, 10) == ""
        assert clean_text("abcdef", 3) == "abc"


def test_default_client_never_follows_redirects():
    client = HostProbeClient().http_client

    assert client.follow_redirects is False
