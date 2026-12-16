"""SSRF guards for server-side fetches of caller-supplied URLs."""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass
from typing import Optional, Union
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter

MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024  # 15 MiB
# Per-socket read/connect; overall wall clock is capped separately (slowloris).
FETCH_CONNECT_TIMEOUT_SECONDS = 5
FETCH_READ_TIMEOUT_SECONDS = 5
MAX_DOWNLOAD_SECONDS = 20
ALLOWED_SCHEMES = frozenset({"https"})

# Guest JWTs are free / remintable — bound paid Groq + worker time per visitor AND IP.
MAX_TRANSCRIPT_PER_MINUTE = 3
MAX_TRANSCRIPT_PER_IP_PER_MINUTE = 10
TRANSCRIPT_RATE_WINDOW_SECONDS = 60

# Explicit non-global networks `ipaddress` flags miss on some Python versions
# (notably CGNAT 100.64.0.0/10).
_BLOCKED_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",  # RFC 6598 shared address space / CGNAT
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "255.255.255.255/32",
        "::/128",
        "::1/128",
        "::ffff:0:0/96",  # IPv4-mapped — checked after unwrap too
        "64:ff9b::/96",
        "100::/64",
        "2001::/23",
        "2001:db8::/32",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)


def _is_blocked_ip(ip: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> bool:
    """True if this address must never be fetched server-side."""
    # Unwrap IPv4-mapped IPv6 so ::ffff:127.0.0.1 is treated as loopback.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (hasattr(ip, "is_global") and not ip.is_global)
    ):
        return True
    for net in _BLOCKED_NETWORKS:
        try:
            if ip in net:
                return True
        except TypeError:
            # IPv4 vs IPv6 network mismatch
            continue
    return False


@dataclass(frozen=True)
class SafeHttpsTarget:
    """Single parse + single DNS result used for both policy and connect."""

    hostname: str
    port: int
    ip: str
    pinned_url: str


class _PinnedHTTPSAdapter(HTTPAdapter):
    """Connect to a pre-resolved IP while presenting the original hostname for TLS."""

    def __init__(self, server_hostname: str, **kwargs):
        self._server_hostname = server_hostname
        super().__init__(**kwargs)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["server_hostname"] = self._server_hostname
        pool_kwargs["assert_hostname"] = self._server_hostname
        return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


def _split_https_url(url: str):
    if not url or not isinstance(url, str) or len(url) > 2048:
        raise ValueError("Invalid audio link.")
    try:
        parsed = urlsplit(url.strip())
    except Exception as exc:
        raise ValueError("Invalid audio link.") from exc
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise ValueError("Only https audio links are allowed.")
    if parsed.username or parsed.password:
        raise ValueError("Invalid audio link.")
    host = parsed.hostname
    if not host:
        raise ValueError("Invalid audio link.")
    port = parsed.port or 443
    if port <= 0 or port > 65535:
        raise ValueError("Invalid audio link.")
    return parsed, host, port


def _resolve_checked_ips(host: str, port: int) -> list[str]:
    # Literal IP — no DNS; still subject to the blocklist.
    try:
        literal = ipaddress.ip_address(host)
        if _is_blocked_ip(literal):
            raise ValueError("Audio link host is not allowed.")
        return [str(literal)]
    except ValueError as exc:
        if "not allowed" in str(exc):
            raise
        # Not a literal IP — resolve once.
        pass
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError("Audio link host could not be resolved.") from exc
    if not infos:
        raise ValueError("Audio link host could not be resolved.")
    ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        ip_str = info[4][0]
        if ip_str in seen:
            continue
        seen.add(ip_str)
        try:
            addr = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise ValueError("Audio link host is not allowed.") from exc
        if _is_blocked_ip(addr):
            raise ValueError("Audio link host is not allowed.")
        ips.append(ip_str)
    if not ips:
        raise ValueError("Audio link host could not be resolved.")
    return ips


def resolve_public_https_target(url: str) -> SafeHttpsTarget:
    """
    Parse once, resolve DNS once, and return a pinned https URL that uses that IP.

    Callers must fetch `pinned_url` with Host/SNI = `hostname` so the checked
    address is the one the server connects to (no second lookup / parser).
    """
    parsed, host, port = _split_https_url(url)
    ips = _resolve_checked_ips(host, port)
    # Pin the first validated address — never re-resolve at request time.
    pinned_ip = ips[0]
    addr = ipaddress.ip_address(pinned_ip)
    if addr.version == 6:
        netloc = f"[{pinned_ip}]:{port}"
    else:
        netloc = f"{pinned_ip}:{port}"
    # Fragment dropped; path/query preserved. Connect uses IP netloc only.
    pinned_url = urlunsplit(
        (parsed.scheme, netloc, parsed.path or "/", parsed.query, "")
    )
    return SafeHttpsTarget(
        hostname=host,
        port=port,
        ip=pinned_ip,
        pinned_url=pinned_url,
    )


