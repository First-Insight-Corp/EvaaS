"""Fails if OTP attempt limits can be reset via client-chosen practice labels."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

# Avoid importing real redis just to inspect key shaping.
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_get = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_delete = lambda *a, **k: None  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper.verified_patient import _otp_attempt_keys  # noqa: E402

a = _otp_attempt_keys("sess-1", "practice_a", {"phone_number": "5551234567"})
b = _otp_attempt_keys("sess-1", "practice_b", {"phone_number": "5551234567"})
assert a == b, "FAIL: practice label still partitions OTP attempt keys"
assert all("practice_" not in k for k in a)

src = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
start = src.find("def validate_otp_api")
assert start != -1
chunk = src[start : start + 2200]
for needle in ("otp_attempts_blocked", "record_otp_failure", "clear_otp_failures"):
    if needle not in chunk:
        raise SystemExit(f"FAIL: validate_otp_api missing {needle}")

vp = (ROOT / "Helper" / "verified_patient.py").read_text(encoding="utf-8", errors="replace")
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "_bump_otp_failure" in code and "cache.incr" in code
assert not re.search(r'otp_fail_session:\{session_id\}:\{practice\}', code)
print("OK: OTP attempt limits ignore practice label and bump atomically")
