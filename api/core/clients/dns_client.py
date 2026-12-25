"""Reads where a hostname points in DNS.

A CNAME is the name a host is an alias for, such as `shop.example.com`
pointing at `shops.myshopify.com`. The chain is kept for every host, also one
that no longer resolves: an alias left pointing at a service that is gone is
what a sub-domain takeover check looks for.

Only DNS questions are sent, to the machine's own resolver. Nothing is sent to
the names in the answers. The answers are untrusted text.
"""
from logging import getLogger

import dns.exception
import dns.resolver

logger = getLogger(__name__)

# Aliases followed for one host. A longer chain is cut here, which also ends a loop.
MAX_HOPS = 8

# Seconds for one question, and for one question with its retries.
TIMEOUT = 2
LIFETIME = 4

_resolver = None


def _get_resolver():
    """The shared resolver, made on first use from the system DNS settings"""
    global _resolver
    if _resolver is None:
        resolver = dns.resolver.Resolver()
        resolver.timeout = TIMEOUT
        resolver.lifetime = LIFETIME
        _resolver = resolver
    return _resolver


def cname_chain(host: str) -> list[str]:
    """The names the host is an alias for, in order. Empty when it has no CNAME.

    Never raises. A lookup that fails (no such name, timeout, no resolver)
    ends the chain, and what was found before it is returned.
    """
    chain = []
    seen = {host.rstrip(".").lower()}
    name = host

    for _ in range(MAX_HOPS):
        try:
            answer = _get_resolver().resolve(name, "CNAME")
        except (dns.exception.DNSException, OSError, ValueError):
            break

        if not len(answer):
            break

        target = answer[0].target.to_text().rstrip(".").lower()
        if not target or target in seen:
            break

        chain.append(target)
        seen.add(target)
        name = target

    return chain


# What address_status can say about a name.
RESOLVES = "resolves"
NXDOMAIN = "nxdomain"
NODATA = "nodata"
UNKNOWN = "unknown"


def address_status(host: str) -> str:
    """Whether the host ends at an address, following its aliases

    Returns:
        resolves: the host has an IPv4 or IPv6 address
        nxdomain: the host, or the name its alias chain ends at, does not exist
        nodata: the name exists but has no address of either kind
        unknown: the lookup failed (timeout, server failure). Never read
            this as "no address": a resolver problem is not a dangling record.

    Never raises.
    """
    for record_type in ("A", "AAAA"):
        try:
            answer = _get_resolver().resolve(host, record_type, raise_on_no_answer=False)
        except dns.resolver.NXDOMAIN:
            return NXDOMAIN
        except (dns.exception.DNSException, OSError, ValueError):
            return UNKNOWN

        if answer.rrset is not None and len(answer.rrset):
            return RESOLVES

    return NODATA
