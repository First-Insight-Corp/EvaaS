"""Fails if chat saves still attribute messages from request-body customer/phone."""
from pathlib import Path
from types import ModuleType
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
vp_src = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)


def _fn(src: str, name: str, length: int = 4500) -> str:
    i = src.find(f"def {name}")
    assert i != -1, name
    return src[i : i + length]


fail = False
assert "def get_chat_logging_attribution" in vp_src

# chat_history_api must overwrite customerId/patientPhone from OTP binding.
cha = _fn(views, "chat_history_api", 2200)
active = "\n".join(
    line for line in cha.splitlines() if not line.lstrip().startswith("#")
)
if "get_chat_logging_attribution" not in active:
    print("FAIL: chat_history_api missing OTP attribution overwrite")
    fail = True
else:
    print("OK: chat_history_api forces OTP-bound customerId/phone")
if 'item["customerId"] = attr["customer_id"]' not in active:
    print("FAIL: chat_history_api does not set customerId from attr")
    fail = True

# chatbot_view must not use data.get('customer_id') / phone_number for logging.
cv = _fn(views, "chatbot_view", 6000)
cv_active = "\n".join(
    line for line in cv.splitlines() if not line.lstrip().startswith("#")
)
if "get_chat_logging_attribution" not in cv_active:
    print("FAIL: chatbot_view missing get_chat_logging_attribution")
    fail = True
else:
    print("OK: chatbot_view uses get_chat_logging_attribution")
if re.search(r"customer_id\s*=\s*data\.get\(\s*['\"]customer_id['\"]", cv_active):
    print("FAIL: chatbot_view still takes customer_id from request body")
    fail = True
if re.search(r"phone_number\s*=\s*data\.get\(\s*['\"]phone_number['\"]", cv_active):
    print("FAIL: chatbot_view still takes phone_number from request body")
    fail = True

for fn in ("save_bot_chats", "save_user_chats", "save_user_ratings", "emergency_view", "history_update"):
    body = _fn(views, fn, 2500)
    active_fn = "\n".join(
        line for line in body.splitlines() if not line.lstrip().startswith("#")
    )
    if "get_chat_logging_attribution" not in active_fn:
        print(f"FAIL: {fn} missing get_chat_logging_attribution")
        fail = True
    else:
        print(f"OK: {fn} uses OTP chat attribution")

# Behavioral helper check with stubbed redis.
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

from chat_bot.Helper import verified_patient as vp  # noqa: E402

sid = "chat-attr-test"
practice = "demo"
bot = "bot-1"
assert vp.get_chat_logging_attribution(sid, practice, bot_id=bot) == {
    "customer_id": "0",
    "phone_number": "",
}
import time

fake.set(
    sid,
    vp.VERIFIED_IDENTITY_KEY,
    {
        "practice": practice,
        "bot_id": bot,
        "account_id": "acct",
        "identity_id": "id-1",
        "verified_at": time.time(),
        "phone": "5551234567",
        "email": "",
        "first_name": "a",
        "last_name": "b",
        "dob": "2000-01-01",
        "patient_id": "p1",
        "customer_id": "999",
    },
)
bound = vp.get_chat_logging_attribution(sid, practice, bot_id=bot)
assert bound == {"customer_id": "999", "phone_number": "5551234567"}
assert vp.get_chat_logging_attribution(sid, practice, bot_id="other") == {
    "customer_id": "0",
    "phone_number": "",
}
print("OK: get_chat_logging_attribution ignores unbound / wrong-bot sessions")

raise SystemExit(1 if fail else 0)
