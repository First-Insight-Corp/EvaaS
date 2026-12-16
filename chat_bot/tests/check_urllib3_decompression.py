"""Fails if urllib3 is still vulnerable to Content-Encoding decompression bombs."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
req = (ROOT / "requirements.txt").read_text(encoding="utf-8", errors="replace")
m = re.search(r"(?m)^urllib3==([0-9.]+)\s*$", req)
assert m, "FAIL: urllib3 pin missing from requirements.txt"
parts = [int(x) for x in m.group(1).split(".")]
# CVE-2025-66471 / CVE-2025-66418 fixed in 2.6.0; prefer >=2.6.0 (2.7+ for later bypasses).
assert parts >= [2, 6, 0], f"FAIL: urllib3=={m.group(1)} is affected by CVE-2025-66471/66418"

limits = (ROOT / "chat_bot" / "Helper" / "url_fetch_limits.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "decode_content = False" in limits
assert "Content-Encoding" in limits
assert "Compressed audio downloads are not allowed" in limits
# Must not rely solely on iter_content (which can decode before size caps).
assert "response.raw.read" in limits
print(f"OK: urllib3=={m.group(1)} patched; download_limited disables Content-Encoding decode")
