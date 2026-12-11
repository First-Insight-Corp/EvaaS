"""Fails if a universal/hardcoded OTP bypass remains in live OTP validators."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FAIL = False
# Any early-return success when otp equals a literal constant.
bypass = re.compile(
    r"""(?:data\[['\"]otp['\"]\]|otp)\s*==\s*['\"]\d{4,8}['\"]"""
)

for path in ROOT.rglob("*.py"):
    if "tests" in path.parts:
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    # Ignore pure comments.
    code = "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )
    if bypass.search(code):
        print(f"FAIL: hardcoded OTP bypass still in {path.relative_to(ROOT)}")
        FAIL = True

if not FAIL:
    print("OK: no hardcoded OTP bypass in chat_bot")
raise SystemExit(1 if FAIL else 0)
