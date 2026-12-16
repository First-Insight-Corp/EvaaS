"""Verify parent-app signed identity assertions for EVAA user binding."""
from __future__ import annotations

import os
import time
from typing import Any, Optional

from chat_bot.redis_session import redis_delete, redis_get, redis_set

VERIFIED_FLAG_KEY = "BotUserGuid_verified_{session_id}"
GUID_KEY = "BotUserGuid_{session_id}"
# Single record with absolute age — Redis hash TTL alone is refreshed by any write.
BINDING_KEY = "BotUserGuid_binding_{session_id}"
# Shared kiosk / family PC: chat-history access must not outlive the visit.
BOT_USER_BINDING_MAX_AGE_SECONDS = 30 * 60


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


def clear_verified_bot_user(session_id: Optional[str]) -> None:
    """End parent-assertion BotUserGuid ownership (reset / end-chat / expiry)."""
    if not session_id:
        return
    sid = str(session_id)
    redis_delete(sid, BINDING_KEY.format(session_id=sid))
    # Drop legacy flag/guid keys from older bindings.
    redis_delete(sid, VERIFIED_FLAG_KEY.format(session_id=sid))
    redis_delete(sid, GUID_KEY.format(session_id=sid))


def bind_verified_bot_user(session_id: str, user_guid: str) -> None:
    """Bind BotUserGuid with an absolute verified_at (not Redis TTL alone)."""
    if not session_id or not user_guid:
        return
    sid = str(session_id)
    redis_set(
        sid,
        BINDING_KEY.format(session_id=sid),
        {
            "user_guid": str(user_guid),
            "verified_at": time.time(),
        },
    )
    # Remove legacy keys so stale True flags cannot outlive the new binding.
    redis_delete(sid, VERIFIED_FLAG_KEY.format(session_id=sid))
    redis_delete(sid, GUID_KEY.format(session_id=sid))


def session_has_verified_bot_user(session_id: str) -> bool:
    return get_bound_bot_user_guid(session_id) is not None


def get_bound_bot_user_guid(session_id: str) -> Optional[str]:
    """
    Return the parent-verified BotUserGuid only while within absolute max age.

    Legacy bindings without verified_at (or plain True flags) are cleared and
    denied — Redis session TTL must not keep PHI chat history open for the next
    person on the same browser.
    """
    if not session_id:
        return None
    sid = str(session_id)
    binding = redis_get(sid, BINDING_KEY.format(session_id=sid))
    if isinstance(binding, dict):
        try:
            verified_at = float(binding.get("verified_at") or 0)
        except (TypeError, ValueError):
            verified_at = 0.0
        guid = binding.get("user_guid") or binding.get("BotUserGuid")
        if (
            verified_at > 0
            and guid
            and (time.time() - verified_at) <= BOT_USER_BINDING_MAX_AGE_SECONDS
        ):
            return str(guid)
        clear_verified_bot_user(sid)
        return None

    # Legacy two-key binding had no absolute lifetime — do not trust it.
    if redis_get(sid, VERIFIED_FLAG_KEY.format(session_id=sid)) or redis_get(
        sid, GUID_KEY.format(session_id=sid)
    ):
        clear_verified_bot_user(sid)
    return None
