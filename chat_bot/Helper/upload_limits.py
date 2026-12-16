"""Limits and sniffing for untrusted insurance-card uploads."""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from typing import BinaryIO, Optional

from PIL import Image, ImageFile

# Hard caps against decompression / memory bombs (insurance cards are small).
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MiB per file
MAX_PDF_BYTES = 8 * 1024 * 1024  # 8 MiB assembled PDF
# Pixel / dimension caps bound the *output* bitmap; decode work needs extra guards.
MAX_IMAGE_PIXELS = 8_000_000
MAX_IMAGE_DIMENSION = 4096
MAX_IMAGE_FRAMES = 1
MAX_FILES = 2
UPLOADS_PER_MINUTE = 6
# Wall-clock budget for load+convert of one untrusted image (request worker).
MAX_IMAGE_DECODE_SECONDS = 2.0

_IMAGE_MAGICS = (
    (b"\xff\xd8\xff", "image"),  # JPEG
    (b"\x89PNG\r\n\x1a\n", "image"),  # PNG
    (b"GIF87a", "image"),
    (b"GIF89a", "image"),
    (b"BM", "image"),  # BMP
)

# JPEG SOF markers that indicate progressive / hierarchical scans (DoS-prone).
_JPEG_PROGRESSIVE_SOF = frozenset(
    {
        0xC2,  # SOF2 progressive DCT
        0xC6,  # SOF6 progressive differential
        0xCA,  # SOF10 progressive arithmetic
        0xCE,  # SOF14 progressive differential arithmetic
    }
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


def read_upload_capped(file_obj: BinaryIO, max_bytes: int = MAX_UPLOAD_BYTES) -> bytes:
    """Read at most max_bytes from an upload; raise ValueError if larger."""
    chunks: list[bytes] = []
    total = 0
    while True:
        block = file_obj.read(64 * 1024)
        if not block:
            break
        total += len(block)
        if total > max_bytes:
            raise ValueError("File too large.")
        chunks.append(block)
    return b"".join(chunks)


def jpeg_is_progressive(data: bytes) -> bool:
    """True if the JPEG uses progressive/hierarchical SOF markers."""
    if not data.startswith(b"\xff\xd8"):
        return False
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9):  # SOI / EOI
            continue
        if marker == 0xDA:  # SOS — past headers
            break
        if marker in _JPEG_PROGRESSIVE_SOF:
            return True
        if i + 1 >= n:
            break
        # Standalone markers have no length
        if marker in (0x01,) or 0xD0 <= marker <= 0xD7:
            continue
        seg_len = (data[i] << 8) | data[i + 1]
        if seg_len < 2:
            break
        i += seg_len
    return False


class UnsafeImageError(ValueError):
    """Raised when an upload fails structural or decode-budget checks."""


def _decode_to_rgb(img: Image.Image) -> Image.Image:
    img.draft("RGB", (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION))
    img.load()
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def safe_decode_card_image(data: bytes) -> Image.Image:
    """
    Decode an insurance-card image with bounds on pixels, progressive JPEG,
    frames, and wall-clock decode time. Runs in the caller process; reject
    pathological inputs rather than fully expanding them.
    """
    if not data:
        raise UnsafeImageError("Invalid image file.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UnsafeImageError("File too large.")
    if data.startswith(b"\xff\xd8") and jpeg_is_progressive(data):
        raise UnsafeImageError("Progressive JPEG is not allowed.")

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    ImageFile.LOAD_TRUNCATED_IMAGES = False

    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
    except Image.DecompressionBombError as exc:
        raise UnsafeImageError("Image exceeds safe size limits.") from exc
    except Exception as exc:
        raise UnsafeImageError("Invalid image file.") from exc

    try:
        img = Image.open(io.BytesIO(data))
    except Exception as exc:
        raise UnsafeImageError("Invalid image file.") from exc

    width, height = img.size
    if width <= 0 or height <= 0:
        raise UnsafeImageError("Invalid image file.")
    if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise UnsafeImageError("Image dimensions too large.")
    if width * height > MAX_IMAGE_PIXELS:
        raise UnsafeImageError("Image exceeds safe size limits.")

    n_frames = int(getattr(img, "n_frames", 1) or 1)
    if n_frames > MAX_IMAGE_FRAMES:
        raise UnsafeImageError("Too many image frames.")

    # Prefer first frame only; never expand multi-frame animations.
    try:
        img.seek(0)
    except Exception:
        pass

    # Bound decode work: draft + load/convert under a short timeout.
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_decode_to_rgb, img)
        try:
            return fut.result(timeout=MAX_IMAGE_DECODE_SECONDS)
        except FuturesTimeout as exc:
            raise UnsafeImageError("Image decode timed out.") from exc
        except Image.DecompressionBombError as exc:
            raise UnsafeImageError("Image exceeds safe size limits.") from exc
        except UnsafeImageError:
            raise
        except Exception as exc:
            raise UnsafeImageError("Invalid image file.") from exc
