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


fake = _FakeRedis()
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = fake.set  # type: ignore[attr-defined]
stub.redis_get = fake.get  # type: ignore[attr-defined]
stub.redis_delete = lambda *a, **k: None  # type: ignore[attr-defined]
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
    vp.store_otp_verified_identity(
        sid, practice, data, bot_id=bot_a, account_id="acct-a"
    )
    assert vp.identity_matches_request(sid, practice, data, bot_id=bot_a)
    assert not vp.identity_matches_request(sid, practice, data, bot_id=bot_b)
    assert vp.identity_matches_request(
        sid, practice, {**data, "email": "ada@example.com", "email_id": ""}, bot_id=bot_a
    )
    assert not vp.identity_matches_request(
        sid, practice, {**data, "email_id": "victim@example.com"}, bot_id=bot_a
    )
    assert not vp.identity_matches_request(
        sid,
        practice,
        {**data, "first_name": "Victim", "last_name": "Patient", "dob": "02/02/1980"},
        bot_id=bot_a,
    )

    bound = vp.get_otp_bound_lookup_fields(sid, practice, bot_id=bot_a)
    assert bound is not None
    assert bound["email"] == "ada@example.com"
    assert vp.get_otp_bound_lookup_fields(sid, practice, bot_id=bot_b) is None

    vp.bind_verified_patient(sid, "42", customer_id="c1")
    assert vp.session_owns_patient(sid, practice, "42", bot_id=bot_a)
    assert not vp.session_owns_patient(sid, practice, "42", bot_id=bot_b)
    assert not vp.session_owns_patient(sid, "other_practice", "42", bot_id=bot_b)
    assert vp.credentials_match_verified_identity(sid, "acct-a")
    assert not vp.credentials_match_verified_identity(sid, "acct-b")

    da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
        encoding="utf-8", errors="replace"
    )
    otp_fn = da[da.find("def validate_otp_api") : da.find("def validate_otp_api") + 1800]
    assert "bot_id=bot_id" in otp_fn and "account_id=" in otp_fn

    views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
    auth = views[
        views.find("def get_auth_maximEyes_credentials") : views.find(
            "def get_auth_maximEyes_credentials"
        )
        + 1600
    ]
    assert "Credential re-point blocked" in auth or "re-point" in auth
    print("OK: verified patient binding checks passed")


if __name__ == "__main__":
    main()
