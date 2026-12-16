"""Fails if paid STT accepts unbounded-duration audio under the size cap."""
from pathlib import Path
import io
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.audio_limits import (  # noqa: E402
    MAX_AUDIO_DURATION_SECONDS,
    audio_duration_seconds,
    ensure_audio_duration_allowed,
)


def _wav_bytes(seconds: float, rate: int = 8000) -> bytes:
    frames = int(rate * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


short = _wav_bytes(1.0)
assert 0.9 <= audio_duration_seconds(short) <= 1.1
ensure_audio_duration_allowed(short)

long = _wav_bytes(MAX_AUDIO_DURATION_SECONDS + 30)
try:
    ensure_audio_duration_allowed(long)
    raise SystemExit("FAIL: over-duration audio accepted")
except ValueError as exc:
    assert "too long" in str(exc).lower()

# Garbage must fail closed (cannot skip the duration gate).
try:
    audio_duration_seconds(b"not-audio" + b"\x00" * 100)
    raise SystemExit("FAIL: unreadable audio returned a duration")
except ValueError:
    pass

assert MAX_AUDIO_DURATION_SECONDS <= 300

src = (ROOT / "transcribe" / "transcribe.py").read_text(encoding="utf-8", errors="replace")
assert "ensure_audio_duration_allowed" in src
assert src.find("ensure_audio_duration_allowed") < src.find(
    "transcriptions.create"
) or src.find("ensure_audio_duration_allowed") < src.find("client.audio")

print(
    f"OK: audio duration gated at {MAX_AUDIO_DURATION_SECONDS:.0f}s before Groq"
)
