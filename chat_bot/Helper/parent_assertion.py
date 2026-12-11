"""Verify parent-app signed identity assertions for EVAA user binding."""
from __future__ import annotations

import os
from typing import Any, Optional

from chat_bot.redis_session import redis_get, redis_set

VERIFIED_FLAG_KEY = "BotUserGuid_verified_{session_id}"
GUID_KEY = "BotUserGuid_{session_id}"


def _secret() -> str:
    # Dedicated secret only — never fall back to JWT_SECRET_KEY (guest tokens).
    return os.getenv("EVAA_PARENT_ASSERTION_SECRET", "").strip()


def verify_parent_assertion(assertion: str) -> Optional[dict[str, Any]]:
    """
    Decode a parent-issued HS256 JWT.
    Expected claims: userGuid (or user_guid / sub), optional email/exp.
    """
    if not assertion or not isinstance(assertion, str):
        return None
    secret = _secret()
    if not secret:
        return None
    try:
        import jwt

        return jwt.decode(
            assertion.strip(),
            secret,
            algorithms=["HS256"],
            options={"require": ["exp"]},
        )
    except Exception:
        return None


def user_guid_from_claims(claims: dict[str, Any]) -> Optional[str]:
    for key in ("userGuid", "user_guid", "BotUserGuid", "sub"):
        value = claims.get(key)
        if value:
            return str(value)
    return None


def bind_verified_bot_user(session_id: str, user_guid: str) -> None:
    redis_set(session_id, GUID_KEY.format(session_id=session_id), user_guid)
    redis_set(session_id, VERIFIED_FLAG_KEY.format(session_id=session_id), True)


def session_has_verified_bot_user(session_id: str) -> bool:
    return bool(redis_get(session_id, VERIFIED_FLAG_KEY.format(session_id=session_id)))


def get_bound_bot_user_guid(session_id: str) -> Optional[str]:
    if not session_has_verified_bot_user(session_id):
        return None
    guid = redis_get(session_id, GUID_KEY.format(session_id=session_id))
    return str(guid) if guid else None
