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
    MAX_TRANSCRIPT_INPUT_BYTES,
    _size_duration_floor,
    audio_duration_seconds,
    ensure_audio_duration_allowed,
    prepare_audio_for_transcription,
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
clamped_short, dur_short = prepare_audio_for_transcription(short)
assert clamped_short != short or dur_short <= 1.1
assert clamped_short[:4] == b"RIFF"

# Over-budget WAV must be truncated to the max, not forwarded whole.
long = _wav_bytes(MAX_AUDIO_DURATION_SECONDS + 30)
clamped_long, dur_long = prepare_audio_for_transcription(long)
assert dur_long <= MAX_AUDIO_DURATION_SECONDS + 0.05, dur_long
assert clamped_long != long
assert len(clamped_long) < len(long)

# Garbage must fail closed (cannot skip the duration gate).
try:
    prepare_audio_for_transcription(b"not-audio" + b"\x00" * 100)
    raise SystemExit("FAIL: unreadable audio was prepared for Groq")
except ValueError:
    pass

assert MAX_AUDIO_DURATION_SECONDS <= 300
assert MAX_TRANSCRIPT_INPUT_BYTES <= int(
    MAX_AUDIO_DURATION_SECONDS * 320_000 / 8.0
) + 1

# Size floor / input cap must reject multi-hour payloads.
big = b"\x00" * (MAX_TRANSCRIPT_INPUT_BYTES + 1024)
assert _size_duration_floor(big) > MAX_AUDIO_DURATION_SECONDS or len(big) > (
    MAX_TRANSCRIPT_INPUT_BYTES
)
try:
    prepare_audio_for_transcription(big)
    raise SystemExit("FAIL: large blob accepted via missing/forged duration")
except ValueError as exc:
    assert "too long" in str(exc).lower() or "unreadable" in str(exc).lower()


def _fake_xing_short_mp3(claimed_frames: int = 50, real_frames: int = 5000) -> bytes:
    """CBR-ish MPEG1 Layer III frames with a forged Xing frame count."""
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
    blank = bytearray(frame_len)
    blank[0:4] = hdr
    for _ in range(real_frames - 1):
        body.extend(blank)
    return bytes(body)


# Long MP3 must be trimmed before Groq — never the original forged container.
forged = _fake_xing_short_mp3(claimed_frames=40, real_frames=6000)
# Keep under input byte cap for the clamp path.
if len(forged) > MAX_TRANSCRIPT_INPUT_BYTES:
    forged = forged[:MAX_TRANSCRIPT_INPUT_BYTES]
    # Re-align to frame boundary after the first header.
    forged = forged[: len(forged) - (len(forged) % 417)]
clamped_mp3, dur_mp3 = prepare_audio_for_transcription(forged)
assert clamped_mp3 != forged, "FAIL: original attacker MP3 forwarded to Groq"
assert dur_mp3 <= MAX_AUDIO_DURATION_SECONDS + 0.05, dur_mp3
assert len(clamped_mp3) < len(forged)


def _mp3_hdr(*, version_id: int, bitrate_idx: int, sample_idx: int) -> bytes:
    """Build a minimal Layer III frame header (no CRC)."""
    # sync=0x7FF, layer=1 (Layer III), protection=1 (no CRC)
    word = (
        (0x7FF << 21)
        | ((version_id & 0x3) << 19)
        | (0x1 << 17)
        | (0x1 << 16)
        | ((bitrate_idx & 0xF) << 12)
        | ((sample_idx & 0x3) << 10)
    )
    return struct.pack(">I", word)


def _mixed_rate_mp3(slow_frames: int = 2000) -> bytes:
    """
    High sample-rate first frame (inflates the frame budget) followed by
    MPEG2.5 / 8 kHz frames that play ~3× longer per frame than the budget assumes.
    """
    # MPEG1, 128 kbps, 48 kHz — short real-time per frame.
    fast_hdr = _mp3_hdr(version_id=3, bitrate_idx=9, sample_idx=1)
    # MPEG2.5, 64 kbps, 8 kHz — long real-time per frame.
    slow_hdr = _mp3_hdr(version_id=0, bitrate_idx=8, sample_idx=2)
    from chat_bot.Helper.audio_limits import _mp3_frame_len

    fast_len = _mp3_frame_len(struct.unpack(">I", fast_hdr)[0])
    slow_len = _mp3_frame_len(struct.unpack(">I", slow_hdr)[0])
    assert fast_len and slow_len
    body = bytearray(fast_len)
    body[0:4] = fast_hdr
    for _ in range(slow_frames):
        frame = bytearray(slow_len)
        frame[0:4] = slow_hdr
        body.extend(frame)
    return bytes(body)


# Mixed MPEG version / sample-rate streams must not be billed as the first-frame math.
mixed = _mixed_rate_mp3()
if len(mixed) > MAX_TRANSCRIPT_INPUT_BYTES:
    mixed = mixed[:MAX_TRANSCRIPT_INPUT_BYTES]
clamped_mix, dur_mix = prepare_audio_for_transcription(mixed)
assert dur_mix <= MAX_AUDIO_DURATION_SECONDS + 0.05, (
    f"FAIL: mixed-rate MP3 reported {dur_mix}s (budget from first frame only)"
)
# Slow mismatched frames must not be copied into the Groq payload.
slow_hdr = _mp3_hdr(version_id=0, bitrate_idx=8, sample_idx=2)
assert slow_hdr not in clamped_mix[4:], (
    "FAIL: clamp copied MPEG frames with a different sample rate than the first"
)

# MP4/WebM must fail closed — we cannot bound Groq's bill without a clamp.
fake_mp4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 1000
try:
    prepare_audio_for_transcription(fake_mp4)
    raise SystemExit("FAIL: unclamped MP4 prepared for Groq")
except ValueError:
    pass

# Source guarantees.
limits = (ROOT / "Helper" / "audio_limits.py").read_text(
    encoding="utf-8", errors="replace"
)
code = "\n".join(
    line for line in limits.splitlines() if not line.lstrip().startswith("#")
)
assert "def prepare_audio_for_transcription" in code
assert "def _clamp_wav" in code
assert "def _clamp_mp3" in code
clamp_fn = code[code.find("def _clamp_mp3") : code.find("def _parse_wav_pcm")]
assert 'b"Xing"' not in clamp_fn
assert "def _mp3_frame_params" in code
# Must refuse to copy frames whose MPEG version / sample-rate index differ.
assert "v_id != version_id" in clamp_fn.replace(" ", "") or (
    "version_id" in clamp_fn and "sample_idx" in clamp_fn and "!=" in clamp_fn
)
assert "MAX_TRANSCRIPT_INPUT_BYTES" in code

src = (ROOT / "transcribe" / "transcribe.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "prepare_audio_for_transcription" in src
assert "ensure_audio_duration_allowed" not in src or src.find(
    "prepare_audio_for_transcription"
) < src.find("transcriptions.create")
assert src.find("prepare_audio_for_transcription") < src.find("transcriptions.create")
# Must write clamped bytes, not the download buffer under the old name alone.
assert "raw_audio" in src
assert "audio_bytes, " in src.replace(" ", "") or "audio_bytes,_" in src.replace(" ", "")

print(
    f"OK: Groq only receives duration-clamped WAV/MP3 "
    f"(max {MAX_AUDIO_DURATION_SECONDS:.0f}s); original container never forwarded"
)
