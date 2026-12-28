# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
import ipaddress
import socket
from urllib.parse import urlparse


# Networks that must never be reachable as an outbound request target but which
# the stdlib ``ipaddress`` flags (is_private/is_loopback/...) do NOT reliably
# classify on every Python version. Listed explicitly so the verdict is
# identical and fail-closed across Python 3.9 – 3.14 (Hangar ships on 3.12,
# where e.g. 100.64.0.0/10 is neither is_private nor is_global).
_BLOCKED_NETWORKS = [
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/8",  # "this host on this network" (RFC 1122) / unspecified block
        "100.64.0.0/10",  # carrier-grade NAT / shared address space (RFC 6598)
        "169.254.0.0/16",  # link-local (incl. cloud metadata 169.254.169.254)
        "255.255.255.255/32",  # limited broadcast
        "::ffff:0:0/96",  # IPv4-mapped IPv6
        "64:ff9b::/96",  # NAT64 well-known prefix (RFC 6052)
        "64:ff9b:1::/48",  # NAT64 local-use prefix (RFC 8215)
        "2002::/16",  # 6to4
        "2001::/32",  # Teredo
        "fec0::/10",  # deprecated IPv6 site-local
    )
]


def _embedded_ipv4(ip):
    """
    Yield any IPv4 address embedded inside an IPv6 transition address.

    An attacker who controls a hostname's AAAA record can point it at an IPv6
    address that the network transparently translates to an internal IPv4
    target (e.g. ``::ffff:169.254.169.254``, ``64:ff9b::7f00:1`` → 127.0.0.1,
    6to4, Teredo). The embedded IPv4 is what the packet ultimately reaches, so
    it must be validated too — we cannot trust the interpreter to classify the
    outer IPv6 address consistently across versions.
    """
    if ip.version != 6:
        return

    if ip.ipv4_mapped is not None:
        yield ip.ipv4_mapped

    if ip.sixtofour is not None:
        yield ip.sixtofour

    teredo = ip.teredo
    if teredo is not None:
        # (server_ipv4, client_ipv4)
        yield teredo[0]
        yield teredo[1]

    # NAT64 well-known prefix (64:ff9b::/96): the low 32 bits embed the IPv4.
    # The local-use prefix 64:ff9b:1::/48 uses a different (length-dependent)
    # embedding per RFC 6052, so it is not decoded here — it is blocked wholesale
    # via _BLOCKED_NETWORKS instead.
    if ip in ipaddress.ip_network("64:ff9b::/96"):
        yield ipaddress.ip_address(int(ip) & 0xFFFFFFFF)


def is_blocked_ip(ip):
    """
    Return ``True`` if ``ip`` (an ``ipaddress`` address object) should never be
    used as an outbound request target (SSRF protection).

    Blocks private, loopback, reserved, link-local, multicast and unspecified
    ranges; an explicit deny-list of networks the stdlib misclassifies on some
    Python versions; and recurses into IPv4 addresses embedded in IPv6
    transition formats. Fails closed: anything it cannot positively clear is
    treated as blocked.
    """
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_reserved
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
    ):
        return True

    if any(ip.version == net.version and ip in net for net in _BLOCKED_NETWORKS):
        return True

    for embedded in _embedded_ipv4(ip):
        if is_blocked_ip(embedded):
            return True

    return False


def _is_allowed_ip(ip, allowed_ips):
    """Return True if ``ip`` falls inside an operator-trusted allowlist network."""
    return bool(allowed_ips) and any(
        net.version == ip.version and ip in net for net in allowed_ips
    )


class HostnameResolutionError(ValueError):
    """The hostname has no address right now, which says nothing about whether it is allowed.

    Fork (see FORK.md): a ValueError like every other refusal here, so a caller
    that does not tell them apart behaves as before.
    """


