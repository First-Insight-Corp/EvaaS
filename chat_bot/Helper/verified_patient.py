"""Server-side binding of OTP-verified visitor → practice/contact/patient."""
from __future__ import annotations

from typing import Any, Optional

from chat_bot.redis_session import redis_get, redis_set

VERIFIED_IDENTITY_KEY = "verified_identity"
OTP_SUCCESS = "One-Time Password (OTP) validated successfully."


def _norm_phone(phone: Optional[str]) -> str:
    if not phone or str(phone).strip().lower() in ("", "na"):
        return ""
    digits = "".join(c for c in str(phone) if c.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def _norm_email(email: Optional[str]) -> str:
    if not email or str(email).strip().lower() in ("", "na"):
        return ""
    return str(email).strip().lower()


def _norm_name(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def store_otp_verified_identity(session_id: str, practice: str, data: dict[str, Any]) -> None:
    """Call only after OTP validation succeeds. Does not yet bind patient_id."""
    redis_set(
        session_id,
        VERIFIED_IDENTITY_KEY,
        {
            "practice": practice,
            "phone": _norm_phone(data.get("phone_number")),
            "email": _norm_email(data.get("email_id") or data.get("email")),
            "first_name": _norm_name(data.get("first_name")),
            "last_name": _norm_name(data.get("last_name")),
            "dob": str(data.get("dob") or "").strip(),
            "patient_id": None,
            "customer_id": None,
        },
    )


def _request_email(data: dict[str, Any]) -> str:
    # OTP and UI send email_id; some callers send email — accept both for comparison only.
    return _norm_email(data.get("email_id") or data.get("email"))


def identity_matches_request(session_id: str, practice: str, data: dict[str, Any]) -> bool:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    if not identity or identity.get("practice") != practice:
        return False
    req_phone = _norm_phone(data.get("phone_number"))
    req_email = _request_email(data)
    # Every channel proved at OTP must still match — not either/or.
    if not identity.get("phone") and not identity.get("email"):
        return False
    if identity.get("phone") and identity["phone"] != req_phone:
        return False
    if identity.get("email") and identity["email"] != req_email:
        return False
    if identity.get("first_name") != _norm_name(data.get("first_name")):
        return False
    if identity.get("last_name") != _norm_name(data.get("last_name")):
        return False
    if str(identity.get("dob") or "").strip() != str(data.get("dob") or "").strip():
        return False
    return True


def get_otp_bound_lookup_fields(
    session_id: str, practice: str
) -> Optional[dict[str, str]]:
    """
    Demographics/contacts for patient lookup — only what OTP stored.
    Never trust request-supplied fields for binding lookups.
    """
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    if not identity or identity.get("practice") != practice:
        return None
    if not identity.get("phone") and not identity.get("email"):
        return None
    return {
        "first_name": identity.get("first_name") or "",
        "last_name": identity.get("last_name") or "",
        "dob": str(identity.get("dob") or "").strip(),
        "phone_number": identity.get("phone") or "",
        "email": identity.get("email") or "",
    }


def bind_verified_patient(
    session_id: str, patient_id: Any, customer_id: Any = None
) -> None:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY) or {}
    if not identity:
        return
    identity["patient_id"] = str(patient_id) if patient_id not in (None, "") else None
    if customer_id not in (None, ""):
        identity["customer_id"] = str(customer_id)
    redis_set(session_id, VERIFIED_IDENTITY_KEY, identity)


def session_owns_patient(session_id: str, practice: str, patient_id: Any) -> bool:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    if not identity or identity.get("practice") != practice:
        return False
    verified = identity.get("patient_id")
    if verified in (None, ""):
        return False
    return str(verified) == str(patient_id)


def deny_unbound_patient(session_id: str, practice: str, patient_id: Any):
    if session_owns_patient(session_id, practice, patient_id):
        return None
    from django.http import JsonResponse

    return JsonResponse({"error": "Not authorized for this patient."}, status=403)


def session_owns_customer(session_id: str, practice: str, customer_id: Any) -> bool:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    if not identity or identity.get("practice") != practice:
        return False
    verified = identity.get("customer_id")
    if verified in (None, ""):
        return False
    return str(verified) == str(customer_id)


def deny_unbound_customer(session_id: str, practice: str, customer_id: Any):
    if session_owns_customer(session_id, practice, customer_id):
        return None
    from django.http import JsonResponse

    return JsonResponse({"error": "Not authorized for this patient."}, status=403)


def otp_response_is_success(response_text: str) -> bool:
    text = (response_text or "").strip().strip('"')
    return text == OTP_SUCCESS or OTP_SUCCESS in text


# Server-side OTP brute-force limits (do not rely on client JS).
MAX_OTP_ATTEMPTS = 5
OTP_ATTEMPT_WINDOW_SECONDS = 15 * 60


def _otp_attempt_keys(session_id: str, practice: str, data: dict[str, Any]) -> tuple[str, str]:
    # practice is ignored: path labels are attacker-controlled and do not change
    # which OTP the backend validates — keying on them resets the guess budget.
    del practice
    recipient = _norm_phone(data.get("phone_number")) or _norm_email(
        data.get("email_id") or data.get("email")
    ) or "unknown"
    return (
        f"otp_fail_session:{session_id}",
        f"otp_fail_recipient:{recipient}",
    )


def _bump_otp_failure(key: str) -> int:
    """Atomically increment a failure counter (add+incr; avoids get/set races)."""
    from django.core.cache import cache

    if cache.add(key, 1, timeout=OTP_ATTEMPT_WINDOW_SECONDS):
        return 1
    try:
        return int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, timeout=OTP_ATTEMPT_WINDOW_SECONDS)
        return 1


def otp_attempts_blocked(session_id: str, practice: str, data: dict[str, Any]) -> bool:
    from django.core.cache import cache

    for key in _otp_attempt_keys(session_id, practice, data):
        if int(cache.get(key) or 0) >= MAX_OTP_ATTEMPTS:
            return True
    return False


def record_otp_failure(session_id: str, practice: str, data: dict[str, Any]) -> None:
    for key in _otp_attempt_keys(session_id, practice, data):
        _bump_otp_failure(key)


def clear_otp_failures(session_id: str, practice: str, data: dict[str, Any]) -> None:
    from django.core.cache import cache

    for key in _otp_attempt_keys(session_id, practice, data):
        cache.delete(key)
