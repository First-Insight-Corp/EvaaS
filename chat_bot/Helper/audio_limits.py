"""Bounds on untrusted audio before paid speech-to-text."""
from __future__ import annotations

import io
import struct
import wave
from typing import Optional

# Chatbot voice notes — long low-bitrate files burn Groq quota under the size cap.
MAX_AUDIO_DURATION_SECONDS = 120.0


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

    # Xing / Info tag often sits after the side info.
    side = 32 if version_id == 3 else 17
    # mono vs stereo: channel mode bits 7-6 of byte 3
    channel_mode = (header >> 6) & 0x3
    if channel_mode == 3:  # mono
        side = 17 if version_id == 3 else 9
    xing_at = i + 4 + side
    if xing_at + 12 <= len(data) and data[xing_at : xing_at + 4] in (b"Xing", b"Info"):
        flags = struct.unpack(">I", data[xing_at + 4 : xing_at + 8])[0]
        pos = xing_at + 8
        if flags & 0x1 and pos + 4 <= len(data):
            frames = struct.unpack(">I", data[pos : pos + 4])[0]
            if frames > 0:
                return (frames * samples_per_frame) / float(sample_rate)

    # Fallback: walk frames with a hard byte budget (not full-file O(n) unbounded).
    frames = 0
    pos = i
    end = min(len(data), i + 2 * 1024 * 1024)
    while pos + 4 <= end:
        if data[pos] != 0xFF or (data[pos + 1] & 0xE0) != 0xE0:
            pos += 1
            continue
        hdr = struct.unpack(">I", data[pos : pos + 4])[0]
        flen = _mp3_frame_len(hdr)
        if not flen or flen < 4 or pos + flen > len(data):
            pos += 1
            continue
        frames += 1
        pos += flen
        if frames >= 200000:
            break
    if frames <= 0:
        return None
    # If we only scanned a prefix, scale by file size (CBR-ish upper bound).
    scanned = max(pos - i, 1)
    payload = max(len(data) - i, scanned)
    scale = payload / float(scanned)
    return (frames * samples_per_frame * scale) / float(sample_rate)


def _wav_duration(data: bytes) -> Optional[float]:
    if len(data) < 12 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            rate = wf.getframerate()
            frames = wf.getnframes()
            if rate <= 0 or frames < 0:
                return None
            return frames / float(rate)
    except Exception:
        return None


def _mp4_duration(data: bytes) -> Optional[float]:
    """Read movie header (mvhd) duration from MP4/M4A/MOV."""
    if len(data) < 8:
        return None
    # Quick brand check
    if data[4:8] not in (b"ftyp", b"mdat", b"moov", b"free", b"wide", b"skip"):
        # Still may be a bare moov — allow scan below.
        pass

    def walk(buf: bytes, start: int, end: int, depth: int = 0) -> Optional[float]:
        if depth > 12:
            return None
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
                return None
            body_start = pos + header
            body_end = pos + size
            if typ == b"moov" or typ == b"trak" or typ == b"mdia":
                found = walk(buf, body_start, body_end, depth + 1)
                if found is not None:
                    return found
            elif typ == b"mvhd" and body_end - body_start >= 20:
                version = buf[body_start]
                try:
                    if version == 0 and body_end - body_start >= 20:
                        timescale = struct.unpack(
                            ">I", buf[body_start + 12 : body_start + 16]
                        )[0]
                        duration = struct.unpack(
                            ">I", buf[body_start + 16 : body_start + 20]
                        )[0]
                    elif version == 1 and body_end - body_start >= 32:
                        timescale = struct.unpack(
                            ">I", buf[body_start + 20 : body_start + 24]
                        )[0]
                        duration = struct.unpack(
                            ">Q", buf[body_start + 24 : body_start + 32]
                        )[0]
                    else:
                        timescale = 0
                        duration = 0
                except Exception:
                    return None
                if timescale > 0:
                    return duration / float(timescale)
            pos += size
        return None

    return walk(data, 0, len(data))


def _webm_duration(data: bytes) -> Optional[float]:
    """Best-effort WebM/Matroska Info.Duration (float, EBML id 0x4489)."""
    if len(data) < 4 or data[0:4] != b"\x1a\x45\xdf\xa3":
        # May still be a segment without EBML header in slice — require DocType cue.
        if b"webm" not in data[:64].lower() and b"matroska" not in data[:64].lower():
            if data[0:4] != b"\x18\x53\x80\x67":  # Segment
                return None
    # Search a bounded prefix for Duration element 0x4489 + float64/float32.
    window = data[: min(len(data), 512 * 1024)]
    needle = b"\x44\x89"
    start = 0
    while True:
        idx = window.find(needle, start)
        if idx < 0 or idx + 2 >= len(window):
            return None
        # EBML size: single-byte lengths are common for float (0x88 = 8 bytes).
        size_byte = window[idx + 2]
        if size_byte == 0x88 and idx + 11 <= len(window):
            return struct.unpack(">d", window[idx + 3 : idx + 11])[0]
        if size_byte == 0x84 and idx + 7 <= len(window):
            return struct.unpack(">f", window[idx + 3 : idx + 7])[0]
        start = idx + 2


def audio_duration_seconds(data: bytes) -> float:
    """
    Return audio duration in seconds.

    Raises ValueError if the container cannot be parsed — fail closed so
    unknown long low-bitrate blobs cannot skip the duration gate.
    """
    if not data:
        raise ValueError("Empty audio file.")
    for parser in (_wav_duration, _mp3_duration, _mp4_duration, _webm_duration):
        try:
            dur = parser(data)
        except Exception:
            dur = None
        if dur is not None and dur >= 0:
            return float(dur)
    raise ValueError("Unsupported or unreadable audio format.")


def ensure_audio_duration_allowed(data: bytes) -> float:
    """Raise ValueError if duration is missing or exceeds the paid-STT budget."""
    duration = audio_duration_seconds(data)
    if duration > MAX_AUDIO_DURATION_SECONDS:
        raise ValueError(
            f"Audio too long (max {int(MAX_AUDIO_DURATION_SECONDS)} seconds)."
        )
    return duration
