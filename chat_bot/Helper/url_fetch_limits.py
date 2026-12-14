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

# Guest JWTs are free — bound paid Groq + worker time per visitor.
MAX_TRANSCRIPT_PER_MINUTE = 3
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
    """Stream-download url with per-read timeout, overall deadline, and size cap."""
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
        cl = response.headers.get("Content-Length")
        if cl is not None:
            try:
                if int(cl) > MAX_DOWNLOAD_BYTES:
                    raise ValueError("Audio file too large.")
            except ValueError as e:
                if "too large" in str(e):
                    raise
        buf = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if time.monotonic() > deadline:
                raise ValueError("Audio download timed out.")
            if not chunk:
                continue
            buf.extend(chunk)
            if len(buf) > MAX_DOWNLOAD_BYTES:
                raise ValueError("Audio file too large.")
        if time.monotonic() > deadline:
            raise ValueError("Audio download timed out.")
        return bytes(buf)


def transcript_rate_limited(visitor_id: str) -> bool:
    """True if this visitor should be denied another transcription this minute."""
    from django.core.cache import cache

    key = f"transcript_rate:{visitor_id or 'unknown'}"
    used = int(cache.get(key) or 0)
    if used >= MAX_TRANSCRIPT_PER_MINUTE:
        return True
    cache.set(key, used + 1, timeout=TRANSCRIPT_RATE_WINDOW_SECONDS)
    return False
