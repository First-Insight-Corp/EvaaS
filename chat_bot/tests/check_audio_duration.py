"""Fails if paid STT accepts unbounded-duration audio under the size cap."""
from pathlib import Path
import io
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.audio_limits import (  # noqa: E402
    MAX_AUDIO_DURATION_SECONDS,
    _size_duration_floor,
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

# Size floor must reject multi-hour payloads even if headers claim a short clip.
# At 320 kbps, ~4.6 MiB already exceeds 120s — use 5 MiB.
big = b"\x00" * (5 * 1024 * 1024)
assert _size_duration_floor(big) > MAX_AUDIO_DURATION_SECONDS
try:
    ensure_audio_duration_allowed(big)
    raise SystemExit("FAIL: large blob accepted via missing/forged duration")
except ValueError as exc:
    assert "too long" in str(exc).lower() or "unreadable" in str(exc).lower()


def _fake_xing_short_mp3(claimed_frames: int = 50, real_frames: int = 5000) -> bytes:
    """CBR-ish MPEG1 Layer III frames with a forged Xing frame count."""
    # 44100 Hz, 128 kbps, stereo, no padding → frame_len = 417
    # header bits: sync+mpeg1+layer3+no_crc + bitrate 128 + 44100 + stereo
    hdr = struct.pack(
        ">I",
        0xFFFB9000 | (0x9 << 12) | (0x0 << 10) | (0x0 << 9) | (0x0 << 6),
    )
    # Fix: build a known-good 128kbps 44.1k stereo frame header.
    # 0xFFFB9100 is a common pattern: MPEG1 Layer3 128kbps 44100 joint-stereo.
    hdr = bytes.fromhex("fffb9004")
    frame_len = 417
    side = 32  # MPEG1 stereo side info
    xing = bytearray(frame_len)
    xing[0:4] = hdr
    xing_at = 4 + side
    xing[xing_at : xing_at + 4] = b"Xing"
    xing[xing_at + 4 : xing_at + 8] = struct.pack(">I", 0x1)  # frames flag
    xing[xing_at + 8 : xing_at + 12] = struct.pack(">I", claimed_frames)

    body = bytearray()
    body.extend(xing)
    # Additional frames so a bitstream walk sees far more than claimed_frames.
    blank = bytearray(frame_len)
    blank[0:4] = hdr
    for _ in range(real_frames - 1):
        body.extend(blank)
    return bytes(body)


# Forged Xing must not understate duration below the real frame walk.
forged = _fake_xing_short_mp3(claimed_frames=40, real_frames=6000)
# 6000 frames * 1152 / 44100 ≈ 156.7s > 120s
dur = audio_duration_seconds(forged)
assert dur > MAX_AUDIO_DURATION_SECONDS, (
    f"FAIL: Xing understatement still trusted (got {dur:.1f}s)"
)
try:
    ensure_audio_duration_allowed(forged)
    raise SystemExit("FAIL: Xing-forged long MP3 accepted")
except ValueError as exc:
    assert "too long" in str(exc).lower()

# Source: must not return Xing/Info or mvhd/WebM Duration as the duration authority.
limits = (ROOT / "Helper" / "audio_limits.py").read_text(encoding="utf-8", errors="replace")
# Strip comments for assertion noise.
code = "\n".join(
    line for line in limits.splitlines() if not line.lstrip().startswith("#")
)
mp3_fn = code[code.find("def _mp3_duration") : code.find("def _wav_duration")]
assert 'b"Xing"' not in mp3_fn and "b'Xing'" not in mp3_fn, (
    "FAIL: MP3 duration still parses Xing tags"
)
assert 'b"Info"' not in mp3_fn and "b'Info'" not in mp3_fn, (
    "FAIL: MP3 duration still parses Info tags"
)
assert "_mp4_duration_from_stts" in code
stts_fn = code[
    code.find("def _mp4_duration_from_stts") : code.find("def _webm_duration")
]
assert 'b"mvhd"' not in stts_fn and "b'mvhd'" not in stts_fn, (
    "FAIL: MP4 duration still trusts mvhd"
)
assert 'b"stts"' in stts_fn
webm_fn = code[code.find("def _webm_duration") : code.find("def audio_duration_seconds")]
assert "0x4489" not in webm_fn and "\\x44\\x89" not in webm_fn, (
    "FAIL: WebM still reads Info.Duration tag"
)
assert "_size_duration_floor" in code
assert "max(parsed,floor)" in code.replace(" ", "")

src = (ROOT / "transcribe" / "transcribe.py").read_text(encoding="utf-8", errors="replace")
assert "ensure_audio_duration_allowed" in src
assert src.find("ensure_audio_duration_allowed") < src.find(
    "transcriptions.create"
) or src.find("ensure_audio_duration_allowed") < src.find("client.audio")

print(
    f"OK: audio duration gated at {MAX_AUDIO_DURATION_SECONDS:.0f}s "
    f"without trusting container tags (size floor + bitstream)"
)
