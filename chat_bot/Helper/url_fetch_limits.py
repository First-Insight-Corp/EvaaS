"""SSRF guards for server-side fetches of caller-supplied URLs."""
from __future__ import annotations

import ipaddress
import logging
import multiprocessing
import socket
import time
from dataclasses import dataclass
from typing import Any, Optional, Union
from urllib.parse import urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter

logger = logging.getLogger(__name__)

# Only these strings may cross the process boundary / reach API clients.
# Raw OS, urllib3, TLS, and peer-banner text must never be forwarded.
_CLIENT_SAFE_DOWNLOAD_ERRORS = frozenset(
    {
        "Invalid audio link.",
        "Only https audio links are allowed.",
        "Audio link host is not allowed.",
        "Audio link host could not be resolved.",
        "Audio download timed out.",
        "Failed to download audio file.",
        "Compressed audio downloads are not allowed.",
        "Audio file too large.",
        "Audio download unavailable.",
        "Audio download failed.",
    }
)
_DEFAULT_DOWNLOAD_ERROR = "Audio download failed."


def _client_safe_download_error(exc_or_msg: object) -> str:
    """Map any exception / child payload to a curated client-safe message."""
    if isinstance(exc_or_msg, BaseException):
        text = str(exc_or_msg) if isinstance(exc_or_msg, ValueError) else ""
    else:
        text = str(exc_or_msg or "")
    if text in _CLIENT_SAFE_DOWNLOAD_ERRORS:
        return text
    return _DEFAULT_DOWNLOAD_ERROR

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
# Concurrent downloads hold Django workers; rate limits alone do not cap in-flight.
MAX_TRANSCRIPT_IN_FLIGHT_PER_VISITOR = 1
MAX_TRANSCRIPT_IN_FLIGHT_PER_IP = 2
# Auto-expire abandoned slots (download + Groq + margin).
TRANSCRIPT_IN_FLIGHT_TTL_SECONDS = MAX_DOWNLOAD_SECONDS + 90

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


