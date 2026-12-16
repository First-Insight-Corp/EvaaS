"""Fails if handoff_to_staff accepts attacker-chosen phones without OTP + rate limit."""
from pathlib import Path
from types import ModuleType
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
limits = (ROOT / "Helper" / "chat_limits.py").read_text(
    encoding="utf-8", errors="replace"
)
vp_src = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)

m = re.search(r"def handoff_to_staff\(.*?\n(?=\ndef |\Z)", views, re.S)
assert m, "missing handoff_to_staff"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

fail = False
for needle, label in (
    ("deny_unbound_handoff_phone", "OTP gate"),
    ("get_otp_bound_handoff_phone", "bound phone"),
    ("handoff_rate_limited", "rate limit"),
):
    if needle not in body:
        print(f"FAIL: handoff_to_staff missing {label} ({needle})")
        fail = True
    else:
        print(f"OK: handoff_to_staff uses {label}")

if re.search(
    r"phoneNumber\s*=\s*re\.sub|raw_phone\s*=\s*data\.get\(\s*['\"]phoneNumber",
    body,
):
    print("FAIL: handoff still derives phone from request body")
    fail = True
elif "get_otp_bound_handoff_phone" not in body:
    print("FAIL: handoff still uses client phoneNumber without OTP bind")
    fail = True
else:
    print("OK: handoff phone comes from OTP binding")

if "def get_otp_bound_handoff_phone" not in vp_src:
    print("FAIL: missing get_otp_bound_handoff_phone helper")
    fail = True
else:
    print("OK: verified_patient exposes handoff phone helper")

if "def handoff_rate_limited" not in limits:
    print("FAIL: missing handoff_rate_limited")
    fail = True
else:
    print("OK: chat_limits exposes handoff_rate_limited")

# Behavioral: stub redis so we can import verified_patient without the redis package.
sys.path.insert(0, str(ROOT.parent))


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict = {}

    def set(self, session_id: str, key: str, value, expire_seconds: int = 3600) -> None:
        self.store[(session_id, key)] = value

    def get(self, session_id: str, key: str, default=None):
        return self.store.get((session_id, key), default)

    def delete(self, session_id: str, key: str) -> None:
        self.store.pop((session_id, key), None)


fake = _FakeRedis()


def _cas(session_id, key, expected_identity_id, new_value, expire_seconds=3600):  # type: ignore[no-untyped-def]
    cur = fake.get(session_id, key)
    if not isinstance(cur, dict):
        return False
    if str(cur.get("identity_id") or "") != str(expected_identity_id):
        return False
    fake.set(session_id, key, new_value, expire_seconds)
    return True


stub = ModuleType("chat_bot.redis_session")
stub.redis_set = fake.set  # type: ignore[attr-defined]
stub.redis_get = fake.get  # type: ignore[attr-defined]
stub.redis_delete = fake.delete  # type: ignore[attr-defined]
stub.redis_hset_cas_identity = _cas  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

# Minimal django.http stub for deny_* helpers.
django_mod = ModuleType("django")
django_http = ModuleType("django.http")


class _JsonResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status


django_http.JsonResponse = _JsonResponse  # type: ignore[attr-defined]
sys.modules["django"] = django_mod
sys.modules["django.http"] = django_http

from chat_bot.Helper import verified_patient as vp_mod  # noqa: E402

sid = "handoff-otp-gate-test"
practice = "demo"
bot = "bot-1"
fake.delete(sid, vp_mod.VERIFIED_IDENTITY_KEY)
assert vp_mod.get_otp_bound_handoff_phone(sid, practice, bot_id=bot) is None
denied = vp_mod.deny_unbound_handoff_phone(sid, practice, bot_id=bot)
assert denied is not None and getattr(denied, "status_code", None) == 403

fake.set(
    sid,
    vp_mod.VERIFIED_IDENTITY_KEY,
    {
        "practice": practice,
        "bot_id": bot,
        "account_id": "acct",
        "phone": "5551234567",
        "email": "",
        "first_name": "a",
        "last_name": "b",
        "dob": "2000-01-01",
        "patient_id": None,
        "customer_id": None,
    },
)
assert vp_mod.get_otp_bound_handoff_phone(sid, practice, bot_id=bot) == "5551234567"
assert vp_mod.get_otp_bound_handoff_phone(sid, practice, bot_id="other") is None
assert vp_mod.deny_unbound_handoff_phone(sid, practice, bot_id=bot) is None

fake.set(
    sid,
    vp_mod.VERIFIED_IDENTITY_KEY,
    {
        "practice": practice,
        "bot_id": bot,
        "account_id": "acct",
        "phone": "",
        "email": "a@b.co",
        "first_name": "a",
        "last_name": "b",
        "dob": "2000-01-01",
        "patient_id": None,
        "customer_id": None,
    },
)
assert vp_mod.get_otp_bound_handoff_phone(sid, practice, bot_id=bot) is None
print("OK: handoff phone binding rejects unbound / wrong-bot / email-only")

raise SystemExit(1 if fail else 0)