def validate_public_https_url(url: str) -> Optional[str]:
    """
    Return an error message if url is unsafe to fetch; else None.
    Blocks non-HTTPS, credentials-in-URL, and hosts that resolve to non-public IPs.
    """
    try:
        resolve_public_https_target(url)
    except ValueError as exc:
        msg = str(exc).strip() or "Invalid audio link."
        return msg
    return None


def download_limited(url: str) -> bytes:
    """Stream-download url with per-read timeout, overall deadline, and size cap.

    DNS is resolved once and the TCP/TLS connection is pinned to that IP so a
    second lookup cannot retarget the request (DNS rebinding / parser mismatch).

    Untrusted hosts can advertise Content-Encoding bombs. Disable urllib3/requests
    auto-decoding so application size caps apply to wire bytes (CVE-2025-66471 /
    CVE-2025-66418). Prefer a patched urllib3 (>=2.6.0) as well.
    """
    target = resolve_public_https_target(url)
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
    session = requests.Session()
    session.mount(
        "https://",
        _PinnedHTTPSAdapter(server_hostname=target.hostname),
    )
    with session.get(
        target.pinned_url,
        stream=True,
        timeout=(FETCH_CONNECT_TIMEOUT_SECONDS, FETCH_READ_TIMEOUT_SECONDS),
        allow_redirects=False,  # redirects can hop to link-local/metadata
        headers={"Host": target.hostname},
    ) as response:
        if response.status_code != 200:
            raise ValueError("Failed to download audio file.")
        # Reject transport compression on attacker-controlled URLs — decoding
        # would happen before download_limited can enforce MAX_DOWNLOAD_BYTES.
        encoding = (response.headers.get("Content-Encoding") or "").strip()
        if encoding and encoding.lower() not in ("identity",):
            raise ValueError("Compressed audio downloads are not allowed.")
        # Defense in depth if a proxy still injects encoding.
        if getattr(response, "raw", None) is not None:
            response.raw.decode_content = False
        cl = response.headers.get("Content-Length")
        if cl is not None:
            try:
                if int(cl) > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Audio file too large.")
            except ValueError as e:
                if "too large" in str(e):
                    raise
        buf = bytearray()
        # iter_content(decode_unicode=False) still may decode content-encoding
        # unless raw.decode_content is False; read via raw to be sure.
        while True:
            if time.monotonic() > deadline:
                raise ValueError("Audio download timed out.")
            chunk = response.raw.read(64 * 1024)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > MAX_DOWNLOAD_BYTES:
                raise ValueError("Audio file too large.")
        if time.monotonic() > deadline:
            raise ValueError("Audio download timed out.")
        return bytes(buf)


def _atomic_rate_bump(key: str, limit: int, window: int) -> bool:
    """
    Atomically consume one slot. True if this key is over `limit`.

    get+set races let concurrent requests all see the old count and exceed the
    budget; add+incr serializes the counter.
    """
    from django.core.cache import cache

    if cache.add(key, 1, timeout=window):
        return False
    try:
        used = int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, timeout=window)
        return False
    return used > limit


def transcript_rate_limited(
    visitor_id: str,
    client_ip: Optional[str] = None,
    request=None,
) -> bool:
    """
    True if transcription should be denied this minute.

    visitor_id alone is insufficient — AnonymousTokenView remints freely — so
    also enforce a per-IP budget with an atomic counter.
    """
    if request is not None and not client_ip:
        from chat_bot.Helper.chat_limits import client_ip_from_request

        client_ip = client_ip_from_request(request)
    if _atomic_rate_bump(
        f"transcript_rate:{visitor_id or 'unknown'}",
        MAX_TRANSCRIPT_PER_MINUTE,
        TRANSCRIPT_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _atomic_rate_bump(
        f"transcript_rate_ip:{ip}",
        MAX_TRANSCRIPT_PER_IP_PER_MINUTE,
        TRANSCRIPT_RATE_WINDOW_SECONDS,
    )
