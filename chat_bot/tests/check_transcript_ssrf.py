"""Fails if generate_transcript lacks SSRF guards, overall download deadline, or throttle."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.url_fetch_limits import (  # noqa: E402
    MAX_DOWNLOAD_SECONDS,
    validate_public_https_url,
)

assert validate_public_https_url("http://example.com/a.mp3") is not None
assert validate_public_https_url("https://127.0.0.1/a.mp3") is not None
assert validate_public_https_url("https://169.254.169.254/latest") is not None
assert validate_public_https_url("https://192.168.1.1/a.mp3") is not None
assert validate_public_https_url("https://localhost/a.mp3") is not None
assert validate_public_https_url("ftp://example.com/a.mp3") is not None
assert validate_public_https_url("https://user:pass@example.com/a.mp3") is not None
assert validate_public_https_url("") is not None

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
assert "timeout=(FETCH_CONNECT_TIMEOUT_SECONDS, FETCH_READ_TIMEOUT_SECONDS)" in limits
assert "decode_content = False" in limits
assert "response.raw.read" in limits

src = (ROOT / "transcribe" / "transcribe.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "IsAuthenticated" in src
assert "download_limited" in src
assert "transcript_rate_limited" in src
assert "request=request" in src
assert "429" in src
assert "requests.get(audio_link" not in src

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
    MAX_TRANSCRIPT_PER_IP_PER_MINUTE,
    MAX_TRANSCRIPT_PER_MINUTE,
    transcript_rate_limited,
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

print("OK: generate_transcript has auth, SSRF-safe fetch, overall deadline, IP throttle")
