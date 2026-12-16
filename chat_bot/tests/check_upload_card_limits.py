"""Fails if upload sniffing / decode bounds regress."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.upload_limits import (  # noqa: E402

    sniff_upload_kind,
    jpeg_is_progressive,
    safe_decode_card_image,
    UnsafeImageError,
    MAX_UPLOAD_BYTES,
    MAX_IMAGE_FRAMES,
    MAX_IMAGE_DIMENSION,
    MAX_IMAGE_PIXELS,
    MAX_IMAGE_DECODE_SECONDS,
    MAX_PDF_BYTES,
    UPLOADS_PER_MINUTE,
)


assert sniff_upload_kind(b"%PDF-1.4") == "pdf"
assert sniff_upload_kind(b"\xff\xd8\xff\xe0rest") == "image"
assert sniff_upload_kind(b"\x89PNG\r\n\x1a\nxxxx") == "image"
assert sniff_upload_kind(b"GIF89a....") == "image"
assert sniff_upload_kind(b"RIFF....WEBP....") == "image"
assert sniff_upload_kind(b"not-a-file") is None
assert sniff_upload_kind(b"") is None
assert MAX_UPLOAD_BYTES <= 5 * 1024 * 1024
assert MAX_PDF_BYTES <= 8 * 1024 * 1024
assert MAX_IMAGE_FRAMES <= 1
assert MAX_IMAGE_DIMENSION <= 4096
assert MAX_IMAGE_PIXELS <= 8_000_000
assert MAX_IMAGE_DECODE_SECONDS <= 3.0
assert UPLOADS_PER_MINUTE <= 6

# Minimal baseline JPEG (SOF0 baseline, not progressive).
_BASELINE = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000"
    "ffdb004300080606070605080707070909080a0c14"
    "0d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e"
    "2720222c231c1c2837292c30313434341f27393d38"
    "323c2e333432"
    "ffc0000b080001000101011100"
    "ffc40014100100000000000000000000000000000000"
    "ffda0008010100003f00bf"
    "ffd9"
)
assert not jpeg_is_progressive(_BASELINE)

# Progressive SOF2 marker after APPn-like segment.
_PROG = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xc2\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    b"\xff\xd9"
)
assert jpeg_is_progressive(_PROG)
try:
    safe_decode_card_image(_PROG)
    raise SystemExit("FAIL: progressive JPEG must be rejected")
except UnsafeImageError:
    pass

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
fn = src[src.find("def upload_card_api") : src.find("def upload_card_api") + 4500]
assert "content_type.startswith" not in fn, "still trusts client content_type"
assert "save_all=True" not in fn, "still expands all frames"
assert "sniff_upload_kind" in fn
assert "safe_decode_card_image" in fn
assert "img.convert(" not in fn, "still fully converts without safe_decode helper"
assert "UPLOADS_PER_MINUTE" in fn
assert "upload_card_rate:" in fn
assert "upload_card_rate_ip:" in fn
assert "MAX_PDF_BYTES" in fn
print("OK: upload_card_api bounds decode work (progressive reject + timeout)")