def _remaining_timeouts(deadline: float) -> tuple[float, float]:
    """Connect/read timeouts that shrink so the wall-clock deadline is honored."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("Audio download timed out.")
    connect = min(float(FETCH_CONNECT_TIMEOUT_SECONDS), remaining)
    read = min(float(FETCH_READ_TIMEOUT_SECONDS), remaining)
    # requests rejects non-positive timeouts.
    connect = max(connect, 0.05)
    read = max(read, 0.05)
    return connect, read


def _download_body(target: SafeHttpsTarget, deadline: float) -> bytes:
    """Fetch body with size caps inside the download child process."""
    session = requests.Session()
    response = None
    try:
        session.mount(
            "https://",
            _PinnedHTTPSAdapter(server_hostname=target.hostname),
        )
        connect, read = _remaining_timeouts(deadline)
        response = session.get(
            target.pinned_url,
            stream=True,
            timeout=(connect, read),
            allow_redirects=False,  # redirects can hop to link-local/metadata
            headers={"Host": target.hostname},
        )
        if time.monotonic() > deadline:
            raise ValueError("Audio download timed out.")
        if response.status_code != 200:
            raise ValueError("Failed to download audio file.")
        # Reject transport compression on attacker-controlled URLs — decoding
        # would happen before download_limited can enforce MAX_DOWNLOAD_BYTES.
        encoding = (response.headers.get("Content-Encoding") or "").strip()
        if encoding and encoding.lower() not in ("identity",):
            raise ValueError("Compressed audio downloads are not allowed.")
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
        # Small reads so the deadline check runs often (slowloris / trickle).
        while True:
            if time.monotonic() > deadline:
                raise ValueError("Audio download timed out.")
            try:
                _, read = _remaining_timeouts(deadline)
                if getattr(response, "raw", None) is not None:
                    response.raw.decode_content = False
                    fp = getattr(response.raw, "fp", None)
                    sock = getattr(fp, "raw", None) if fp is not None else None
                    sock = getattr(sock, "_sock", sock)
                    if sock is not None and hasattr(sock, "settimeout"):
                        sock.settimeout(read)
            except ValueError:
                raise
            except Exception:
                pass
            chunk = response.raw.read(8 * 1024)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > MAX_DOWNLOAD_BYTES:
                raise ValueError("Audio file too large.")
        if time.monotonic() > deadline:
            raise ValueError("Audio download timed out.")
        return bytes(buf)
    finally:
        try:
            if response is not None:
                response.close()
        except Exception:
            pass
        try:
            session.close()
        except Exception:
            pass


def _download_worker(
    hostname: str,
    port: int,
    ip: str,
    pinned_url: str,
    max_seconds: float,
    conn,
) -> None:
    """Child entrypoint — must be module-level for Windows spawn pickling."""
    try:
        target = SafeHttpsTarget(
            hostname=hostname, port=port, ip=ip, pinned_url=pinned_url
        )
        deadline = time.monotonic() + float(max_seconds)
        data = _download_body(target, deadline)
        conn.send(("ok", data))
    except Exception as exc:  # noqa: BLE001 — never forward raw OS/library text
        # Log the real failure server-side; parent/clients get an allowlisted string.
        logger.warning("audio download worker failed: %s", exc.__class__.__name__)
        conn.send(("err", _client_safe_download_error(exc)))
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _kill_download_process(proc) -> None:
    """Terminate then kill — threads cannot interrupt a stuck recv/get."""
    if proc is None or not proc.is_alive():
        return
    try:
        proc.terminate()
    except Exception:
        pass
    proc.join(1.0)
    if proc.is_alive():
        try:
            proc.kill()
        except Exception:
            pass
        proc.join(1.0)


def download_limited(url: str) -> bytes:
    """Stream-download url with per-read timeout, overall deadline, and size cap.

    DNS is resolved once and the TCP/TLS connection is pinned to that IP so a
    second lookup cannot retarget the request (DNS rebinding / parser mismatch).

    The wall-clock budget covers TLS/headers and body reads. Fetch runs in a
    child process so timeout can terminate/kill it — a daemon thread plus
    cross-thread close() cannot interrupt session.get or a locked raw.read
    when a trickling server resets per-recv timeouts forever.

    Untrusted hosts can advertise Content-Encoding bombs. Disable urllib3/requests
    auto-decoding so application size caps apply to wire bytes (CVE-2025-66471 /
    CVE-2025-66418). Prefer a patched urllib3 (>=2.6.0) as well.
    """
    target = resolve_public_https_target(url)
    ctx = multiprocessing.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(
        target=_download_worker,
        args=(
            target.hostname,
            target.port,
            target.ip,
            target.pinned_url,
            float(MAX_DOWNLOAD_SECONDS),
            child_conn,
        ),
    )
    try:
        proc.start()
    except Exception as exc:
        try:
            child_conn.close()
            parent_conn.close()
        except Exception:
            pass
        raise ValueError("Audio download unavailable.") from exc
    child_conn.close()
    msg = None
    try:
        # Hard wall-clock: covers header phase with no connection handle yet.
        if not parent_conn.poll(MAX_DOWNLOAD_SECONDS):
            _kill_download_process(proc)
            raise ValueError("Audio download timed out.")
        try:
            msg = parent_conn.recv()
        except EOFError as exc:
            raise ValueError("Audio download failed.") from exc
    finally:
        try:
            parent_conn.close()
        except Exception:
            pass
        _kill_download_process(proc)

    if not msg or not isinstance(msg, tuple) or len(msg) < 2:
        raise ValueError("Audio download failed.")
    kind, payload = msg[0], msg[1]
    if kind == "ok":
        if not isinstance(payload, (bytes, bytearray)):
            raise ValueError("Audio download failed.")
        data = bytes(payload)
        if len(data) > MAX_DOWNLOAD_BYTES:
            raise ValueError("Audio file too large.")
        return data
    # Re-allowlist: child payloads are untrusted even from our own worker.
    raise ValueError(_client_safe_download_error(payload))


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


def _inflight_keys(visitor_id: str, client_ip: str) -> tuple[str, str]:
    vid = (visitor_id or "").strip() or "unknown"
    ip = (client_ip or "").strip() or "unknown"
    return (f"transcript_inflight:{vid}", f"transcript_inflight_ip:{ip}")


def _acquire_inflight_counter(key: str, limit: int) -> bool:
    """True if a slot was acquired under `limit`."""
    from django.core.cache import cache

    if cache.add(key, 1, timeout=TRANSCRIPT_IN_FLIGHT_TTL_SECONDS):
        return True
    try:
        used = int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, timeout=TRANSCRIPT_IN_FLIGHT_TTL_SECONDS)
        return True
    if used > limit:
        try:
            cache.decr(key)
        except Exception:
            pass
        return False
    return True


def _release_inflight_counter(key: str) -> None:
    from django.core.cache import cache

    try:
        left = int(cache.decr(key))
        if left <= 0:
            cache.delete(key)
    except Exception:
        try:
            cache.delete(key)
        except Exception:
            pass


def transcript_acquire(
    visitor_id: str,
    client_ip: Optional[str] = None,
    request=None,
) -> bool:
    """
    Consume rate-limit + in-flight slots. True if the request may proceed.

    Pair with transcript_release in a finally block so downloads in flight are
    capped (rate limits alone do not free Django workers during slowloris).
    """
    if request is not None and not client_ip:
        from chat_bot.Helper.chat_limits import client_ip_from_request

        client_ip = client_ip_from_request(request)
    ip = (client_ip or "").strip() or "unknown"
    # Rate budget first (does not need release).
    if transcript_rate_limited(visitor_id, client_ip=ip):
        return False
    v_key, ip_key = _inflight_keys(visitor_id, ip)
    if not _acquire_inflight_counter(v_key, MAX_TRANSCRIPT_IN_FLIGHT_PER_VISITOR):
        return False
    if not _acquire_inflight_counter(ip_key, MAX_TRANSCRIPT_IN_FLIGHT_PER_IP):
        _release_inflight_counter(v_key)
        return False
    return True


def transcript_release(
    visitor_id: str,
    client_ip: Optional[str] = None,
    request=None,
) -> None:
    """Release in-flight slots acquired by transcript_acquire."""
    if request is not None and not client_ip:
        from chat_bot.Helper.chat_limits import client_ip_from_request

        client_ip = client_ip_from_request(request)
    ip = (client_ip or "").strip() or "unknown"
    v_key, ip_key = _inflight_keys(visitor_id, ip)
    _release_inflight_counter(v_key)
    _release_inflight_counter(ip_key)
