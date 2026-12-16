"""Server-side practice feature gates (must not rely on LLM prompts alone)."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from chat_bot.redis_session import redis_get, redis_set

# Keys from CB_GetApperance.supportedFeatures — keep in sync with get_information maps.
CB_ALLOW_APPOINTMENT_BOOKING = "CB_ALLOW_APPOINTMENT_BOOKING"
CB_ALLOW_APPOINTMENT_CANCELING = "CB_ALLOW_APPOINTMENT_CANCELING"
CB_ALLOW_APPOINTMENT_RESCHEDULING = "CB_ALLOW_APPOINTMENT_RESCHEDULING"
CB_ALLOW_APPOINTMENT_STATUS_CHECKING = "CB_ALLOW_APPOINTMENT_STATUS_CHECKING"
CB_ALLOW_APPOINTMENT_CONFIRMATIONS = "CB_ALLOW_APPOINTMENT_CONFIRMATIONS"
CB_ALLOW_OPTICAL_ORDER_CHECKS = "CB_ALLOW_OPTICAL_ORDER_CHECKS"
CB_ACCEPT_INSURANCE_DETAILS = "CB_ACCEPT_INSURANCE_DETAILS"

_DISABLED_MSG = "This action is not enabled for this practice."


def _features_redis_key(session_id: str) -> str:
    return f"supportedFeatures_{session_id}"


def _bot_redis_key(session_id: str) -> str:
    return f"supportedFeatures_bot_{session_id}"


def store_supported_features(
    session_id: str, features: Any, bot_id: Optional[str] = None
) -> None:
    """Persist appearance flags for later endpoint enforcement (not for page source)."""
    if not session_id:
        return
    payload = features if isinstance(features, dict) else {}
    redis_set(session_id, _features_redis_key(session_id), payload)
    if bot_id not in (None, ""):
        redis_set(session_id, _bot_redis_key(session_id), str(bot_id))


def get_supported_features(session_id: str) -> Dict[str, Any]:
    raw = redis_get(session_id, _features_redis_key(session_id))
    return raw if isinstance(raw, dict) else {}


def practice_feature_enabled(
    session_id: str,
    feature_key: str,
    bot_id: Optional[str] = None,
) -> bool:
    """
    True only when the practice explicitly enabled `feature_key`.

    Fail closed: missing cache, bot mismatch, or falsy flag → disabled.
    Bind on bot id (path last segment), matching homeSessionApi / bot_id_from_path.
    """
    if not session_id or not feature_key:
        return False
    if bot_id not in (None, ""):
        bound = redis_get(session_id, _bot_redis_key(session_id))
        if bound in (None, ""):
            return False
        if str(bound).strip().lower() != str(bot_id).strip().lower():
            return False
    features = get_supported_features(session_id)
    if not features:
        return False
    return bool(features.get(feature_key))


def any_practice_feature_enabled(
    session_id: str,
    feature_keys: Iterable[str],
    bot_id: Optional[str] = None,
) -> bool:
    return any(
        practice_feature_enabled(session_id, key, bot_id=bot_id)
        for key in feature_keys
    )


def deny_unless_feature(
    session_id: str,
    feature_key: str,
    bot_id: Optional[str] = None,
):
    """Return a 403 JsonResponse when the feature is off; else None."""
    from django.http import JsonResponse

    if practice_feature_enabled(session_id, feature_key, bot_id=bot_id):
        return None
    return JsonResponse({"error": _DISABLED_MSG}, status=403)


def deny_unless_any_feature(
    session_id: str,
    feature_keys: Iterable[str],
    bot_id: Optional[str] = None,
):
    from django.http import JsonResponse

    if any_practice_feature_enabled(session_id, feature_keys, bot_id=bot_id):
        return None
    return JsonResponse({"error": _DISABLED_MSG}, status=403)


def feature_forbidden_dict(
    session_id: str,
    feature_key: str,
    bot_id: Optional[str] = None,
    *,
    customer_id: Any = "0",
) -> Optional[Dict[str, Any]]:
    """Dict-shaped denial for DA helpers that do not return JsonResponse."""
    if practice_feature_enabled(session_id, feature_key, bot_id=bot_id):
        return None
    return {
        "response": _DISABLED_MSG,
        "error": _DISABLED_MSG,
        "customer_id": customer_id,
        "feedback_initiated": 0,
        "usermessage": _DISABLED_MSG,
        "forbidden": True,
    }