def resolve_and_validate(hostname, allowed_ips=None, require_safe=True):
    """
    Resolve ``hostname`` and (when ``require_safe``) ensure every resolved
    address is a safe outbound target, returning the list of resolved IP
    strings (in resolver order, de-duplicated).

    The returned list is intended to be *pinned* for the actual connection
    (connect to the IP literal so no second DNS lookup occurs), which is what
    closes the DNS-rebinding TOCTOU.

    Args:
        hostname: The hostname (or IP literal) to resolve.
        allowed_ips: Optional list of ``ipaddress.ip_network`` objects. IPs
                     inside these networks are permitted even if otherwise
                     blocked (operator-trusted internal targets).
        require_safe: When ``True`` (default) every resolved IP is checked and a
                     blocked/internal address raises. When ``False`` the host is
                     already operator-trusted (e.g. a WEBHOOK_ALLOWED_HOSTS
                     entry) so the block check is skipped — but resolution still
                     happens so the connection can be pinned (pinning prevents
                     rebinding even for trusted hosts).

    Returns:
        list[str]: The resolved IP addresses to which a connection may be
        pinned.

    Raises:
        HostnameResolutionError: If the lookup of the hostname fails.
        ValueError: If the hostname is malformed or (when ``require_safe``)
        any resolved address is a blocked/internal target not covered by
        ``allowed_ips``.
    """
    try:
        addr_info = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise HostnameResolutionError("Hostname could not be resolved")
    except UnicodeError:
        # UnicodeError covers IDNA encoding/normalisation failures, which
        # getaddrinfo raises before the address lookup for malformed hostnames.
        raise ValueError("Hostname could not be resolved")

    if not addr_info:
        raise ValueError("No IP addresses found for the hostname")

    validated = []
    for addr in addr_info:
        # Strip any IPv6 zone id (e.g. ``fe80::1%eth0``) before parsing.
        ip_str = addr[4][0].split("%")[0]
        ip = ipaddress.ip_address(ip_str)
        if require_safe and not _is_allowed_ip(ip, allowed_ips) and is_blocked_ip(ip):
            raise ValueError("Access to private/internal networks is not allowed")
        if ip_str not in validated:
            validated.append(ip_str)

    return validated


def validate_url(url, allowed_ips=None, allowed_hosts=None):
    """
    Validate that a URL doesn't resolve to a private/internal IP address (SSRF protection).

    Note: this validates at a point in time. To defeat DNS-rebinding (TOCTOU),
    the actual request must be pinned to the validated IP — see
    ``plane.utils.url_security.pinned_fetch``.

    Args:
        url: The URL to validate.
        allowed_ips: Optional list of ipaddress.ip_network objects. IPs falling within
                     these networks are permitted even if they are private/loopback/reserved.
                     Typically sourced from the WEBHOOK_ALLOWED_IPS setting.
        allowed_hosts: Optional iterable of hostnames that bypass IP-based blocking
                       (exact, case-insensitive match against the URL hostname).
                       Typically sourced from the WEBHOOK_ALLOWED_HOSTS setting and
                       used for trusted internal services (e.g. Silo) whose IPs are
                       dynamic in containerised deployments.

    Raises:
        ValueError: If the URL is invalid or resolves to a blocked IP.
    """
    parsed = urlparse(url)
    hostname = parsed.hostname

    if not hostname:
        raise ValueError("Invalid URL: No hostname found")

    if parsed.scheme not in ("http", "https"):
        raise ValueError("Invalid URL scheme. Only HTTP and HTTPS are allowed")

    normalized_host = hostname.rstrip(".").lower()
    if allowed_hosts and normalized_host in {
        (h or "").rstrip(".").lower() for h in allowed_hosts if h
    }:
        return

    resolve_and_validate(hostname, allowed_ips=allowed_ips)


# Fork (see FORK.md row 226): one reading of the client address for request
# logs, API activity logs, session and sign-in records, the CSP report cap and
# every DRF throttle, so they all name the same address.
#
# X-Forwarded-For is a list each proxy appends to; NUM_PROXIES (settings/
# common.py, 0 through 10) says how many proxies in front of the API append to
# it, and the entry is chosen by its position counted from the right, as DRF
# does:
#
# - 0: the TCP peer (REMOTE_ADDR); the header is ignored.
# - N: the entry N places from the right. A header with fewer than N entries
#   gives its first entry, which is then one the client may have written: N
#   must match the chain.
# - unset: the recorded address is the rightmost entry. The throttle key keeps
#   DRF's unset behaviour, the whole header, because a default count would key
#   every client behind an unexpected proxy on that proxy and share one
#   sign-in budget among them (FORK.md row 220); production logs a SECURITY
#   warning for this case.
#
# Only the rightmost entries, one per proxy that appends, come from
# infrastructure; everything to their left is what the client sent, because a
# proxy that appends keeps the entries it received. An API port reachable
# without such a proxy lets the client write every entry.
#
# An entry may carry a port (``ip:port``, ``[v6]:port``, port 1 to 65535);
# brackets enclose only an IPv6 address. A recorded address is a plain IPv4 or
# IPv6 address (no scope ID, an IPv4-mapped IPv6 address as IPv4), at most 39
# characters, so it fits every column that stores one. When the chosen entry is
# not an address, a recorded address falls back to REMOTE_ADDR, but a throttle
# key never does: behind a proxy that would put every client in the proxy's
# one bucket.
#
# Fork (see FORK.md row 227): every value read from the request is cut to a
# fixed length before any per-character work, and a per-address budget key
# (every throttle, the CSP report cap) names an IPv6 client by its
# THROTTLE_IPV6_PREFIX network (default /64); IPv4 stays per address. Recorded
# addresses keep the full address.

