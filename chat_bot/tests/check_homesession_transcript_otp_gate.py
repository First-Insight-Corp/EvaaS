"""Fails if homeSessionApi restores sessionMessagesList for the wrong OTP identity."""
from pathlib import Path
import re
import sys
import time
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

m = re.search(
    r"^def homeSessionApi\(.*?\n(?=^def |\Z)",
    views,
    re.M | re.S,
)
assert m, "missing homeSessionApi"
body = "\n".join(
    ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
)

fail = False
for needle in (
    "get_verified_identity",
    "ensure_visitor_phi_scope",
    "sessionMessagesList",
    "identity_owns_backend_transcript",
):
    if needle not in body:
        print(f"FAIL: homeSessionApi missing {needle}")
        fail = True
    else:
        print(f"OK: uses {needle}")

# Must not dump transcript solely because issessionMessagesPresent is true.
if re.search(
    r"if\s+issessionMessagesPresent\s*:\s*\n\s*json_str\s*=\s*json\.dumps\(sessionMessagesList\)",
    body,
):
    print("FAIL: still returns sessionMessagesList whenever backend flag is set")
    fail = True
else:
    print("OK: transcript restore is not flag-only")

# Must not treat "any OTP for this bot" as ownership of the backend transcript.
if re.search(
    r"otp_owns_transcript\s*=\s*bool\(\s*\n?\s*identity\s*\n?\s*and\s+str\(identity\.get\([\"']bot_id",
    body,
):
    print("FAIL: still gates restore on bot-scoped OTP presence alone")
    fail = True
else:
    print("OK: restore not gated on bot-scoped OTP alone")

if "otp_owns_transcript" not in body and "identity_owns_backend_transcript" not in body:
    print("FAIL: no OTP authorship check before returning transcript")
    fail = True

# Structural: null out transcript when OTP missing / wrong author.
if "json_str = None" not in body:
    print("FAIL: never clears sessionMessagesList when OTP absent")
    fail = True
else:
    print("OK: can return null transcript")

# CB_SaveChat must stamp authorship after a successful save.
chat_hist = re.search(
    r"^def chat_history_api\(.*?\n(?=^def |\Z)",
    views,
    re.M | re.S,
)
assert chat_hist, "missing chat_history_api"
hist_body = "\n".join(
    ln for ln in chat_hist.group(0).splitlines() if not ln.lstrip().startswith("#")
)
if "mark_backend_transcript_owner" not in hist_body:
    print("FAIL: chat_history_api never stamps backend transcript owner")
    fail = True
else:
    print("OK: CB_SaveChat stamps transcript owner")

# Behavioral: new OTP on same JWT must not own prior backend transcript.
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

sid = "visitor-shared-browser-transcript"
bot = "bot-1"


def _otp(phone: str) -> dict:
    vp.remember_otp_challenge(
        sid,
        phone=phone,
        email="",
        is_sms=True,
        is_email=False,
        bot_id=bot,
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
        bot_id=bot,
        account_id="acct-1",
    )
    identity = vp.get_verified_identity(sid)
    assert identity is not None
    return identity


patient_a = _otp("+15551112222")
vp.mark_backend_transcript_owner(sid, bot_id=bot)
assert vp.identity_owns_backend_transcript(sid, patient_a, bot), (
    "FAIL: author should own their stamped transcript"
)

# New OTP cycle (patient B) clears local PHI + owner stamp and contaminates restore.
patient_b = _otp("+15553334444")
assert patient_a["identity_id"] != patient_b["identity_id"]
assert fake.get(sid, vp.BACKEND_TRANSCRIPT_OWNER_KEY) is None, (
    "FAIL: new OTP left backend transcript owner stamp"
)
assert fake.get(sid, vp.BACKEND_TRANSCRIPT_CONTAMINATED_KEY) not in (None, "", 0, "0"), (
    "FAIL: new OTP did not mark visitor transcript contaminated"
)
assert not vp.identity_owns_backend_transcript(sid, patient_b, bot), (
    "FAIL: later OTP identity can restore prior patient's backend transcript"
)

# Patient B saving must NOT re-stamp ownership — MaximEyes still holds patient A's
# messages under the same visitor_id.
vp.mark_backend_transcript_owner(sid, bot_id=bot)
assert fake.get(sid, vp.BACKEND_TRANSCRIPT_OWNER_KEY) is None, (
    "FAIL: later saver overwrote ownership stamp on contaminated visitor"
)
assert not vp.identity_owns_backend_transcript(sid, patient_b, bot), (
    "FAIL: last saver unlocked prior patient's visitor-keyed transcript"
)
assert not vp.identity_owns_backend_transcript(sid, patient_a, bot)

