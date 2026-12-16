"""OTP-verified identity must expire absolutely and clear on end/reset."""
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


def _store(sid: str) -> dict:
    vp.remember_otp_challenge(
        sid,
        phone="+15551234567",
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
            "first_name": "Ada",
            "last_name": "Lovelace",
            "phone_number": "+15551234567",
            "email_id": "",
            "dob": "01/01/1990",
        },
        bot_id="bot-1",
        account_id="acct-1",
    )
    identity = vp.get_verified_identity(sid)
    assert identity is not None
    assert isinstance(identity.get("verified_at"), (int, float))
    assert identity["verified_at"] > 0
    return identity


def main() -> None:
    sid = "visitor-kiosk"
    identity = _store(sid)

    # Later Redis writes (bind) must not refresh absolute OTP age.
    assert vp.bind_verified_patient(
        sid,
        "42",
        customer_id="c1",
        bot_id="bot-1",
        identity_id=identity["identity_id"],
    )
    after_bind = vp.get_verified_identity(sid)
    assert after_bind is not None
    assert after_bind["verified_at"] == identity["verified_at"]

    # Simulate wall-clock expiry past max age — even if Redis hash still present.
    stale = dict(after_bind)
    stale["verified_at"] = time.time() - (vp.VERIFIED_IDENTITY_MAX_AGE_SECONDS + 5)
    fake.set(sid, vp.VERIFIED_IDENTITY_KEY, stale)
    assert vp.get_verified_identity(sid) is None, "FAIL: expired identity still accepted"
    assert fake.get(sid, vp.VERIFIED_IDENTITY_KEY) is None, "FAIL: expired identity not cleared"

    # Legacy identity without verified_at must not grant access.
    fake.set(
        sid,
        vp.VERIFIED_IDENTITY_KEY,
        {
            "practice": "demo",
            "bot_id": "bot-1",
            "account_id": "acct-1",
            "identity_id": "legacy",
            "patient_id": "99",
        },
    )
    assert vp.get_verified_identity(sid) is None, "FAIL: legacy identity without verified_at"

    # clear_verified_identity ends ownership (reset / end_chat).
    _store(sid)
    vp.remember_otp_challenge(
        sid,
        phone="+15559876543",
        email="",
        is_sms=True,
        is_email=False,
        bot_id="bot-1",
        account_id="acct-1",
    )
    vp.clear_verified_identity(sid)
    assert vp.get_verified_identity(sid) is None
    assert vp.get_otp_challenge(sid) is None

    views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
    end_idx = views.find("\ndef end_chat")
    assert end_idx >= 0
    end_fn = views[end_idx : end_idx + 400]
    assert "clear_verified_identity" in end_fn, "FAIL: end_chat must clear OTP identity"
    # Ignore commented-out earlier reset_chat_session; require clear on a live def.
    live_reset = [
        block
        for block in views.split("def reset_chat_session")
        if "clear_verified_identity(visitor_id)" in block
        and not block.lstrip().startswith("#")
        and "request.session.flush()" in block
    ]
    assert live_reset, (
        "FAIL: reset_chat_session must clear OTP identity for guest JWT visitor"
    )
    msc = views[
        views.find("def mark_session_complete") : views.find("def mark_session_complete")
        + 1200
    ]
    assert "clear_verified_identity(session_id)" in msc, (
        "FAIL: mark_session_complete must clear OTP identity on end-of-chat"
    )
    assert "VERIFIED_IDENTITY_MAX_AGE_SECONDS" in (
        ROOT / "Helper" / "verified_patient.py"
    ).read_text(encoding="utf-8", errors="replace")

    print("OK: verified identity session end / max-age checks passed")


if __name__ == "__main__":
    main()
