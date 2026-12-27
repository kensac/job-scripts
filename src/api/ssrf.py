"""Keep a URL a person supplies from reaching a private address.

A user-configured model endpoint or a fetched URL is checked to resolve only
to public addresses, and safe_async_client pins each connection to the
address that was checked, so a DNS answer cannot change between the check and
the request.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import httpx

_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class NonPublicAddress(ValueError):
    """The host resolved, and to an address this server must not reach. A
    ValueError so every caller that catches resolution failures still does;
    one that tells the two apart (a mail host refused, not unreachable)
    catches this first."""


def _addr_ok(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        return False
    return not (addr.version == 4 and addr in _CGNAT)


def validate_base_url(url: str) -> str | None:
    """Static checks on a user-supplied base URL. Returns an error or None."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return "base_url must use https"
    host = parsed.hostname
    if not host:
        return "base_url has no hostname"
    if parsed.username or parsed.password:
        return "base_url must not contain credentials"
    try:
        ipaddress.ip_address(host)
        return "base_url must use a hostname, not an IP address"
    except ValueError:
        pass
    if "." not in host or host.endswith("."):
        return "base_url hostname must be a public DNS name"
    return None


def resolve_public_ips(host: str) -> list[str]:
    """Resolves host and returns every address, IPv4 first; raises ValueError
    if any resolved address is private/loopback/link-local/CGNAT/reserved.

    IPv4 first because a host without an IPv6 route fails to connect to an
    IPv6 address that sorts first as a string, and a caller that can try
    several addresses tries them in this order."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"could not resolve {host}: {exc}") from exc
    ips = {str(info[4][0]) for info in infos}
    if not ips:
        raise ValueError(f"no addresses for {host}")
    for ip in ips:
        if not _addr_ok(ip):
            raise NonPublicAddress(f"{host} resolves to a non-public address")
    return sorted(ips, key=lambda ip: (":" in ip, ip))


def resolve_public_ip(host: str) -> str:
    """Resolves host and returns the first address resolve_public_ips orders,
    so an IPv4 one when the host has any; raises ValueError if any resolved
    address is private/loopback/link-local/CGNAT/reserved."""
    return resolve_public_ips(host)[0]


def validate_public_url(url: str) -> str | None:
    """Static checks on a URL we are about to FETCH. Returns an error or None.

    Looser than validate_base_url - job postings legitimately live on http as
    well as https - but it still refuses credentials, bare IPs, and anything
    whose hostname is not a public DNS name. Pair it with resolve_public_ip to
    catch a name that points somewhere internal.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return "url must be http or https"
    host = parsed.hostname
    if not host:
        return "url has no hostname"
    if parsed.username or parsed.password:
        return "url must not contain credentials"
    try:
        addr = ipaddress.ip_address(host)
        return None if _addr_ok(str(addr)) else "url points at a non-public address"
    except ValueError:
        pass
    if "." not in host or host.endswith("."):
        return "url hostname must be a public DNS name"
    return None


def public_url_error(url: str) -> str | None:
    """validate_public_url plus a DNS check. Blocking - call it off-thread."""
    error = validate_public_url(url)
    if error:
        return error
    host = urlparse(url).hostname or ""
    try:
        resolve_public_ip(host)
    except ValueError as exc:
        return str(exc)
    return None


class PinnedPublicTransport(httpx.AsyncHTTPTransport):
    """Re-resolves and validates the destination on every request, then connects
    to the validated IP (keeping Host + SNI on the original name) so a DNS
    rebind between validation and connect cannot redirect the request into the
    internal network."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        error = validate_base_url(str(request.url))
        if error:
            raise httpx.RequestError(f"blocked base_url: {error}", request=request)
        ip = await asyncio.to_thread(resolve_public_ip, host)
        request.headers["Host"] = request.url.netloc.decode("ascii")
        request.extensions["sni_hostname"] = host
        request.url = request.url.copy_with(host=ip)
        return await super().handle_async_request(request)


def safe_async_client() -> httpx.AsyncClient:
    """An httpx client whose every connection is pinned to a public address.

    httpx only. The anthropic client (1.4.0 and later) refuses an httpx
    transport and takes httpx2, so this helper cannot be handed to the
    Anthropic wire. Today that costs nothing: that wire never takes a
    user-supplied base_url, so it only reaches the library's own endpoint,
    and this helper guards the one place a user url is honoured
    (openai_compatible). The day an Anthropic-wire provider is given a
    user-settable base_url, it needs an httpx2 twin of this pinning first;
    dropping the pinning to make the client construct is how the SSRF
    control would get removed by someone fixing a type error.
    """
    return httpx.AsyncClient(transport=PinnedPublicTransport())
