"""Fails if visitor-keyed PHI outlives the OTP identity that produced it."""
import sys
import time
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict = {}

    def set(self, session_id: str, key: str, value, expire_seconds: int = 3600) -> None:
        self.store[(session_id, key)] = value

    def get(self, session_id: str, key: str, default=None):
        return self.store.get((session_id, key), default)

    def delete(self, session_id: str, key: str) -> None:
        self.store.pop((session_id, key), None)

    def hset_cas_identity(
        self,
        session_id: str,
        key: str,
        expected_identity_id: str,
        new_value: dict,
        expire_seconds: int = 3600,
    ) -> bool:
        cur = self.get(session_id, key)
        if not isinstance(cur, dict):
            return False
        if str(cur.get("identity_id") or "") != str(expected_identity_id):
            return False
        self.set(session_id, key, new_value, expire_seconds)
        return True


fake = _FakeRedis()
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = fake.set  # type: ignore[attr-defined]
stub.redis_get = fake.get  # type: ignore[attr-defined]
stub.redis_delete = fake.delete  # type: ignore[attr-defined]
stub.redis_hset_cas_identity = fake.hset_cas_identity  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper import verified_patient as vp  # noqa: E402

sid = "visitor-shared-browser"


def _otp(phone: str = "+15551112222") -> dict:
    vp.remember_otp_challenge(
        sid,
        phone=phone,
        email="",
        is_sms=True,
        is_email=False,
        bot_id="bot-1",
        account_id="acct-1",
    )
    vp.store_otp_verified_identity(
        sid,
        "demo",
        {
            "first_name": "Pat",
            "last_name": "ient",
            "phone_number": phone,
            "email_id": "",
            "dob": "01/01/1990",
        },
        bot_id="bot-1",
        account_id="acct-1",
    )
    identity = vp.get_verified_identity(sid)
    assert identity is not None
    return identity


identity = _otp()
# Simulate PHI written during the OTP session (keyed only by visitor_id).
fake.set(sid, f"history_{sid}", [{"role": "user", "content": "My DOB is 01/01/1990"}])
fake.set(sid, f"user_message_{sid}", "optical order for Pat")
assert fake.get(sid, vp.PHI_OWNER_IDENTITY_KEY) == identity["identity_id"]

# Expiry must scrub PHI, not only the identity key.
stale = dict(identity)
stale["verified_at"] = time.time() - (vp.VERIFIED_IDENTITY_MAX_AGE_SECONDS + 10)
fake.set(sid, vp.VERIFIED_IDENTITY_KEY, stale)
assert vp.get_verified_identity(sid) is None
assert fake.get(sid, f"history_{sid}") is None, "FAIL: history survived OTP expiry"
assert fake.get(sid, f"user_message_{sid}") is None, "FAIL: user_message survived OTP expiry"
assert fake.get(sid, vp.PHI_OWNER_IDENTITY_KEY) is None, "FAIL: phi owner stamp survived"

# ensure_visitor_phi_scope drops orphan stamped PHI if identity already gone.
_otp("+15553334444")
fake.set(sid, f"history_{sid}", [{"role": "assistant", "content": "Appointment at 3pm"}])
vp.clear_verified_identity(sid)
# clear already scrubbed; re-seed orphan stamp+history as a regression of partial clear.
fake.set(sid, vp.PHI_OWNER_IDENTITY_KEY, "orphan-id")
fake.set(sid, f"history_{sid}", [{"role": "user", "content": "still here"}])
vp.ensure_visitor_phi_scope(sid)
assert fake.get(sid, f"history_{sid}") is None, "FAIL: ensure left orphan PHI"

# New OTP on same JWT must not keep prior history.
first = _otp("+15555556666")
fake.set(sid, f"history_{sid}", [{"role": "user", "content": "patient A secrets"}])
second = _otp("+15557778888")
assert first["identity_id"] != second["identity_id"]
assert fake.get(sid, f"history_{sid}") is None, "FAIL: new OTP kept prior patient history"
assert fake.get(sid, vp.PHI_OWNER_IDENTITY_KEY) == second["identity_id"]

# Structural: history helpers must call ensure_visitor_phi_scope.
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
for name in ("get_chat_history_1", "update_chat_history", "chatbot_view"):
    idx = views.find(f"def {name}")
    assert idx >= 0, f"missing {name}"
    chunk = views[idx : idx + 2500]
    active = "\n".join(ln for ln in chunk.splitlines() if not ln.lstrip().startswith("#"))
    assert "ensure_visitor_phi_scope" in active, f"FAIL: {name} missing ensure_visitor_phi_scope"

vp_src = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "def clear_visitor_phi_state" in vp_src
assert "clear_visitor_phi_state" in vp_src[
    vp_src.find("def clear_verified_identity") : vp_src.find("def clear_verified_identity")
    + 800
]
assert "PHI_OWNER_IDENTITY_KEY" in vp_src
assert "BACKEND_TRANSCRIPT_OWNER_KEY" in vp_src
assert "VISITOR_PHI_STARTED_AT_KEY" in vp_src
assert "VISITOR_PHI_MAX_AGE_SECONDS" in vp_src
assert "touch_visitor_phi_lifetime" in vp_src
assert "_enforce_visitor_phi_max_age" in vp_src
assert "UserProfile" in vp_src and "ChatHistory" in vp_src

# Pre-OTP PHI (no owner stamp) must still expire — not the full guest JWT life.
pre_sid = "visitor-pre-otp-phi"
fake.set(pre_sid, f"history_{pre_sid}", [{"role": "user", "content": "My DOB is 01/01/1990"}])
vp.touch_visitor_phi_lifetime(pre_sid)
assert fake.get(pre_sid, vp.VISITOR_PHI_STARTED_AT_KEY) is not None
# Within window — keep.
vp.ensure_visitor_phi_scope(pre_sid)
assert fake.get(pre_sid, f"history_{pre_sid}") is not None, "FAIL: scrubbed pre-OTP PHI too early"
# Past max age — scrub even with no PHI_OWNER stamp.
fake.set(
    pre_sid,
    vp.VISITOR_PHI_STARTED_AT_KEY,
    time.time() - (vp.VISITOR_PHI_MAX_AGE_SECONDS + 10),
)
vp.ensure_visitor_phi_scope(pre_sid)
assert fake.get(pre_sid, f"history_{pre_sid}") is None, (
    "FAIL: pre-OTP history survived VISITOR_PHI_MAX_AGE_SECONDS"
)
assert fake.get(pre_sid, vp.VISITOR_PHI_STARTED_AT_KEY) is None

# Legacy unstamped PHI gets a clock on first ensure (not left for guest JWT life).
legacy = "visitor-legacy-unstamped"
fake.set(legacy, f"history_{legacy}", [{"role": "user", "content": "name Pat"}])
vp.ensure_visitor_phi_scope(legacy)
assert fake.get(legacy, vp.VISITOR_PHI_STARTED_AT_KEY) is not None, (
    "FAIL: unstamped pre-OTP PHI was not given a lifetime clock"
)

# update_chat_history must start the visitor-PHI clock.
upd = views[views.find("def update_chat_history") : views.find("def update_chat_history") + 2000]
assert "touch_visitor_phi_lifetime" in upd, "FAIL: update_chat_history never touches PHI lifetime"

print("OK: visitor PHI is tied to OTP identity lifetime and pre-OTP max age")

