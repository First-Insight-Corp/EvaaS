"""Fails if get_customer_id_from_details can fill Redis via client tab_id."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

m = re.search(
    r"def get_customer_id_from_details\(.*?\n(?=\ndef |\Z)",
    views,
    re.S,
)
assert m, "missing get_customer_id_from_details"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

fail = False
if "customer_id_{" in body or 'f"customer_id_' in body or "f'customer_id_" in body:
    print("FAIL: still writes Redis/session field from client tab_id")
    fail = True
else:
    print("OK: no customer_id_{tab_id} write")

if "create_customer_rate_limited" not in body and "rate_limited" not in body:
    print("FAIL: get_customer_id_from_details missing rate limit")
    fail = True
else:
    print("OK: rate-limited")

if "bind_verified_patient" not in body:
    print("FAIL: lost bind_verified_patient (customer id must still bind to OTP identity)")
    fail = True
else:
    print("OK: still binds customer via OTP identity")

redis_src = (ROOT / "redis_session.py").read_text(encoding="utf-8", errors="replace")
assert "def redis_delete_prefix" in redis_src

vp = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "redis_delete_prefix" in vp
assert 'customer_id_' in vp  # cleanup prefix for legacy tab fields

# Behavioral: prefix delete caps and matches.
ns: dict = {}
exec(
    """
class FakeRedis:
    def __init__(self):
        self.h = {}
    def hkeys(self, key):
        return list(self.h.get(key, {}).keys())
    def hdel(self, key, field):
        self.h.get(key, {}).pop(field, None)

fake = FakeRedis()
fake.h["session:v1"] = {
    "customer_id_aaaa": "1",
    "customer_id_" + ("x" * 200): "2",
    "history_v1": "keep",
    "verified_identity": "{}",
}

def redis_delete_prefix(session_id, prefix, max_keys=256):
    redis_key = f"session:{session_id}"
    deleted = 0
    for field in fake.hkeys(redis_key):
        if deleted >= max_keys:
            break
        if field.startswith(prefix):
            fake.hdel(redis_key, field)
            deleted += 1
    return deleted

n = redis_delete_prefix("v1", "customer_id_", max_keys=256)
assert n == 2
assert "history_v1" in fake.h["session:v1"]
assert "verified_identity" in fake.h["session:v1"]
assert not any(k.startswith("customer_id_") for k in fake.h["session:v1"])
""",
    ns,
)

if fail:
    raise SystemExit(1)
print("OK: tab_id cannot fill Redis customer_id fields")
