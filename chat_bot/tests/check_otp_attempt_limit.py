"""Fails if OTP lockouts can be reset via attacker-controlled validate fields."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

stub = ModuleType("chat_bot.redis_session")
stub.redis_set = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_get = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_delete = lambda *a, **k: None  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper.verified_patient import (  # noqa: E402
    _otp_attempt_keys,
    otp_recipient_key,
)

challenge = {
    "is_sms": False,
    "is_email": True,
    "phone": "",
    "email": "victim@example.com",
}
# Keys must come from challenge recipients, not validate-body / practice label.
a = _otp_attempt_keys("sess-1", "practice_a", challenge=challenge)
b = _otp_attempt_keys("sess-2", "practice_b", challenge=challenge)
assert a[0] == b[0] == "otp_fail_recipient:email:victim@example.com"
assert "sess-1" not in a[0]
assert otp_recipient_key(challenge) == "email:victim@example.com"

# Attacker-typed validate body must not be accepted as the key source.
try:
    _otp_attempt_keys("sess-1", "p", data={"email_id": "attacker@x.com"})
    raise SystemExit("FAIL: attempt keys must require challenge")
except ValueError:
    pass

src = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
send = src[src.find("def send_otp_api") : src.find("def validate_otp_api")]
assert "otp_send_blocked" in send and "record_otp_send" in send

val = src[src.find("def validate_otp_api") : src.find("def validate_otp_api") + 2800]
assert "challenge=challenge" in val
# clear only after successful bind
clear_idx = val.find("clear_otp_failures")
store_idx = val.find("store_otp_verified_identity")
assert store_idx != -1 and clear_idx != -1 and store_idx < clear_idx

vp = (ROOT / "Helper" / "verified_patient.py").read_text(encoding="utf-8", errors="replace")
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "otp_fail_recipient:" in code
assert not re.search(r'otp_fail_session:\{session_id\}"', code)
print("OK: OTP lockouts key on challenge recipients; send limited; clear after bind")
