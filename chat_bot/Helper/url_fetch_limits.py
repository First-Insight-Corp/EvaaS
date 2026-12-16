"""SSRF guards for server-side fetches of caller-supplied URLs."""
from __future__ import annotations

import ipaddress
import socket
import time
from typing import Optional
from urllib.parse import urlparse

import requests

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


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_https_url(url: str) -> Optional[str]:
    """
    Return an error message if url is unsafe to fetch; else None.
    Blocks non-HTTPS, credentials-in-URL, and hosts that resolve to non-public IPs.
    """
    if not url or not isinstance(url, str) or len(url) > 2048:
        return "Invalid audio link."
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return "Invalid audio link."
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        return "Only https audio links are allowed."
    if parsed.username or parsed.password:
        return "Invalid audio link."
    host = parsed.hostname
    if not host:
        return "Invalid audio link."
    # Literal IP in the URL
    try:
        if _is_blocked_ip(ipaddress.ip_address(host)):
            return "Audio link host is not allowed."
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return "Audio link host could not be resolved."
    if not infos:
        return "Audio link host could not be resolved."
    for info in infos:
        ip_str = info[4][0]
        try:
            if _is_blocked_ip(ipaddress.ip_address(ip_str)):
                return "Audio link host is not allowed."
        except ValueError:
            return "Audio link host is not allowed."
    return None


def download_limited(url: str) -> bytes:
    """Stream-download url with per-read timeout, overall deadline, and size cap.

    Untrusted hosts can advertise Content-Encoding bombs. Disable urllib3/requests
    auto-decoding so application size caps apply to wire bytes (CVE-2025-66471 /
    CVE-2025-66418). Prefer a patched urllib3 (>=2.6.0) as well.
    """
    err = validate_public_https_url(url)
    if err:
        raise ValueError(err)
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
    with requests.get(
        url,
        stream=True,
        timeout=(FETCH_CONNECT_TIMEOUT_SECONDS, FETCH_READ_TIMEOUT_SECONDS),
        allow_redirects=False,  # redirects can hop to link-local/metadata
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
