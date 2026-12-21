"""Fails if generate_transcript lacks SSRF guards, overall download deadline, or throttle."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.url_fetch_limits import (  # noqa: E402
    MAX_DOWNLOAD_SECONDS,
    _is_blocked_ip,
    resolve_public_https_target,
    validate_public_https_url,
)
import ipaddress

assert validate_public_https_url("http://example.com/a.mp3") is not None
assert validate_public_https_url("https://127.0.0.1/a.mp3") is not None
assert validate_public_https_url("https://169.254.169.254/latest") is not None
assert validate_public_https_url("https://192.168.1.1/a.mp3") is not None
assert validate_public_https_url("https://localhost/a.mp3") is not None
assert validate_public_https_url("ftp://example.com/a.mp3") is not None
assert validate_public_https_url("https://user:pass@example.com/a.mp3") is not None
assert validate_public_https_url("") is not None
# CGNAT / shared address space must be blocked (missed by some ipaddress flags).
assert validate_public_https_url("https://100.64.0.1/a.mp3") is not None
assert _is_blocked_ip(ipaddress.ip_address("100.64.1.50"))
assert _is_blocked_ip(ipaddress.ip_address("::ffff:127.0.0.1"))

# Literal public IP pins to itself (same parser path as hostname fetches).
pinned = resolve_public_https_target("https://1.1.1.1/audio.mp3?x=1")
assert pinned.ip == "1.1.1.1"
assert pinned.hostname == "1.1.1.1"
assert pinned.pinned_url.startswith("https://1.1.1.1:443/")
assert "x=1" in pinned.pinned_url

assert MAX_DOWNLOAD_SECONDS > 0
limits = (ROOT / "Helper" / "url_fetch_limits.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "MAX_DOWNLOAD_SECONDS" in limits
assert "time.monotonic()" in limits
assert "transcript_rate_limited" in limits
assert "transcript_rate_ip:" in limits
assert "MAX_TRANSCRIPT_PER_IP_PER_MINUTE" in limits
assert "cache.add(" in limits and "cache.incr(" in limits
# Wall-clock must kill a child process — threads cannot interrupt stuck recv/get.
assert "multiprocessing" in limits
assert "_download_worker" in limits
assert "proc.terminate()" in limits or "proc.kill()" in limits
assert "parent_conn.poll(MAX_DOWNLOAD_SECONDS)" in limits.replace(" ", "")
assert "threading.Thread" not in limits
assert "_remaining_timeouts" in limits
assert "transcript_acquire" in limits
assert "transcript_release" in limits
assert "transcript_inflight:" in limits
assert "MAX_TRANSCRIPT_IN_FLIGHT_PER_IP" in limits
assert "decode_content = False" in limits
assert "response.raw.read" in limits
assert "resolve_public_https_target" in limits
assert "_PinnedHTTPSAdapter" in limits
assert "100.64.0.0/10" in limits
assert "pinned_url" in limits
# Must fetch the pinned IP URL, not re-resolve the caller-supplied hostname.
assert "target.pinned_url" in limits
assert "requests.get(" not in limits.replace("session.get(", "")
# Child/parent must never forward raw OS / urllib3 / peer-banner text.
assert "_client_safe_download_error" in limits
assert "_CLIENT_SAFE_DOWNLOAD_ERRORS" in limits
worker = limits[
    limits.find("def _download_worker") : limits.find("def _kill_download_process")
]
assert "str(exc)" not in worker
assert "_client_safe_download_error(exc)" in worker
dl = limits[limits.find("def download_limited") : limits.find("def _atomic_rate_bump")]
assert "raise ValueError(str(payload)" not in dl
assert "_client_safe_download_error(payload)" in dl

from chat_bot.Helper.url_fetch_limits import (  # noqa: E402
    _CLIENT_SAFE_DOWNLOAD_ERRORS,
    _client_safe_download_error,
)

assert _client_safe_download_error(ValueError("Audio file too large.")) == (
    "Audio file too large."
)
assert _client_safe_download_error(
    OSError(111, "Connection refused", "203.0.113.9")
) == "Audio download failed."
assert (
    _client_safe_download_error(
        "HTTPSConnectionPool(host='evil', port=443): Max retries exceeded "
        "with url: / (Caused by NewConnectionError("
        "\"<urllib3.connection.HTTPSConnection object at 0x1>: Failed to "
        "establish a new connection: [Errno 111] Connection refused\"))"
    )
    == "Audio download failed."
)
assert (
    _client_safe_download_error("SSH-2.0-OpenSSH_8.9p1 Ubuntu-3")
    == "Audio download failed."
)
assert "Audio download failed." in _CLIENT_SAFE_DOWNLOAD_ERRORS

src = (ROOT / "transcribe" / "transcribe.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "IsAuthenticated" in src
assert "download_limited" in src
assert "transcript_acquire" in src
assert "transcript_release" in src
assert "prepare_audio_for_transcription" in src
assert "request=request" in src
assert "429" in src
assert "requests.get(audio_link" not in src
# Outer handler must not echo exception text (library / network leaks).
# ValueError from download_limited is allowlisted; only the catch-all is unsafe.
except_all = src[src.rfind("except Exception") :]
except_all = except_all[: except_all.find("finally")]
assert "str(e)" not in except_all
assert "Transcription failed." in src
assert "except ValueError as e:" in src  # curated download/duration messages only

# Behavioral: reminted visitor_ids still hit the IP budget; counter is atomic.
from types import ModuleType  # noqa: E402

dj_cache = ModuleType("django.core.cache")
_cache_data: dict = {}


class _Cache:
    def add(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        if key in _cache_data:
            return False
        _cache_data[key] = int(value)
        return True

    def incr(self, key):  # type: ignore[no-untyped-def]
        if key not in _cache_data:
            raise ValueError("missing")
        _cache_data[key] = int(_cache_data[key]) + 1
        return _cache_data[key]

    def get(self, key, default=None):  # type: ignore[no-untyped-def]
        return _cache_data.get(key, default)

    def set(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        _cache_data[key] = int(value)


dj_cache.cache = _Cache()  # type: ignore[attr-defined]
sys.modules["django.core.cache"] = dj_cache
sys.modules.setdefault("django.core", ModuleType("django.core"))
sys.modules.setdefault("django", ModuleType("django"))

from chat_bot.Helper.url_fetch_limits import (  # noqa: E402
    MAX_TRANSCRIPT_IN_FLIGHT_PER_IP,
    MAX_TRANSCRIPT_IN_FLIGHT_PER_VISITOR,
    MAX_TRANSCRIPT_PER_IP_PER_MINUTE,
    MAX_TRANSCRIPT_PER_MINUTE,
    transcript_acquire,
    transcript_rate_limited,
    transcript_release,
)

ip = "203.0.113.50"
for i in range(MAX_TRANSCRIPT_PER_MINUTE):
    assert not transcript_rate_limited(f"visitor-a", client_ip=ip), i
assert transcript_rate_limited("visitor-a", client_ip=ip)

_cache_data.clear()
for i in range(MAX_TRANSCRIPT_PER_IP_PER_MINUTE):
    assert not transcript_rate_limited(f"visitor-{i}", client_ip=ip), i
assert transcript_rate_limited(
    "visitor-extra", client_ip=ip
), "FAIL: reminted visitor_id bypassed transcript IP cap"

# In-flight downloads must be capped (rate limits alone do not free workers).
_cache_data.clear()


class _CacheWithDecr(_Cache):
    def decr(self, key):  # type: ignore[no-untyped-def]
        if key not in _cache_data:
            raise ValueError("missing")
        _cache_data[key] = int(_cache_data[key]) - 1
        return _cache_data[key]


dj_cache.cache = _CacheWithDecr()  # type: ignore[attr-defined]
_cache_data.clear()
assert transcript_acquire("visitor-flight", client_ip="198.51.100.7")
assert not transcript_acquire(
    "visitor-flight", client_ip="198.51.100.8"
), "FAIL: per-visitor in-flight cap missing"
transcript_release("visitor-flight", client_ip="198.51.100.7")
assert transcript_acquire("visitor-flight", client_ip="198.51.100.7")
transcript_release("visitor-flight", client_ip="198.51.100.7")

_cache_data.clear()
held = []
for i in range(MAX_TRANSCRIPT_IN_FLIGHT_PER_IP):
    vid = f"visitor-ip-{i}"
    assert transcript_acquire(vid, client_ip="203.0.113.77"), i
    held.append(vid)
assert not transcript_acquire(
    "visitor-ip-extra", client_ip="203.0.113.77"
), "FAIL: per-IP in-flight cap missing"
for vid in held:
    transcript_release(vid, client_ip="203.0.113.77")
assert MAX_TRANSCRIPT_IN_FLIGHT_PER_VISITOR >= 1

print(
    "OK: generate_transcript has auth, SSRF-safe fetch, wall-clock deadline, "
    "in-flight + IP throttle, client-safe download errors"
)