# NUM_PROXIES is at most 10, so the eleven rightmost entries are all that can
# ever be read; a long header is not split in full.
_MAX_FORWARDED_ENTRIES = 11
# The longest entry kept as a throttle key when it is not an address.
_MAX_THROTTLE_ENTRY_LENGTH = 64
# The longest entry parsed as an address: a bracketed IPv6 address with a
# scope ID and a port is well within it.
_MAX_ADDRESS_ENTRY_LENGTH = 64
# The longest raw value (an entry with surrounding whitespace, or REMOTE_ADDR)
# looked at in any way; anything longer is not an address.
_MAX_RAW_ENTRY_LENGTH = _MAX_ADDRESS_ENTRY_LENGTH * 4
# The part of X-Forwarded-For that is read: its rightmost characters, enough
# for the eleven readable entries at their longest raw length. Proxies append
# on the right, so cutting from the left never drops an entry a proxy wrote.
_MAX_FORWARDED_HEADER_LENGTH = _MAX_FORWARDED_ENTRIES * (_MAX_RAW_ENTRY_LENGTH + 1)
# The IPv6 prefix a per-address budget is keyed on when the setting is absent
# or invalid; settings/common.py refuses an invalid THROTTLE_IPV6_PREFIX.
_DEFAULT_THROTTLE_IPV6_PREFIX = 64
_MIN_THROTTLE_IPV6_PREFIX = 48
# The throttle key when X-Forwarded-For is present but its readable part is
# blank: a fixed token, never REMOTE_ADDR (behind a proxy, the proxy's address).
_BLANK_FORWARDED_KEY = "xff:"


def _is_port(value):
    return 1 <= len(value) <= 5 and value.isascii() and value.isdigit() and 1 <= int(value) <= 65535


def _host_part(candidate):
    """The address part of ``addr``, ``addr:port``, ``[v6]`` or ``[v6]:port``.

    Returns ``(host, bracketed)``, or ``(None, False)`` when the form is not
    one of these. Plain string operations, no regular expression: the input is
    bounded by the caller and parsed in one pass.
    """
    if candidate.startswith("["):
        inner, closed, rest = candidate[1:].partition("]")
        if not closed or (rest and not (rest[:1] == ":" and _is_port(rest[1:]))):
            return None, False
        return inner, True
    if candidate.count(":") == 1:
        host, _, port = candidate.partition(":")
        return (host, False) if _is_port(port) else (None, False)
    return candidate, False


def _ip_or_empty(value):
    """``value`` as a plain canonical IP address string, or "" when it is not one.

    Accepts a bare address, ``ipv4:port``, ``[ipv6]`` and ``[ipv6]:port``.
    A scope ID is dropped and an IPv4-mapped IPv6 address becomes IPv4.
    """
    if not isinstance(value, str):
        return ""
    if not value or len(value) > _MAX_RAW_ENTRY_LENGTH:
        return ""
    candidate = value.strip()
    if not candidate or len(candidate) > _MAX_ADDRESS_ENTRY_LENGTH:
        return ""
    candidate, bracketed = _host_part(candidate)
    if not candidate:
        return ""
    candidate = candidate.partition("%")[0]
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return ""
    if bracketed and address.version != 6:
        return ""
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.compressed


def _num_proxies():
    """The validated NUM_PROXIES (an int from 0 to 10), or None when unset."""
    # Imported here: DRF's settings read Django settings on first access.
    from rest_framework.settings import api_settings

    value = api_settings.NUM_PROXIES
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 10:
        # settings/common.py refuses anything else at startup; a value set
        # another way is treated as unset rather than trusted.
        return None
    return value


def _throttle_ipv6_prefix():
    """The validated THROTTLE_IPV6_PREFIX (an int from 48 to 128), else 64."""
    from django.conf import settings

    value = getattr(settings, "THROTTLE_IPV6_PREFIX", _DEFAULT_THROTTLE_IPV6_PREFIX)
    if isinstance(value, bool) or not isinstance(value, int) or not _MIN_THROTTLE_IPV6_PREFIX <= value <= 128:
        # settings/common.py refuses anything else at startup.
        return _DEFAULT_THROTTLE_IPV6_PREFIX
    return value


def _forwarded_header(request):
    """X-Forwarded-For cut to its rightmost characters ("" when empty), or None when absent."""
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if not isinstance(forwarded_for, str):
        return None
    return forwarded_for[-_MAX_FORWARDED_HEADER_LENGTH:]


