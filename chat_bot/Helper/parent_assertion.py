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

# Parent assertions are short-lived, one-time, and bound to this service + tenant.
PARENT_ASSERTION_AUDIENCE = "evaas"
PARENT_ASSERTION_MAX_AGE_SECONDS = 10 * 60
PARENT_ASSERTION_JTI_PREFIX = "evaa_parent_jti:"
PARENT_ASSERTION_JTI_TTL_SECONDS = PARENT_ASSERTION_MAX_AGE_SECONDS + 60


def _secret() -> str:
    # Dedicated secret only — never fall back to JWT_SECRET_KEY (guest tokens).
    return os.getenv("EVAA_PARENT_ASSERTION_SECRET", "").strip()


def practice_from_claims(claims: dict[str, Any]) -> str:
    for key in ("practice", "practiceName", "practice_name", "practiceId"):
        value = claims.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def bot_id_from_claims(claims: dict[str, Any]) -> str:
    for key in ("bot_id", "botId", "botShortGuid", "bot_short_guid"):
        value = claims.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _jti_cache_key(jti: str) -> str:
    return f"{PARENT_ASSERTION_JTI_PREFIX}{jti}"


def _assertion_jti_seen(jti: str) -> bool:
    """True if this jti was already consumed (replay)."""
    from django.core.cache import cache

    return bool(cache.get(_jti_cache_key(jti)))


def _assertion_jti_consume(jti: str) -> bool:
    """
    Mark jti as used. Returns False if it was already present (replay).
    Uses add() so concurrent verifies cannot both succeed.
    """
    from django.core.cache import cache

    return bool(
        cache.add(
            _jti_cache_key(jti),
            1,
            timeout=PARENT_ASSERTION_JTI_TTL_SECONDS,
        )
    )


def verify_parent_assertion(
    assertion: str,
    *,
    practice: str = "",
    bot_id: str = "",
    audience: str = PARENT_ASSERTION_AUDIENCE,
) -> Optional[dict[str, Any]]:
    """
    Decode a parent-issued HS256 JWT bound to this service and tenant.

    Required claims: exp, iat, aud, jti, practice (or practiceName), bot_id
    (or botId / botShortGuid), plus a user guid claim.

    Rejects tokens that are too old from iat, replayed jti values, wrong
    audience, or practice/bot that do not match the request path.
    """
    if not assertion or not isinstance(assertion, str):
        return None
    secret = _secret()
    if not secret:
        return None
    practice = (practice or "").strip()
    bot_id = (bot_id or "").strip()
    if not practice or not bot_id:
        # Callers must name the tenant they intend to act on.
        return None
    try:
        import jwt

        claims = jwt.decode(
            assertion.strip(),
            secret,
            algorithms=["HS256"],
            audience=audience,
            options={
                "require": ["exp", "iat", "aud"],
                "verify_aud": True,
            },
        )
    except Exception:
        return None
    if not isinstance(claims, dict):
        return None

    try:
        iat = int(claims.get("iat") or 0)
    except (TypeError, ValueError):
        return None
    now = time.time()
    if iat <= 0 or (now - iat) > PARENT_ASSERTION_MAX_AGE_SECONDS:
        return None
    # Reject absurdly long-lived tokens even if still before exp.
    try:
        exp = int(claims.get("exp") or 0)
    except (TypeError, ValueError):
        return None
    if exp <= 0 or (exp - iat) > PARENT_ASSERTION_MAX_AGE_SECONDS:
        return None

    claim_practice = practice_from_claims(claims)
    claim_bot = bot_id_from_claims(claims)
    if not claim_practice or not claim_bot:
        return None
    if claim_practice != practice or claim_bot != bot_id:
        return None

    if not user_guid_from_claims(claims):
        return None

    jti = claims.get("jti")
    if not jti or not isinstance(jti, str) or not jti.strip():
        return None
    if not _assertion_jti_consume(jti.strip()):
        return None

    return claims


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
