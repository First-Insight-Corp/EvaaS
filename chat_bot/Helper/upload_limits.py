"""Limits and sniffing for untrusted insurance-card uploads."""
from __future__ import annotations

import io
import multiprocessing
from typing import BinaryIO, Optional, Tuple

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
UPLOAD_RATE_WINDOW_SECONDS = 60
# Wall-clock budget for load+convert of one untrusted image (killed on timeout).
MAX_IMAGE_DECODE_SECONDS = 2.0

_IMAGE_MAGICS = (
    (b"\xff\xd8\xff", "image"),  # JPEG
    (b"\x89PNG\r\n\x1a\n", "image"),  # PNG
    (b"GIF87a", "image"),
    (b"GIF89a", "image"),
    (b"BM", "image"),  # BMP
)

# Only baseline DCT (SOF0) is accepted for insurance-card JPEGs.
_JPEG_BASELINE_SOF = frozenset({0xC0})
# Progressive / hierarchical / exotic SOF — reject.
_JPEG_PROGRESSIVE_SOF = frozenset(
    {
        0xC2,  # SOF2 progressive DCT
        0xC5,  # SOF5 differential sequential
        0xC6,  # SOF6 progressive differential
        0xC7,  # SOF7 differential lossless
        0xC9,  # SOF9 extended sequential arithmetic
        0xCA,  # SOF10 progressive arithmetic
        0xCB,  # SOF11 lossless arithmetic
        0xCD,  # SOF13 differential sequential arithmetic
        0xCE,  # SOF14 progressive differential arithmetic
        0xCF,  # SOF15 differential lossless arithmetic
        0xC1,  # SOF1 extended sequential — not needed for cards; reject
        0xC3,  # SOF3 lossless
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
    """
    True if the JPEG must be rejected as progressive/unsafe.

    Fail closed: any incomplete or unparseable marker stream is treated as
    progressive so crafted headers cannot bypass the check.
    """
    if not data.startswith(b"\xff\xd8"):
        return False
    i = 2
    n = len(data)
    saw_baseline_sof = False
    saw_sos = False
    while i < n:
        if data[i] != 0xFF:
            # Unexpected entropy/garbage before SOS — fail closed.
            return True
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return True
        marker = data[i]
        i += 1
        if marker in (0xD8,):  # nested SOI — odd; fail closed
            return True
        if marker == 0xD9:  # EOI before SOS
            return True
        if marker == 0xDA:  # SOS
            saw_sos = True
            break
        if marker in _JPEG_PROGRESSIVE_SOF:
            return True
        if marker in _JPEG_BASELINE_SOF:
            saw_baseline_sof = True
        # Standalone markers have no length
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if i + 1 >= n:
            return True
        seg_len = (data[i] << 8) | data[i + 1]
        if seg_len < 2:
            return True
        i += seg_len
        if i > n:
            return True
    if not saw_sos or not saw_baseline_sof:
        return True
    return False


class UnsafeImageError(ValueError):
    """Raised when an upload fails structural or decode-budget checks."""


def _decode_to_rgb(img: Image.Image) -> Image.Image:
    img.draft("RGB", (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION))
    img.load()
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _validate_and_decode_rgb(data: bytes) -> Tuple[int, int, bytes]:
    """Decode in-process; used inside a killable child. Returns (w, h, rgb_bytes)."""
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
    except UnsafeImageError:
        raise
    except Exception as exc:
        raise UnsafeImageError("Invalid image file.") from exc

    try:
        img = Image.open(io.BytesIO(data))
    except Exception as exc:
        raise UnsafeImageError("Invalid image file.") from exc

    # Pillow's own progressive flag — do not trust only the hand parser.
    if (img.format or "").upper() == "JPEG" and bool(img.info.get("progression")):
        raise UnsafeImageError("Progressive JPEG is not allowed.")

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

    try:
        img.seek(0)
    except Exception:
        pass

    rgb = _decode_to_rgb(img)
    return rgb.size[0], rgb.size[1], rgb.tobytes()


def _decode_worker(data: bytes, conn) -> None:
    """Child process entry — parent terminates this on timeout."""
    try:
        w, h, raw = _validate_and_decode_rgb(data)
        conn.send(("ok", w, h, raw))
    except UnsafeImageError as exc:
        conn.send(("unsafe", str(exc)))
    except Exception as exc:
        conn.send(("err", type(exc).__name__))
    finally:
        try:
            conn.close()
        except Exception:
            pass


def safe_decode_card_image(data: bytes) -> Image.Image:
    """
    Decode an insurance-card image with bounds on pixels, progressive JPEG,
    frames, and a hard wall-clock kill for decode work.

    Decode runs in a child process so timeout can terminate CPU work; a thread
    pool future alone cannot stop Pillow once load() has started.
    """
    if not data:
        raise UnsafeImageError("Invalid image file.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UnsafeImageError("File too large.")
    # Cheap fail-closed gate before spawning a process.
    if data.startswith(b"\xff\xd8") and jpeg_is_progressive(data):
        raise UnsafeImageError("Progressive JPEG is not allowed.")

    ctx = multiprocessing.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_decode_worker, args=(data, child_conn))
    try:
        proc.start()
    except Exception as exc:
        # Never fall back to unbounded in-process decode.
        try:
            child_conn.close()
            parent_conn.close()
        except Exception:
            pass
        raise UnsafeImageError("Image decode unavailable.") from exc
    child_conn.close()
    msg = None
    try:
        if not parent_conn.poll(MAX_IMAGE_DECODE_SECONDS):
            proc.terminate()
            proc.join(1.0)
            if proc.is_alive():
                proc.kill()
                proc.join(1.0)
            raise UnsafeImageError("Image decode timed out.")
        try:
            msg = parent_conn.recv()
        except EOFError as exc:
            raise UnsafeImageError("Invalid image file.") from exc
    finally:
        parent_conn.close()
        if proc.is_alive():
            proc.terminate()
            proc.join(1.0)
            if proc.is_alive():
                proc.kill()
                proc.join(1.0)

    kind = msg[0] if msg else "err"
    if kind == "ok":
        _, width, height, raw = msg
        return Image.frombytes("RGB", (int(width), int(height)), raw)
    if kind == "unsafe":
        raise UnsafeImageError(msg[1] or "Invalid image file.")
    raise UnsafeImageError("Invalid image file.")


def upload_card_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """Atomic visitor+IP throttle for upload_card_api (guest JWTs remint freely)."""
    from django.core.cache import cache

    if request is not None and not client_ip:
        from chat_bot.Helper.chat_limits import client_ip_from_request

        client_ip = client_ip_from_request(request)

    def _bump(key: str) -> bool:
        if cache.add(key, 1, timeout=UPLOAD_RATE_WINDOW_SECONDS):
            return False
        try:
            used = int(cache.incr(key))
        except ValueError:
            cache.set(key, 1, timeout=UPLOAD_RATE_WINDOW_SECONDS)
            return False
        return used > UPLOADS_PER_MINUTE

    if session_id and _bump(f"upload_card_rate:{session_id}"):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _bump(f"upload_card_rate_ip:{ip}")
