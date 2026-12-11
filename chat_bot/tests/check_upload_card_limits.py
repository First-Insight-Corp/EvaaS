"""Fails if upload sniffing / limits regress."""
from chat_bot.Helper.upload_limits import (
    sniff_upload_kind,
    MAX_UPLOAD_BYTES,
    MAX_IMAGE_FRAMES,
    MAX_IMAGE_DIMENSION,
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
assert MAX_IMAGE_FRAMES <= 2
assert MAX_IMAGE_DIMENSION <= 4096
assert UPLOADS_PER_MINUTE <= 6

from pathlib import Path
src = (Path(__file__).resolve().parents[1] / "views.py").read_text(encoding="utf-8", errors="replace")
fn = src[src.find("def upload_card_api") : src.find("def upload_card_api") + 3500]
assert "content_type.startswith" not in fn, "still trusts client content_type"
assert "save_all=True" not in fn, "still expands all frames"
assert "sniff_upload_kind" in fn
assert "MAX_IMAGE_DIMENSION" in fn
assert "UPLOADS_PER_MINUTE" in fn
assert "upload_card_rate:" in fn
assert "MAX_PDF_BYTES" in fn
print("OK: upload_card_api limits and magic-byte sniffing in place")
