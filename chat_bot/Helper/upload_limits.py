"""Limits and sniffing for untrusted insurance-card uploads."""
from __future__ import annotations

from typing import BinaryIO, Optional

# Hard caps against decompression / memory bombs (insurance cards are small).
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MiB per file
MAX_PDF_BYTES = 8 * 1024 * 1024  # 8 MiB assembled PDF
MAX_IMAGE_PIXELS = 20_000_000  # Pillow DecompressionBombError threshold
MAX_IMAGE_DIMENSION = 4096
MAX_IMAGE_FRAMES = 2
MAX_FILES = 2
UPLOADS_PER_MINUTE = 6

_IMAGE_MAGICS = (
    (b"\xff\xd8\xff", "image"),  # JPEG
    (b"\x89PNG\r\n\x1a\n", "image"),  # PNG
    (b"GIF87a", "image"),
    (b"GIF89a", "image"),
    (b"BM", "image"),  # BMP
)


def sniff_upload_kind(header: bytes) -> Optional[str]:
    """Return 'image', 'pdf', or None from file magic bytes (ignore client Content-Type)."""
    if not header:
        return None
    if header.startswith(b"%PDF"):
        return "pdf"
    for magic, kind in _IMAGE_MAGICS:
        if header.startswith(magic):
            return kind
    # RIFF....WEBP
    if len(header) >= 12 and header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image"
    # TIFF
    if header.startswith(b"II*\x00") or header.startswith(b"MM\x00*"):
        return "image"
    return None


def read_header(file_obj: BinaryIO, n: int = 16) -> bytes:
    pos = file_obj.tell()
    try:
        return file_obj.read(n) or b""
    finally:
        file_obj.seek(pos)
