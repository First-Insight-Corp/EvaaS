"""Bounds on untrusted audio before paid speech-to-text.

Duration must not come from attacker-writable container tags (Xing frame
count, mvhd, WebM Duration, etc.). Those are ignored. We derive duration from
bitstream structure and a size-based floor so a forged short header cannot
hide hours of media that Groq would still decode and bill.
"""
from __future__ import annotations

import io
import struct
import wave
from typing import Optional

# Chatbot voice notes — long low-bitrate files burn Groq quota under the size cap.
MAX_AUDIO_DURATION_SECONDS = 120.0
# Dense encodings are billed shorter per byte; use as a duration *floor* so a
# large blob cannot claim to be a short clip via metadata alone.
_MAX_AUDIO_BITRATE_BPS = 320_000
# If even at a low speech bitrate the file cannot exceed the cap, accept without
# a full structural parse (small browser voice notes / WebM).
_MIN_SPEECH_BITRATE_BPS = 8_000


def _size_duration_floor(data: bytes) -> float:
    """Lower bound on playable duration from size at max plausible bitrate."""
    if not data:
        return 0.0
    return (len(data) * 8.0) / float(_MAX_AUDIO_BITRATE_BPS)


def _size_duration_ceiling(data: bytes) -> float:
    """Upper bound on playable duration from size at min speech bitrate."""
    if not data:
        return 0.0
    return (len(data) * 8.0) / float(_MIN_SPEECH_BITRATE_BPS)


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


def _mp3_frame_len(header: int) -> Optional[int]:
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
        return (144 * bitrate) // sample_rate + padding
    return (72 * bitrate) // sample_rate + padding


def _mp3_duration(data: bytes) -> Optional[float]:
    """Count MPEG frames in the bitstream — never trust Xing/Info tags."""
    offset = _skip_id3v2(data)
    # Scan for first frame sync (bound work).
    limit = min(len(data) - 4, offset + 256 * 1024)
    i = offset
    while i < limit:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            break
        i += 1
    else:
        return None
    if i + 4 > len(data):
        return None
    header = struct.unpack(">I", data[i : i + 4])[0]
    frame_len = _mp3_frame_len(header)
    if not frame_len or frame_len < 4:
        return None
    version_id = (header >> 19) & 0x3
    sample_idx = (header >> 10) & 0x3
    sample_rate = _SAMPLE_RATE.get(version_id, [0])[sample_idx]
    samples_per_frame = 1152 if version_id == 3 else 576
    if sample_rate <= 0:
        return None

    # Walk the whole payload. Xing/Info "frames" fields are attacker-controlled
    # and must not short-circuit this count.
    frames = 0
    pos = i
    end = len(data)
    max_frames = int(MAX_AUDIO_DURATION_SECONDS * sample_rate / samples_per_frame) + 64
    while pos + 4 <= end:
        if data[pos] != 0xFF or (data[pos + 1] & 0xE0) != 0xE0:
            pos += 1
            continue
        hdr = struct.unpack(">I", data[pos : pos + 4])[0]
        flen = _mp3_frame_len(hdr)
        if not flen or flen < 4 or pos + flen > end:
            pos += 1
            continue
        frames += 1
        pos += flen
        # Past the paid budget — no need to keep counting for a precise value.
        if frames >= max_frames:
            return (frames * samples_per_frame) / float(sample_rate)
    if frames <= 0:
        return None
    return (frames * samples_per_frame) / float(sample_rate)


def _wav_duration(data: bytes) -> Optional[float]:
    """Duration from PCM data size and fmt — not a forged fact chunk alone."""
    if len(data) < 12 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos = 12
    fmt_rate = 0
    fmt_channels = 0
    fmt_width = 0
    data_bytes = 0
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = pos + 8
        if body + chunk_size > len(data):
            break
        if chunk_id == b"fmt " and chunk_size >= 16:
            fmt_channels = struct.unpack("<H", data[body + 2 : body + 4])[0]
            fmt_rate = struct.unpack("<I", data[body + 4 : body + 8])[0]
            fmt_width = struct.unpack("<H", data[body + 14 : body + 16])[0] // 8
        elif chunk_id == b"data":
            data_bytes = chunk_size
            break
        # Chunks are word-aligned.
        pos = body + chunk_size + (chunk_size & 1)
    if fmt_rate < 8000 or fmt_rate > 48000:
        return None
    if fmt_channels < 1 or fmt_channels > 2 or fmt_width < 1 or fmt_width > 4:
        return None
    if data_bytes <= 0:
        # Fall back to wave module only for structure; still capped by size floor.
        try:
            with wave.open(io.BytesIO(data), "rb") as wf:
                rate = wf.getframerate()
                frames = wf.getnframes()
                if rate < 8000 or rate > 48000 or frames < 0:
                    return None
                return frames / float(rate)
        except Exception:
            return None
    frame_bytes = fmt_channels * fmt_width
    if frame_bytes <= 0:
        return None
    frames = data_bytes // frame_bytes
    return frames / float(fmt_rate)