# Fresh visitor: first OTP may still stamp and restore.
sid2 = "visitor-fresh-transcript"


def _otp_on(session: str, phone: str) -> dict:
    vp.remember_otp_challenge(
        session,
        phone=phone,
        email="",
        is_sms=True,
        is_email=False,
        bot_id=bot,
        account_id="acct-1",
    )
    vp.store_otp_verified_identity(
        session,
        "demo",
        {
            "first_name": "Pat",
            "last_name": "ient",
            "phone_number": phone,
            "email_id": "",
            "dob": "01/01/1990",
        },
        bot_id=bot,
        account_id="acct-1",
    )
    identity = vp.get_verified_identity(session)
    assert identity is not None
    return identity


patient_c = _otp_on(sid2, "+15554445555")
assert fake.get(sid2, vp.BACKEND_TRANSCRIPT_CONTAMINATED_KEY) in (None, "", 0, "0")
vp.mark_backend_transcript_owner(sid2, bot_id=bot)
assert vp.identity_owns_backend_transcript(sid2, patient_c, bot), (
    "FAIL: first OTP on a fresh visitor cannot restore its own transcript"
)

# Pre-OTP CB_SaveChat must be recorded — otherwise the first OTP on this guest
# JWT becomes owner of another visitor's unowned transcript (shared browser).
sid_pre = "visitor-pre-otp-unowned-save"
vp.mark_backend_transcript_owner(sid_pre, bot_id=bot)
assert fake.get(sid_pre, vp.BACKEND_TRANSCRIPT_CONTAMINATED_KEY) not in (
    None,
    "",
    0,
    "0",
), "FAIL: anonymous CB_SaveChat left no transcript authorship record"
assert fake.get(sid_pre, vp.BACKEND_TRANSCRIPT_OWNER_KEY) is None, (
    "FAIL: anonymous save stamped an OTP owner"
)
patient_d = _otp_on(sid_pre, "+15556667777")
vp.mark_backend_transcript_owner(sid_pre, bot_id=bot)
assert not vp.identity_owns_backend_transcript(sid_pre, patient_d, bot), (
    "FAIL: first OTP after anonymous save claimed unowned transcript"
)
assert fake.get(sid_pre, vp.BACKEND_TRANSCRIPT_OWNER_KEY) is None, (
    "FAIL: post-OTP save stamped ownership over pre-OTP messages"
)

# Expiry must contaminate so the next OTP on the same JWT cannot re-stamp.
stale = dict(patient_c)
stale["verified_at"] = time.time() - (vp.VERIFIED_IDENTITY_MAX_AGE_SECONDS + 10)
fake.set(sid2, vp.VERIFIED_IDENTITY_KEY, stale)
assert vp.get_verified_identity(sid2) is None
assert fake.get(sid2, vp.BACKEND_TRANSCRIPT_CONTAMINATED_KEY) not in (None, "", 0, "0"), (
    "FAIL: OTP expiry did not block later restore on same visitor"
)
assert fake.get(sid2, vp.BACKEND_TRANSCRIPT_OWNER_KEY) is None, (
    "FAIL: transcript owner stamp survived OTP expiry"
)

vp_src = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "BACKEND_TRANSCRIPT_OWNER_KEY" in vp_src
assert "BACKEND_TRANSCRIPT_CONTAMINATED_KEY" in vp_src
assert "invalidate_backend_transcript_restore" in vp_src
clear_fn = vp_src[
    vp_src.find("def clear_visitor_phi_state") : vp_src.find(
        "def clear_verified_identity"
    )
]
assert "BACKEND_TRANSCRIPT_OWNER_KEY" in clear_fn, (
    "FAIL: clear_visitor_phi_state does not scrub transcript owner"
)
# Contamination flag must survive clear_visitor_phi_state's redis_delete loop.
keys_loop = clear_fn[clear_fn.find("for key in") : clear_fn.find("):", clear_fn.find("for key in")) + 2]
assert "BACKEND_TRANSCRIPT_CONTAMINATED_KEY" not in keys_loop, (
    "FAIL: clear_visitor_phi_state must not wipe the contamination flag"
)

if fail:
    raise SystemExit(1)
print(
    "OK: homeSessionApi ties sessionMessagesList to continuous transcript author; "
    "last-saver cannot unlock prior patients"
)
