"""Fails if OTP identity claims a mailbox different from the address submitted."""
import sys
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

# Proved contact must not strip plus-tags / Gmail dots.
assert vp._norm_email("Patient+otp@Clinic.com") == "patient+otp@clinic.com"
assert vp._norm_email("j.o.hn@gmail.com") == "j.o.hn@gmail.com"
# Rate-limit key still collapses aliases of one deliverable mailbox.
assert vp._email_mailbox_key("Patient+otp@Clinic.com") == "patient@clinic.com"
assert vp._email_mailbox_key("j.o.hn+x@gmail.com") == "john@gmail.com"

# send path must refuse plus-aliases (attacker mailbox vs patient base address).
try:
    vp.require_single_mailbox_email("patient+attacker@clinic.com")
    raise SystemExit("FAIL: plus-alias accepted as OTP recipient")
except ValueError:
    pass

# Lists / display-name forms must not reach CB_SendOTP as one "verified" mailbox.
for bad in (
    "victim@clinic.com,attacker@evil.test",
    "victim@clinic.com;attacker@evil.test",
    "Name <victim@clinic.com>",
    "a@b@clinic.com",
):
    assert vp._norm_email(bad) == "", bad
    try:
        vp.require_single_mailbox_email(bad)
        raise SystemExit(f"FAIL: list/display email accepted: {bad!r}")
    except ValueError:
        pass
    try:
        vp.select_single_otp_channel("", bad)
        raise SystemExit(f"FAIL: select_single accepted list/display: {bad!r}")
    except ValueError:
        pass

try:
    vp.select_single_otp_channel("", "patient+tag@example.com")
    raise SystemExit("FAIL: select_single accepted plus-alias")
except ValueError:
    pass

try:
    vp.remember_otp_challenge(
        "visitor-plus",
        phone="",
        email="patient+x@example.com",
        is_sms=False,
        is_email=True,
        bot_id="bot-1",
        account_id="acct-1",
    )
    raise SystemExit("FAIL: remember_otp_challenge accepted plus-alias")
except ValueError:
    pass

# Successful email OTP stores the submitted mailbox, not the collapsed key.
sid = "visitor-email-id"
vp.remember_otp_challenge(
    sid,
    phone="",
    email="Ada.Lovelace@Example.com",
    is_sms=False,
    is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch = vp.get_otp_challenge(sid)
assert ch is not None
assert ch["email"] == "ada.lovelace@example.com"
assert ch["recipient_email"] == "ada.lovelace@example.com"
vp.store_otp_verified_identity(
    sid,
    "demo",
    {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "phone_number": "",
        "email_id": "Ada.Lovelace@Example.com",
        "dob": "01/01/1990",
    },
    bot_id="bot-1",
    account_id="acct-1",
)
identity = vp.get_verified_identity(sid)
assert identity is not None
assert identity["email"] == "ada.lovelace@example.com", identity["email"]
assert identity["email"] != vp._email_mailbox_key("ada+tag@example.com")

# AppointmentDA send_otp must go through select_single (which rejects +).
da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
send = da[da.find("def send_otp_api") : da.find("def validate_otp_api")]
assert "select_single_otp_channel" in send

vp_src = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
norm = vp_src[vp_src.find("def _norm_email") : vp_src.find("def _email_mailbox_key")]
assert "split(\"+\"" not in norm.replace(" ", "") and "split('+'" not in norm.replace(
    " ", ""
), "FAIL: _norm_email still strips plus-tags for identity"

print("OK: OTP proved email is the submitted single mailbox, not the rate-limit key")
