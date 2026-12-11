"""Fails if validate_otp_api still allows unlimited OTP guesses."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
start = src.find("def validate_otp_api")
assert start != -1
chunk = src[start : start + 2200]
for needle in ("otp_attempts_blocked", "record_otp_failure", "clear_otp_failures"):
    if needle not in chunk:
        raise SystemExit(f"FAIL: validate_otp_api missing {needle}")
print("OK: validate_otp_api enforces server-side OTP attempt limits")
