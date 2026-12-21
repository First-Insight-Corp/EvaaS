"""Bounds on untrusted audio before paid speech-to-text.

Container duration fields and bitstream heuristics are attacker-controlled.
Never send the caller-supplied blob to Groq unchanged — rebuild a capped WAV
or trimmed MP3 whose decoded length cannot exceed MAX_AUDIO_DURATION_SECONDS.
"""
from __future__ import annotations

import io
import struct
import wave
from typing import Optional, Tuple

# Chatbot voice notes — long low-bitrate files burn Groq quota under the size cap.
MAX_AUDIO_DURATION_SECONDS = 120.0
# Dense encodings are billed shorter per byte; use as a duration *floor*.
_MAX_AUDIO_BITRATE_BPS = 320_000
# Hard input cap (≈120s at 320 kbps). Clamp still required — low-bitrate packs more.
MAX_TRANSCRIPT_INPUT_BYTES = int(
    MAX_AUDIO_DURATION_SECONDS * _MAX_AUDIO_BITRATE_BPS / 8.0
)


def _size_duration_floor(data: bytes) -> float:
    """Lower bound on playable duration from size at max plausible bitrate."""
    if not data:
        return 0.0
    return (len(data) * 8.0) / float(_MAX_AUDIO_BITRATE_BPS)


def _skip_id3v2(data: bytes) -> int:
    if len(data) < 10 or data[0:3] != b"ID3":
        return 0
    # synchsafe size in bytes 6-9
    size = (
        ((data[6] & 0x7F) << 21)
        | ((data[7] & 0x7F) << 14)
        | ((data[8] & 0x7F) << 7)
        | (data[9] & 0x7F)
    )
    return min(len(data), 10 + size)


_BITRATE_KBPS = {
    # MPEG1 Layer III
    (3, 1): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0],
    # MPEG2/2.5 Layer III
    (2, 1): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0],
    (0, 1): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0],
}
_SAMPLE_RATE = {
    3: [44100, 48000, 32000, 0],
    2: [22050, 24000, 16000, 0],
    0: [11025, 12000, 8000, 0],
}


def _mp3_frame_params(header: int) -> Optional[Tuple[int, int, int, int]]:
    """
    Return (version_id, sample_idx, sample_rate, frame_len) for a Layer III frame,
    or None if the header is not a usable MPEG audio frame.
    """
    version_id = (header >> 19) & 0x3
    layer = (header >> 17) & 0x3
    bitrate_idx = (header >> 12) & 0xF
    sample_idx = (header >> 10) & 0x3
    padding = (header >> 9) & 0x1
    if version_id == 1 or layer != 1 or bitrate_idx in (0, 15) or sample_idx == 3:
        return None
    br_table = _BITRATE_KBPS.get((version_id, layer))
    sr_table = _SAMPLE_RATE.get(version_id)
    if not br_table or not sr_table:
        return None
    bitrate = br_table[bitrate_idx] * 1000
    sample_rate = sr_table[sample_idx]
    if bitrate <= 0 or sample_rate <= 0:
        return None
    # Layer III frame length
    if version_id == 3:  # MPEG1
        flen = (144 * bitrate) // sample_rate + padding
    else:
        flen = (72 * bitrate) // sample_rate + padding
    return version_id, sample_idx, sample_rate, flen


def _mp3_frame_len(header: int) -> Optional[int]:
    params = _mp3_frame_params(header)
    return None if params is None else params[3]


def _find_first_mp3_frame(data: bytes) -> Optional[int]:
    offset = _skip_id3v2(data)
    limit = min(len(data) - 4, offset + 256 * 1024)
    i = offset
    while i < limit:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            header = struct.unpack(">I", data[i : i + 4])[0]
            if _mp3_frame_len(header):
                return i
        i += 1
    return None


def _clamp_mp3(data: bytes) -> Optional[Tuple[bytes, float]]:
    """
    Keep only enough MPEG frames for MAX_AUDIO_DURATION_SECONDS.

    Only copies frames that match the first frame's MPEG version and sample-rate
    index. Mixing rates would make the frame budget / reported duration disagree
    with what a decoder plays (e.g. high-rate header + low-rate body ≈ 3×).

    Returns (trimmed_mp3_bytes, duration) or None if not MP3.
    """
    start = _find_first_mp3_frame(data)
    if start is None:
        return None
    header0 = struct.unpack(">I", data[start : start + 4])[0]
    params0 = _mp3_frame_params(header0)
    if params0 is None:
        return None
    version_id, sample_idx, sample_rate, _flen0 = params0
    samples_per_frame = 1152 if version_id == 3 else 576
    if sample_rate <= 0:
        return None

    max_frames = int(MAX_AUDIO_DURATION_SECONDS * sample_rate / samples_per_frame)
    if max_frames <= 0:
        return None

    out = bytearray()
    frames = 0
    pos = start
    end = len(data)
    while pos + 4 <= end and frames < max_frames:
        if data[pos] != 0xFF or (data[pos + 1] & 0xE0) != 0xE0:
            pos += 1
            continue
        hdr = struct.unpack(">I", data[pos : pos + 4])[0]
        params = _mp3_frame_params(hdr)
        if params is None:
            pos += 1
            continue
        v_id, s_idx, _sr, flen = params
        # Reject (skip) frames that would invalidate the duration math.
        if v_id != version_id or s_idx != sample_idx:
            pos += 1
            continue
        if flen < 4 or pos + flen > end:
            pos += 1
            continue
        out.extend(data[pos : pos + flen])
        frames += 1
        pos += flen
    if frames <= 0:
        return None
    duration = (frames * samples_per_frame) / float(sample_rate)
    # If the source had more frames past the cap, we trimmed — duration is at most max.
    return bytes(out), min(duration, MAX_AUDIO_DURATION_SECONDS)


