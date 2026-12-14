"""Fails if OTP lockouts refill forever or leave an outstanding code valid."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

_store: dict = {}


def _redis_set(session_id, key, value, *a, **k):  # type: ignore[no-untyped-def]
    _store[(session_id, key)] = value


def _redis_get(session_id, key, *a, **k):  # type: ignore[no-untyped-def]
    return _store.get((session_id, key))


def _redis_delete(session_id, key, *a, **k):  # type: ignore[no-untyped-def]
    _store.pop((session_id, key), None)


stub = ModuleType("chat_bot.redis_session")
stub.redis_set = _redis_set  # type: ignore[attr-defined]
stub.redis_get = _redis_get  # type: ignore[attr-defined]
stub.redis_delete = _redis_delete  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

# Minimal django.core.cache stub for recipient totals / send counters.
dj_cache = ModuleType("django.core.cache")
_cache_data: dict = {}


class _Cache:
    def add(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        if key in _cache_data:
            return False
        _cache_data[key] = int(value)
        return True

    def incr(self, key):  # type: ignore[no-untyped-def]
        if key not in _cache_data:
            raise ValueError("missing")
        _cache_data[key] = int(_cache_data[key]) + 1
        return _cache_data[key]

    def get(self, key, default=None):  # type: ignore[no-untyped-def]
        return _cache_data.get(key, default)

    def set(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        _cache_data[key] = int(value)

    def delete(self, key):  # type: ignore[no-untyped-def]
        _cache_data.pop(key, None)


dj_cache.cache = _Cache()  # type: ignore[attr-defined]
sys.modules["django.core.cache"] = dj_cache
sys.modules.setdefault("django.core", ModuleType("django.core"))
sys.modules.setdefault("django", ModuleType("django"))

from chat_bot.Helper.verified_patient import (  # noqa: E402
    MAX_OTP_ATTEMPTS,
    MAX_OTP_RECIPIENT_FAILURES,
    OTP_RECIPIENT_FAILURE_TTL_SECONDS,
    _otp_attempt_keys,
    get_otp_challenge,
    otp_recipient_key,
    remember_otp_challenge,
    record_otp_failure,
)

challenge = {
    "is_sms": False,
    "is_email": True,
    "phone": "",
    "email": "victim@example.com",
    "fail_count": 0,
}
# Keys must come from challenge recipients, not validate-body / practice label.
a = _otp_attempt_keys("sess-1", "practice_a", challenge=challenge)
b = _otp_attempt_keys("sess-2", "practice_b", challenge=challenge)
assert a[0] == b[0] == "otp_fail_recipient_total:email:victim@example.com"
assert "sess-1" not in a[0]
assert otp_recipient_key(challenge) == "email:victim@example.com"

try:
    _otp_attempt_keys("sess-1", "p", data={"email_id": "attacker@x.com"})
    raise SystemExit("FAIL: attempt keys must require challenge")
except ValueError:
    pass

# Per-code cap retires the outstanding challenge (code cannot be retried).
sid = "visitor-otp-1"
_store.clear()
_cache_data.clear()
remember_otp_challenge(
    sid, phone="", email="victim@example.com", is_sms=False, is_email=True
)
ch = get_otp_challenge(sid)
assert ch is not None and ch.get("fail_count") == 0
for _ in range(MAX_OTP_ATTEMPTS):
    record_otp_failure(sid, "practice", challenge=ch)
    ch = get_otp_challenge(sid) or ch
assert get_otp_challenge(sid) is None, "FAIL: exhausted challenge must be retired"

# Recipient total uses a long TTL (not a forever-refilling 15-minute window).
assert OTP_RECIPIENT_FAILURE_TTL_SECONDS >= 24 * 60 * 60
assert MAX_OTP_RECIPIENT_FAILURES > MAX_OTP_ATTEMPTS

src = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
send = src[src.find("def send_otp_api") : src.find("def validate_otp_api")]
assert "otp_send_blocked" in send and "record_otp_send" in send

val = src[src.find("def validate_otp_api") : src.find("def validate_otp_api") + 3200]
assert "challenge=challenge" in val
assert "clear_otp_challenge" in val
clear_idx = val.find("clear_otp_failures")
store_idx = val.find("store_otp_verified_identity")
assert store_idx != -1 and clear_idx != -1 and store_idx < clear_idx

vp = (ROOT / "Helper" / "verified_patient.py").read_text(encoding="utf-8", errors="replace")
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "otp_fail_recipient_total:" in code
assert "fail_count" in code
assert "OTP_ATTEMPT_WINDOW_SECONDS" not in code
assert not re.search(r'otp_fail_session:\{session_id\}"', code)
# Lockout path must retire the challenge, not leave the code valid.
assert "clear_otp_challenge(session_id)" in code
print("OK: OTP per-code + recipient caps; exhausted challenges retired")
