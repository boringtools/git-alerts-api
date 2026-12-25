"""CNAME lookup: how the chain is followed and that a failed lookup never raises.
The resolver is replaced by a fake, no DNS question leaves the machine."""
from types import SimpleNamespace

import dns.exception
import dns.resolver
import pytest

from core.clients import dns_client
from core.clients.dns_client import MAX_HOPS, address_status, cname_chain


class FakeResolver:
    """`records` maps a name to its CNAME target, or to an exception to raise."""

    def __init__(self, records):
        self.records = records
        self.calls = []

    def resolve(self, name, rdtype):
        self.calls.append((name, rdtype))
        value = self.records.get(name, dns.resolver.NXDOMAIN())
        if isinstance(value, Exception):
            raise value
        return [SimpleNamespace(target=SimpleNamespace(to_text=lambda: value))]


@pytest.fixture
def resolver(monkeypatch):
    def install(records):
        fake = FakeResolver(records)
        monkeypatch.setattr(dns_client, "_get_resolver", lambda: fake)
        return fake

    return install


def test_host_without_a_cname(resolver):
    fake = resolver({"app.example.com": dns.resolver.NoAnswer()})

    assert cname_chain("app.example.com") == []
    assert fake.calls == [("app.example.com", "CNAME")]


def test_single_alias_is_returned_without_the_trailing_dot(resolver):
    resolver({"shop.example.com": "Shops.MyShopify.com."})

    assert cname_chain("shop.example.com") == ["shops.myshopify.com"]


def test_chain_is_followed_in_order(resolver):
    resolver(
        {
            "www.example.com": "example.cdn.net.",
            "example.cdn.net": "lb-1.elb.amazonaws.com.",
        }
    )

    assert cname_chain("www.example.com") == ["example.cdn.net", "lb-1.elb.amazonaws.com"]


def test_alias_to_a_name_that_is_gone_is_still_returned(resolver):
    """The takeover case: the host points at something that no longer exists."""
    resolver({"old.example.com": "gone-app.herokuapp.com."})

    assert cname_chain("old.example.com") == ["gone-app.herokuapp.com"]


@pytest.mark.parametrize(
    "error",
    [
        dns.resolver.NXDOMAIN(),
        dns.resolver.NoAnswer(),
        dns.resolver.NoNameservers(),
        dns.resolver.LifetimeTimeout(),
        dns.exception.DNSException("broken"),
        OSError("no network"),
        ValueError("bad name"),
    ],
)
def test_failed_lookup_ends_the_chain_without_raising(resolver, error):
    resolver({"a.example.com": "b.example.net.", "b.example.net": error})

    assert cname_chain("a.example.com") == ["b.example.net"]


def test_loop_is_cut(resolver):
    fake = resolver({"a.example.com": "b.example.com.", "b.example.com": "A.example.com."})

    assert cname_chain("a.example.com") == ["b.example.com"]
    assert len(fake.calls) == 2


def test_long_chain_is_cut_at_the_limit(resolver):
    records = {f"h{index}.example.com": f"h{index + 1}.example.com." for index in range(50)}
    fake = resolver(records)

    chain = cname_chain("h0.example.com")

    assert len(chain) == MAX_HOPS
    assert len(fake.calls) == MAX_HOPS


def test_resolver_has_short_timeouts(monkeypatch):
    monkeypatch.setattr(dns_client, "_resolver", None)

    resolver = dns_client._get_resolver()

    assert resolver.timeout == dns_client.TIMEOUT
    assert resolver.lifetime == dns_client.LIFETIME
    assert dns_client._get_resolver() is resolver


class AddressResolver:
    """`answers` maps (name, record type) to a list of addresses or an exception."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def resolve(self, name, rdtype, raise_on_no_answer=True):
        self.calls.append((name, rdtype, raise_on_no_answer))
        value = self.answers.get((name, rdtype), [])
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(rrset=value or None)


@pytest.fixture
def addresses(monkeypatch):
    def install(answers):
        fake = AddressResolver(answers)
        monkeypatch.setattr(dns_client, "_get_resolver", lambda: fake)
        return fake

    return install


class TestAddressStatus:
    def test_ipv4_address_resolves(self, addresses):
        fake = addresses({("app.example.com", "A"): ["93.184.216.34"]})

        assert address_status("app.example.com") == "resolves"
        assert fake.calls == [("app.example.com", "A", False)]

    def test_ipv6_only_host_resolves(self, addresses):
        addresses({("v6.example.com", "AAAA"): ["2606:2800:220:1::1"]})

        assert address_status("v6.example.com") == "resolves"

    def test_name_that_does_not_exist(self, addresses):
        addresses({("old.example.com", "A"): dns.resolver.NXDOMAIN()})

        assert address_status("old.example.com") == "nxdomain"

    def test_name_that_exists_without_any_address(self, addresses):
        fake = addresses({})

        assert address_status("dashboard.example.com") == "nodata"
        assert [call[1] for call in fake.calls] == ["A", "AAAA"]

    @pytest.mark.parametrize(
        "error",
        [dns.resolver.LifetimeTimeout(), dns.resolver.NoNameservers(), OSError("down")],
    )
    def test_failed_lookup_is_unknown_and_never_no_address(self, addresses, error):
        addresses({("app.example.com", "A"): error})

        assert address_status("app.example.com") == "unknown"

    def test_failure_on_the_second_lookup_is_unknown(self, addresses):
        addresses({("app.example.com", "AAAA"): dns.resolver.LifetimeTimeout()})

        assert address_status("app.example.com") == "unknown"
