"""Fails if send_email_transcription can email arbitrary recipients without OTP."""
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

m = re.search(
    r"def send_email_transcription\(.*?\n(?=\ndef |\Z)", views, re.S
)
assert m, "missing send_email_transcription"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

fail = False
for needle, label in (
    ("deny_unbound_email", "OTP gate"),
    ("get_otp_bound_email", "bound email"),
    ("transcribe_email_rate_limited", "rate limit"),
):
    if needle not in body:
        print(f"FAIL: send_email_transcription missing {label} ({needle})")
        fail = True
    else:
        print(f"OK: send_email_transcription uses {label}")

if re.search(
    r"recipientAddress\s*=\s*data\.get\(\s*['\"]recipientAddress",
    body,
):
    print("FAIL: still takes recipientAddress from request body")
    fail = True
else:
    print("OK: recipient comes from OTP binding, not request body")

if "def get_otp_bound_email" not in vp_src:
    print("FAIL: missing get_otp_bound_email")
    fail = True
if "def transcribe_email_rate_limited" not in limits:
    print("FAIL: missing transcribe_email_rate_limited")
    fail = True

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
django_mod = ModuleType("django")
django_http = ModuleType("django.http")


class _JsonResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status


django_http.JsonResponse = _JsonResponse  # type: ignore[attr-defined]
sys.modules["django"] = django_mod
sys.modules["django.http"] = django_http

from chat_bot.Helper import verified_patient as vp  # noqa: E402

sid = "email-otp-gate"
practice = "demo"
bot = "bot-1"
assert vp.get_otp_bound_email(sid, practice, bot_id=bot) is None
assert vp.deny_unbound_email(sid, practice, bot_id=bot) is not None
import time as _time

_live = {
    "practice": practice,
    "bot_id": bot,
    "account_id": "acct",
    "identity_id": "id-email-1",
    "verified_at": _time.time(),
    "phone": "",
    "email": "patient@example.com",
    "first_name": "a",
    "last_name": "b",
    "dob": "2000-01-01",
    "patient_id": None,
    "customer_id": None,
}
fake.set(sid, vp.VERIFIED_IDENTITY_KEY, _live)
assert vp.get_otp_bound_email(sid, practice, bot_id=bot) == "patient@example.com"
assert vp.get_otp_bound_email(sid, practice, bot_id="other") is None
# Phone-only identity cannot send email transcription.
fake.set(
    sid,
    vp.VERIFIED_IDENTITY_KEY,
    {
        "practice": practice,
        "bot_id": bot,
        "account_id": "acct",
        "identity_id": "id-phone-1",
        "verified_at": _time.time(),
        "phone": "5551234567",
        "email": "",
        "first_name": "a",
        "last_name": "b",
        "dob": "2000-01-01",
        "patient_id": None,
        "customer_id": None,
    },
)
assert vp.get_otp_bound_email(sid, practice, bot_id=bot) is None
print("OK: transcription email binding rejects unbound / wrong-bot / phone-only")

raise SystemExit(1 if fail else 0)