def _forwarded_entry(forwarded_for, from_right):
    """The entry ``from_right`` places from the end of the header (1 = last).

    With fewer entries than that, the first entry, as DRF does.
    """
    entries = forwarded_for.rsplit(",", _MAX_FORWARDED_ENTRIES)
    return entries[-min(from_right, len(entries))]


def _selected_entry(request):
    """The header entry NUM_PROXIES selects, or None when the peer is used instead."""
    forwarded_for = _forwarded_header(request)
    num_proxies = _num_proxies()
    if num_proxies == 0 or forwarded_for is None or not forwarded_for.strip():
        return None
    return _forwarded_entry(forwarded_for, num_proxies if num_proxies is not None else 1)


def get_client_ip(request):
    """The client address as a plain canonical IP string, or "" when none is valid.

    Used for request logs, API activity logs, session device records, last
    sign-in and sign-out addresses, security key use and the CSP report cap.
    An entry that is not an address falls back to REMOTE_ADDR.
    """
    remote_addr = _ip_or_empty(request.META.get("REMOTE_ADDR"))
    entry = _selected_entry(request)
    if entry is None:
        return remote_addr
    return _ip_or_empty(entry) or remote_addr


# Bound for a recorded User-Agent; the API request log and runner records use the same.
MAX_USER_AGENT_LENGTH = 512


def get_user_agent(request):
    """The request's User-Agent as recorded on sign-in: stripped, at most
    MAX_USER_AGENT_LENGTH characters, and "" when the header is missing.

    The sign-in columns are NOT NULL, so a missing header is never written as None.
    """
    return (request.META.get("HTTP_USER_AGENT") or "").strip()[:MAX_USER_AGENT_LENGTH]


def get_peer_ip(request):
    """The TCP peer (REMOTE_ADDR) as a plain canonical IP string, or ""."""
    return _ip_or_empty(request.META.get("REMOTE_ADDR"))


def budget_address_key(address):
    """The per-address budget key for a client address, or "" when it is not one.

    IPv4 (an IPv4-mapped IPv6 address included) is keyed per address. IPv6 is
    keyed on its THROTTLE_IPV6_PREFIX network, written ``<network>/<length>``,
    because one client usually holds a whole /64. A Teredo address
    (2001::/32) is keyed on all 128 bits: its upper 64 bits name the Teredo
    server, shared by every client of that server. Only for budget keys: a
    recorded address keeps the full address from get_client_ip.
    """
    address = _ip_or_empty(address)
    if not address:
        return ""
    parsed = ipaddress.ip_address(address)
    if parsed.version == 4:
        return address
    prefix = 128 if parsed.teredo is not None else _throttle_ipv6_prefix()
    return ipaddress.ip_network((parsed, prefix), strict=False).compressed


def _peer_throttle_ident(request):
    """The throttle key for the TCP peer: its budget key, else REMOTE_ADDR as given."""
    return budget_address_key(request.META.get("REMOTE_ADDR")) or request.META.get("REMOTE_ADDR") or ""


def throttle_ident(request):
    """The key every DRF throttle uses for the client address.

    Without the header, or with NUM_PROXIES 0, REMOTE_ADDR's budget key. With
    the header present but its readable part blank, the fixed key ``xff:``.
    Otherwise, NUM_PROXIES unset: DRF's own key, the whole X-Forwarded-For
    header (its readable rightmost part) without whitespace. Set: the selected
    entry's budget key (an IPv6 address by its prefix); when that entry is not
    an address, the trimmed entry itself (bounded). Never REMOTE_ADDR while the
    header is read: behind a proxy that is the proxy's address, shared by
    every client.
    """
    num_proxies = _num_proxies()
    forwarded_for = _forwarded_header(request)
    if num_proxies == 0 or forwarded_for is None:
        return _peer_throttle_ident(request)
    if not forwarded_for.strip():
        return _BLANK_FORWARDED_KEY
    if num_proxies is None:
        return "".join(forwarded_for.split())
    entry = _forwarded_entry(forwarded_for, num_proxies)
    address = budget_address_key(entry)
    if address:
        return address
    # Not an address: key on what the trusted proxy wrote, made safe for a
    # cache key (printable, no whitespace, bounded). The entry is cut before
    # it is filtered.
    bounded = entry[:_MAX_RAW_ENTRY_LENGTH]
    unparsed = "".join(character for character in bounded if character.isprintable() and not character.isspace())
    return "xff:" + unparsed[:_MAX_THROTTLE_ENTRY_LENGTH]


def throttle_get_ident(throttle, request):
    """``BaseThrottle.get_ident`` for every throttle; installed in AuthConfig.ready."""
    return throttle_ident(request)