def _mp4_duration_from_stts(data: bytes) -> Optional[float]:
    """Sum sample table (stts) durations — do not trust mvhd alone."""
    if len(data) < 8:
        return None

    timescale_holder: dict[str, int] = {"mdhd": 0}
    stts_ticks_holder: dict[str, int] = {"ticks": 0}

    def walk(buf: bytes, start: int, end: int, depth: int = 0) -> None:
        if depth > 16:
            return
        pos = start
        while pos + 8 <= end:
            size = struct.unpack(">I", buf[pos : pos + 4])[0]
            typ = buf[pos + 4 : pos + 8]
            if size == 1 and pos + 16 <= end:
                size = struct.unpack(">Q", buf[pos + 8 : pos + 16])[0]
                header = 16
            elif size == 0:
                size = end - pos
                header = 8
            else:
                header = 8
            if size < header or pos + size > end:
                return
            body_start = pos + header
            body_end = pos + size
            if typ in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
                walk(buf, body_start, body_end, depth + 1)
            elif typ == b"mdhd" and body_end - body_start >= 20:
                version = buf[body_start]
                try:
                    if version == 0 and body_end - body_start >= 20:
                        timescale_holder["mdhd"] = struct.unpack(
                            ">I", buf[body_start + 12 : body_start + 16]
                        )[0]
                    elif version == 1 and body_end - body_start >= 28:
                        timescale_holder["mdhd"] = struct.unpack(
                            ">I", buf[body_start + 20 : body_start + 24]
                        )[0]
                except Exception:
                    pass
            elif typ == b"stts" and body_end - body_start >= 8:
                # version/flags (4) + entry_count (4) + entries
                try:
                    entry_count = struct.unpack(
                        ">I", buf[body_start + 4 : body_start + 8]
                    )[0]
                    p = body_start + 8
                    ticks = 0
                    # Bound work — forged huge entry_count must not hang us.
                    max_entries = min(entry_count, 100_000)
                    for _ in range(max_entries):
                        if p + 8 > body_end:
                            break
                        sample_count, sample_delta = struct.unpack(
                            ">II", buf[p : p + 8]
                        )
                        ticks += int(sample_count) * int(sample_delta)
                        p += 8
                    stts_ticks_holder["ticks"] = max(
                        stts_ticks_holder["ticks"], ticks
                    )
                except Exception:
                    pass
            pos += size

    walk(data, 0, len(data))
    timescale = timescale_holder["mdhd"]
    ticks = stts_ticks_holder["ticks"]
    if timescale <= 0 or ticks <= 0:
        return None
    return ticks / float(timescale)


def _webm_duration(data: bytes) -> Optional[float]:
    """
    WebM Info.Duration is attacker-controlled and ignored.

    Only accept when the file is small enough that even at a low speech bitrate
    it cannot exceed MAX_AUDIO_DURATION_SECONDS; otherwise fail closed.
    """
    if len(data) < 4:
        return None
    looks_webm = (
        data[0:4] == b"\x1a\x45\xdf\xa3"
        or data[0:4] == b"\x18\x53\x80\x67"
        or b"webm" in data[:64].lower()
        or b"matroska" in data[:64].lower()
    )
    if not looks_webm:
        return None
    ceiling = _size_duration_ceiling(data)
    if ceiling <= MAX_AUDIO_DURATION_SECONDS:
        # Safe upper bound — return ceiling so the gate still has a number.
        return ceiling
    # Large WebM cannot be verified without trusting Duration / full demux.
    return None


def audio_duration_seconds(data: bytes) -> float:
    """
    Return a non-understated audio duration in seconds.

    Raises ValueError if the container cannot be verified — fail closed so
    unknown long low-bitrate blobs cannot skip the duration gate via forged
    headers.
    """
    if not data:
        raise ValueError("Empty audio file.")
    floor = _size_duration_floor(data)
    # Huge blobs are over budget even at max bitrate — no need to parse tags.
    if floor > MAX_AUDIO_DURATION_SECONDS:
        return floor

    parsed: Optional[float] = None
    for parser in (_wav_duration, _mp3_duration, _mp4_duration_from_stts, _webm_duration):
        try:
            dur = parser(data)
        except Exception:
            dur = None
        if dur is not None and dur >= 0:
            parsed = float(dur)
            break
    if parsed is None:
        # Unverified container larger than the safe size ceiling.
        raise ValueError("Unsupported or unreadable audio format.")
    # Never allow metadata/structure to report less than the size floor.
    return max(parsed, floor)


def ensure_audio_duration_allowed(data: bytes) -> float:
    """Raise ValueError if duration is missing or exceeds the paid-STT budget."""
    duration = audio_duration_seconds(data)
    if duration > MAX_AUDIO_DURATION_SECONDS:
        raise ValueError(
            f"Audio too long (max {int(MAX_AUDIO_DURATION_SECONDS)} seconds)."
        )
    return duration
