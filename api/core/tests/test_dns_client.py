"""CNAME lookup: how the chain is followed and that a failed lookup never raises.
The resolver is replaced by a fake, no DNS question leaves the machine."""
from types import SimpleNamespace

import dns.exception
import dns.resolver
import pytest

from core.clients import dns_client
from core.clients.dns_client import MAX_HOPS, cname_chain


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
