"""Fails if generate_transcript lacks SSRF guards, overall download deadline, or throttle."""
from pathlib import Path

from chat_bot.Helper.url_fetch_limits import (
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
limits = (
    Path(__file__).resolve().parents[1] / "Helper" / "url_fetch_limits.py"
).read_text(encoding="utf-8", errors="replace")
assert "MAX_DOWNLOAD_SECONDS" in limits
assert "time.monotonic()" in limits
assert "transcript_rate_limited" in limits
# Must not rely only on a single per-read timeout float.
assert "timeout=(FETCH_CONNECT_TIMEOUT_SECONDS, FETCH_READ_TIMEOUT_SECONDS)" in limits

src = (Path(__file__).resolve().parents[1] / "transcribe" / "transcribe.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "IsAuthenticated" in src
assert "download_limited" in src
assert "transcript_rate_limited" in src
assert "429" in src
assert "requests.get(audio_link" not in src
print("OK: generate_transcript has auth, SSRF-safe fetch, overall deadline, throttle")
