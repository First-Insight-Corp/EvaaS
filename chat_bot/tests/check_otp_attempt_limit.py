"""Fails if OTP attempt limits can be reset via client-chosen practice labels."""
from pathlib import Path

from chat_bot.Helper.verified_patient import _otp_attempt_keys

# Same session/recipient must share counters across different path "practice" labels.
a = _otp_attempt_keys("sess-1", "practice_a", {"phone_number": "5551234567"})
b = _otp_attempt_keys("sess-1", "practice_b", {"phone_number": "5551234567"})
assert a == b, "FAIL: practice label still partitions OTP attempt keys"
assert "practice_a" not in a[0] and "practice_a" not in a[1]
assert "practice_b" not in b[0] and "practice_b" not in b[1]

src = (Path(__file__).resolve().parents[1] / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
start = src.find("def validate_otp_api")
assert start != -1
chunk = src[start : start + 2200]
for needle in ("otp_attempts_blocked", "record_otp_failure", "clear_otp_failures"):
    if needle not in chunk:
        raise SystemExit(f"FAIL: validate_otp_api missing {needle}")

vp = (Path(__file__).resolve().parents[1] / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "cache.incr" in code or "_bump_otp_failure" in code
assert 'f"otp_fail_session:{session_id}:{practice}"' not in code
print("OK: OTP attempt limits ignore practice label and bump atomically")