def _parse_wav_pcm(data: bytes) -> Optional[Tuple[int, int, int, bytes]]:
    """Return (rate, channels, sample_width, pcm) or None."""
    if len(data) < 12 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    fmt_rate = 0
    fmt_channels = 0
    fmt_width = 0
    pcm = b""
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = pos + 8
        if body + chunk_size > len(data):
            break
        if chunk_id == b"fmt " and chunk_size >= 16:
            audio_format = struct.unpack("<H", data[body : body + 2])[0]
            if audio_format != 1:  # PCM only — no attacker-controlled codecs
                return None
            fmt_channels = struct.unpack("<H", data[body + 2 : body + 4])[0]
            fmt_rate = struct.unpack("<I", data[body + 4 : body + 8])[0]
            fmt_width = struct.unpack("<H", data[body + 14 : body + 16])[0] // 8
        elif chunk_id == b"data":
            pcm = data[body : body + chunk_size]
            break
        pos = body + chunk_size + (chunk_size & 1)
    if fmt_rate < 8000 or fmt_rate > 48000:
        return None
    if fmt_channels < 1 or fmt_channels > 2 or fmt_width < 1 or fmt_width > 4:
        return None
    if not pcm:
        return None
    return fmt_rate, fmt_channels, fmt_width, pcm


def _clamp_wav(data: bytes) -> Optional[Tuple[bytes, float]]:
    """Rewrite a clean PCM WAV with at most MAX_AUDIO_DURATION_SECONDS of samples."""
    parsed = _parse_wav_pcm(data)
    if parsed is None:
        return None
    rate, channels, width, pcm = parsed
    frame_bytes = channels * width
    if frame_bytes <= 0:
        return None
    max_frames = int(MAX_AUDIO_DURATION_SECONDS * rate)
    max_bytes = max_frames * frame_bytes
    pcm = pcm[:max_bytes]
    # Align to whole frames.
    pcm = pcm[: len(pcm) - (len(pcm) % frame_bytes)]
    frames = len(pcm) // frame_bytes
    duration = frames / float(rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(width)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue(), duration


def prepare_audio_for_transcription(data: bytes) -> Tuple[bytes, float]:
    """
    Rebuild capped audio for Groq. Never returns the original attacker blob.

    Raises ValueError if the input cannot be safely clamped to
    MAX_AUDIO_DURATION_SECONDS.
    """
    if not data:
        raise ValueError("Empty audio file.")
    if len(data) > MAX_TRANSCRIPT_INPUT_BYTES:
        raise ValueError(
            f"Audio too long (max {int(MAX_AUDIO_DURATION_SECONDS)} seconds)."
        )
    # Size floor alone: densest encoding still over budget.
    if _size_duration_floor(data) > MAX_AUDIO_DURATION_SECONDS:
        raise ValueError(
            f"Audio too long (max {int(MAX_AUDIO_DURATION_SECONDS)} seconds)."
        )

    for clamper in (_clamp_wav, _clamp_mp3):
        try:
            result = clamper(data)
        except Exception:
            result = None
        if result is None:
            continue
        out, duration = result
        if not out:
            continue
        if duration > MAX_AUDIO_DURATION_SECONDS + 0.05:
            raise ValueError(
                f"Audio too long (max {int(MAX_AUDIO_DURATION_SECONDS)} seconds)."
            )
        # Refuse empty / tiny clamps that suggest a parse failure.
        if duration <= 0:
            continue
        return out, duration

    # MP4/WebM/etc. — do not forward unchanged; we cannot bound Groq's bill.
    raise ValueError("Unsupported or unreadable audio format.")


def audio_duration_seconds(data: bytes) -> float:
    """
    Duration of audio *after* safe clamping (or reject).

    Prefer prepare_audio_for_transcription before calling Groq — this helper
    exists for checks/tests and must not be used as a gate that still forwards
    the original bytes.
    """
    _, duration = prepare_audio_for_transcription(data)
    return duration


def ensure_audio_duration_allowed(data: bytes) -> float:
    """Raise ValueError if audio cannot be clamped within the paid-STT budget."""
    _, duration = prepare_audio_for_transcription(data)
    return duration
