"""Assert OTP→patient binding helpers reject cross-patient access."""
import sys
from types import ModuleType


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
    data = {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "phone_number": "+1 555-123-4567",
        "email_id": "ada@example.com",
        "dob": "01/01/1990",
    }
    vp.store_otp_verified_identity(sid, practice, data)
    assert vp.identity_matches_request(sid, practice, data)
    assert not vp.session_owns_patient(sid, practice, "999")

    vp.bind_verified_patient(sid, "42", customer_id="c1")
    assert vp.session_owns_patient(sid, practice, "42")
    assert vp.session_owns_patient(sid, practice, 42)
    assert not vp.session_owns_patient(sid, practice, "43")
    assert not vp.session_owns_patient(sid, "other_practice", "42")
    assert vp.otp_response_is_success(vp.OTP_SUCCESS)
    assert not vp.otp_response_is_success("Invalid OTP")
    print("OK: verified patient binding checks passed")


if __name__ == "__main__":
    main()
