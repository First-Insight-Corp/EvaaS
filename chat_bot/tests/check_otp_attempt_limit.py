"""Fails if OTP lockouts race, refill forever, or leave an outstanding code valid."""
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
    MAX_OTP_RECIPIENT_FAILURES_LIFETIME,
    OTP_RECIPIENT_FAILURE_TTL_SECONDS,
    OTP_RECIPIENT_LIFETIME_TTL_SECONDS,
    _otp_attempt_keys,
    _otp_recipient_lifetime_failure_key,
    clear_otp_failures,
    get_otp_challenge,
    otp_recipient_key,
    remember_otp_challenge,
    reserve_otp_attempt,
)

challenge = {
    "is_sms": False,
    "is_email": True,
    "phone": "",
    "email": "victim@example.com",
    "challenge_id": "cid-test",
    "fail_count": 0,
}
a = _otp_attempt_keys("sess-1", "practice_a", challenge=challenge)
b = _otp_attempt_keys("sess-2", "practice_b", challenge=challenge)
assert a[0] == b[0] == "otp_fail_recipient_daily:email:victim@example.com"
assert "otp_fail_code:sess-1:cid-test" in a
# Lifetime budget must not be in the clearable key set.
assert all("lifetime" not in k for k in a)
assert otp_recipient_key(challenge) == "email:victim@example.com"

try:
    _otp_attempt_keys("sess-1", "p", data={"email_id": "attacker@x.com"})
    raise SystemExit("FAIL: attempt keys must require challenge")
except ValueError:
    pass

# Parallel-style reservations: each consumes a slot before any backend answer.
sid = "visitor-otp-1"
_store.clear()
_cache_data.clear()
remember_otp_challenge(
    sid, phone="", email="victim@example.com", is_sms=False, is_email=True
)
ch = get_otp_challenge(sid)
assert ch is not None and ch.get("challenge_id")
allowed = 0
for _ in range(MAX_OTP_ATTEMPTS + 5):
    ok, live = reserve_otp_attempt(sid, "practice", challenge=ch)
    if ok:
        allowed += 1
        ch = live or ch
    else:
        break
assert allowed == MAX_OTP_ATTEMPTS, f"FAIL: expected {MAX_OTP_ATTEMPTS} reserved guesses, got {allowed}"
assert get_otp_challenge(sid) is None, "FAIL: exhausted challenge must be retired"

# Lifetime cap must stay far below a 4-digit OTP keyspace and not refill daily.
assert MAX_OTP_RECIPIENT_FAILURES_LIFETIME < 100
assert MAX_OTP_RECIPIENT_FAILURES_LIFETIME < 10000 / 50
assert OTP_RECIPIENT_LIFETIME_TTL_SECONDS >= 365 * 24 * 60 * 60
assert OTP_RECIPIENT_FAILURE_TTL_SECONDS >= 24 * 60 * 60
assert MAX_OTP_RECIPIENT_FAILURES > MAX_OTP_ATTEMPTS
assert MAX_OTP_RECIPIENT_FAILURES_LIFETIME > MAX_OTP_RECIPIENT_FAILURES

# Successful validate must not wipe the lifetime recipient budget.
_store.clear()
_cache_data.clear()
remember_otp_challenge(
    sid, phone="", email="victim2@example.com", is_sms=False, is_email=True
)
ch = get_otp_challenge(sid)
assert ch is not None
for _ in range(3):
    ok, live = reserve_otp_attempt(sid, "practice", challenge=ch)
    assert ok
    ch = live or ch
life_key = _otp_recipient_lifetime_failure_key(ch)
assert int(_cache_data.get(life_key) or 0) == 3
clear_otp_failures(sid, "practice", challenge=ch)
assert int(_cache_data.get(life_key) or 0) == 3, (
    "FAIL: clear_otp_failures wiped lifetime recipient budget"
)

src = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
send = src[src.find("def send_otp_api") : src.find("def validate_otp_api")]
assert "otp_send_blocked" in send and "record_otp_send" in send

val_start = src.find("def validate_otp_api")
val_end = src.find("\ndef ", val_start + 1)
val = src[val_start : val_end if val_end != -1 else val_start + 5000]
assert "reserve_otp_attempt" in val
reserve_idx = val.find("reserve_otp_attempt(")
backend_idx = val.find('f"{base_url}CB_ValidateOTP"')
assert reserve_idx != -1 and backend_idx != -1 and reserve_idx < backend_idx
assert "challenge=live" in val
clear_idx = val.find("clear_otp_failures")
store_idx = val.find("store_otp_verified_identity")
assert store_idx != -1 and clear_idx != -1 and store_idx < clear_idx

vp = (ROOT / "Helper" / "verified_patient.py").read_text(encoding="utf-8", errors="replace")
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "reserve_otp_attempt" in code
assert "otp_fail_recipient_lifetime:" in code
assert "MAX_OTP_RECIPIENT_FAILURES_LIFETIME" in code
assert "OTP_ATTEMPT_WINDOW_SECONDS" not in code
assert "clear_otp_challenge(session_id)" in code
print("OK: OTP lifetime recipient budget survives success; daily/code caps still apply")
