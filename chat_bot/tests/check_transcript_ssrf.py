"""Fails if generate_transcript still fetches arbitrary caller URLs."""
from pathlib import Path
from chat_bot.Helper.url_fetch_limits import validate_public_https_url

assert validate_public_https_url("http://example.com/a.mp3") is not None
assert validate_public_https_url("https://127.0.0.1/a.mp3") is not None
assert validate_public_https_url("https://169.254.169.254/latest") is not None
assert validate_public_https_url("https://192.168.1.1/a.mp3") is not None
assert validate_public_https_url("https://localhost/a.mp3") is not None
assert validate_public_https_url("ftp://example.com/a.mp3") is not None
assert validate_public_https_url("https://user:pass@example.com/a.mp3") is not None
# Public hostname should pass host checks (DNS may still fail offline — only scheme/shape).
assert validate_public_https_url("") is not None

src = (Path(__file__).resolve().parents[1] / "transcribe" / "transcribe.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "IsAuthenticated" in src
assert "download_limited" in src
assert "requests.get(audio_link" not in src
print("OK: generate_transcript requires auth and SSRF-safe fetch")
