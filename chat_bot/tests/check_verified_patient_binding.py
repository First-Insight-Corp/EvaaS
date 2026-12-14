"""Assert OTP→patient binding helpers reject cross-patient / cross-practice access."""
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


fake = _FakeRedis()
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = fake.set  # type: ignore[attr-defined]
stub.redis_get = fake.get  # type: ignore[attr-defined]
stub.redis_delete = fake.delete  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper import verified_patient as vp  # noqa: E402


def main() -> None:
    sid = "visitor-1"
    practice = "demo_practice"
    bot_a = "bot-aaaa"
    bot_b = "bot-bbbb"
    data = {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "phone_number": "+1 555-123-4567",
        "email_id": "ada@example.com",
        "dob": "01/01/1990",
    }
    # SMS-only challenge: validating with an extra victim email must not prove email.
    vp.remember_otp_challenge(
        sid,
        phone=data["phone_number"],
        email=data["email_id"],
        is_sms=True,
        is_email=False,
    )
    stuffed = {**data, "email_id": "victim@example.com"}
    vp.store_otp_verified_identity(
        sid, practice, stuffed, bot_id=bot_a, account_id="acct-a"
    )
    identity = vp.get_verified_identity(sid)
    assert identity is not None
    assert identity["phone"] == "5551234567"
    assert identity["email"] == "", "unverified email must not be stored as proved"
    assert vp.get_otp_challenge(sid) is None

    # identity_matches: only proved phone is required; empty proved email is fine
    match_data = {
        **data,
        "email_id": "",  # no email on later request
    }
    assert vp.identity_matches_request(sid, practice, match_data, bot_id=bot_a)
    assert not vp.identity_matches_request(sid, practice, match_data, bot_id=bot_b)
    assert not vp.identity_matches_request(
        sid,
        practice,
        {**match_data, "first_name": "Victim", "last_name": "Patient", "dob": "02/02/1980"},
        bot_id=bot_a,
    )

    bound = vp.get_otp_bound_lookup_fields(sid, practice, bot_id=bot_a)
    assert bound is not None
    assert bound["phone_number"] == "5551234567"
    assert bound["email"] == ""
    assert vp.get_otp_bound_lookup_fields(sid, practice, bot_id=bot_b) is None

    # Email-only challenge cannot be satisfied by phone-only validate body.
    sid2 = "visitor-2"
    vp.remember_otp_challenge(
        sid2, phone="", email="ada@example.com", is_sms=False, is_email=True
    )
    try:
        vp.store_otp_verified_identity(
            sid2,
            practice,
            {"phone_number": "5559998888", "email_id": "other@example.com", "first_name": "a", "last_name": "b", "dob": ""},
            bot_id=bot_a,
            account_id="acct-a",
        )
        raise SystemExit("FAIL: mismatched email challenge should raise")
    except ValueError:
        pass

    vp.bind_verified_patient(sid, "42", customer_id="c1")
    assert vp.session_owns_patient(sid, practice, "42", bot_id=bot_a)
    assert not vp.session_owns_patient(sid, practice, "42", bot_id=bot_b)
    assert vp.credentials_match_verified_identity(sid, "acct-a")
    assert not vp.credentials_match_verified_identity(sid, "acct-b")

    # Dual-channel send must be rejected — one code cannot prove two recipients.
    try:
        vp.select_single_otp_channel("+15551234567", "ada@example.com")
        raise SystemExit("FAIL: dual-channel OTP selection should raise")
    except ValueError:
        pass
    try:
        vp.remember_otp_challenge(
            "visitor-3",
            phone="+15551234567",
            email="ada@example.com",
            is_sms=True,
            is_email=True,
        )
        raise SystemExit("FAIL: dual-channel challenge should raise")
    except ValueError:
        pass

    da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
        encoding="utf-8", errors="replace"
    )
    send_fn = da[da.find("def send_otp_api") : da.find("def validate_otp_api")]
    assert "select_single_otp_channel" in send_fn
    assert "remember_otp_challenge" in send_fn
    otp_fn = da[da.find("def validate_otp_api") : da.find("def validate_otp_api") + 2400]
    assert "get_otp_challenge" in otp_fn and "challenge=challenge" in otp_fn
    assert 'bool(challenge.get("is_sms"))' in otp_fn

    print("OK: verified patient binding checks passed")


if __name__ == "__main__":
    main()
