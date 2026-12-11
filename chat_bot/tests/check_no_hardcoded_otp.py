"""Fails if a universal/hardcoded OTP bypass remains in live OTP validators."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAIL = False
for rel in ("DataAccess/AppointmentDA.py", "Helper/utils_main.py"):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    if 'otp == "9753"' in text or "otp == 9753" in text or "['otp'] == \"9753\"" in text:
        print(f"FAIL: hardcoded OTP bypass still in {rel}")
        FAIL = True
    else:
        print(f"OK: no hardcoded OTP bypass in {rel}")
raise SystemExit(1 if FAIL else 0)
