"""Server-side binding of OTP-verified visitor → practice/contact/patient."""
from __future__ import annotations

from typing import Any, Optional

from chat_bot.redis_session import redis_get, redis_set, redis_delete

VERIFIED_IDENTITY_KEY = "verified_identity"
OTP_CHALLENGE_KEY = "otp_challenge"
OTP_SUCCESS = "One-Time Password (OTP) validated successfully."
# Legacy shared id used by unauthenticated page loads — never mix with visitor OTP state.
SHARED_BOOTSTRAP_SESSION_ID = "66af8813-cd41-4235-b9be-5712f6f96d6f"
PAGE_BOOTSTRAP_PREFIX = "pagebootstrap:"


def page_bootstrap_session_id(bot_id: str) -> str:
    """Per-bot credential cache for landing pages — not a visitor session."""
    return f"{PAGE_BOOTSTRAP_PREFIX}{bot_id}"


def is_page_bootstrap_session(session_id: Optional[str]) -> bool:
    if not session_id:
        return True
    sid = str(session_id)
    return sid == SHARED_BOOTSTRAP_SESSION_ID or sid.startswith(PAGE_BOOTSTRAP_PREFIX)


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


def bot_id_from_path(path: str) -> str:
    parts = [p for p in (path or "").split("/") if p]
    return parts[-1] if parts else ""


def get_verified_identity(session_id: str) -> Optional[dict[str, Any]]:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    return identity if isinstance(identity, dict) else None


def remember_otp_challenge(
    session_id: str,
    *,
    phone: Optional[str],
    email: Optional[str],
    is_sms: bool,
    is_email: bool,
) -> None:
    """Record which recipient(s) the OTP was issued to (server-side only)."""
    if is_page_bootstrap_session(session_id):
        raise ValueError("Cannot issue OTP on a shared page session")
    phone_n = _norm_phone(phone) if is_sms else ""
    email_n = _norm_email(email) if is_email else ""
    if not phone_n and not email_n:
        raise ValueError("OTP challenge requires a phone or email recipient")
    redis_set(
        session_id,
        OTP_CHALLENGE_KEY,
        {
            "phone": phone_n,
            "email": email_n,
            "is_sms": bool(phone_n),
            "is_email": bool(email_n),
        },
    )


def get_otp_challenge(session_id: str) -> Optional[dict[str, Any]]:
    challenge = redis_get(session_id, OTP_CHALLENGE_KEY)
    return challenge if isinstance(challenge, dict) else None


def clear_otp_challenge(session_id: str) -> None:
    redis_delete(session_id, OTP_CHALLENGE_KEY)


def contacts_proved_by_otp(
    data: dict[str, Any], challenge: dict[str, Any]
) -> tuple[str, str]:
    """
    Return (phone, email) proved by this OTP only.

    A successful code check proves possession of the challenge recipient(s),
    not every contact field the client re-submits on validate.
    """
    req_phone = _norm_phone(data.get("phone_number"))
    req_email = _request_email(data)
    phone = ""
    email = ""
    if challenge.get("is_sms") and challenge.get("phone"):
        if req_phone == challenge["phone"]:
            phone = challenge["phone"]
        else:
            raise ValueError("OTP phone does not match the challenge recipient")
    if challenge.get("is_email") and challenge.get("email"):
        if req_email == challenge["email"]:
            email = challenge["email"]
        else:
            raise ValueError("OTP email does not match the challenge recipient")
    # Extra contacts on the validate body that were never challenged are ignored.
    if not phone and not email:
        raise ValueError("OTP did not prove any contact channel")
    return phone, email


def store_otp_verified_identity(
    session_id: str,
    practice: str,
    data: dict[str, Any],
    *,
    bot_id: str,
    account_id: str,
    challenge: Optional[dict[str, Any]] = None,
) -> None:
    """Call only after OTP validation succeeds. Does not yet bind patient_id.

    Scoped to bot_id/account_id used for OTP — not the client path label alone.
    Contact fields are limited to recipients recorded at send time.
    """
    if not bot_id or not account_id:
        raise ValueError("OTP identity requires bot_id and account_id")
    if is_page_bootstrap_session(session_id):
        raise ValueError("Cannot bind OTP identity on a shared page session")
    challenge = challenge if challenge is not None else get_otp_challenge(session_id)
    if not challenge:
        raise ValueError("No OTP challenge on record for this session")
    phone, email = contacts_proved_by_otp(data, challenge)
    redis_set(
        session_id,
        VERIFIED_IDENTITY_KEY,
        {
            "practice": practice,
            "bot_id": str(bot_id),
            "account_id": str(account_id),
            "phone": phone,
            "email": email,
            "first_name": _norm_name(data.get("first_name")),
            "last_name": _norm_name(data.get("last_name")),
            "dob": str(data.get("dob") or "").strip(),
            "patient_id": None,
            "customer_id": None,
        },
    )
    clear_otp_challenge(session_id)


def _request_email(data: dict[str, Any]) -> str:
    # OTP and UI send email_id; some callers send email — accept both for comparison only.
    return _norm_email(data.get("email_id") or data.get("email"))


def _identity_scoped_to_request(
    identity: dict[str, Any], practice: str, bot_id: Optional[str]
) -> bool:
    """Ownership is scoped to the OTP bot/account, not a re-pointable path label."""
    if bot_id is not None and str(bot_id):
        return str(identity.get("bot_id") or "") == str(bot_id)
    # Legacy fallback only when bot_id is unavailable.
    return identity.get("practice") == practice


def identity_matches_request(
    session_id: str,
    practice: str,
    data: dict[str, Any],
    bot_id: Optional[str] = None,
) -> bool:
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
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
    session_id: str, practice: str, bot_id: Optional[str] = None
) -> Optional[dict[str, str]]:
    """
    Demographics/contacts for patient lookup — only what OTP stored.
    Never trust request-supplied fields for binding lookups.
    """
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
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
    identity = get_verified_identity(session_id) or {}
    if not identity:
        return
    identity["patient_id"] = str(patient_id) if patient_id not in (None, "") else None
    if customer_id not in (None, ""):
        identity["customer_id"] = str(customer_id)
    redis_set(session_id, VERIFIED_IDENTITY_KEY, identity)


def credentials_match_verified_identity(
    session_id: str, account_id: Any
) -> bool:
    """True if no OTP binding, or auth account matches the OTP-bound practice."""
    identity = get_verified_identity(session_id)
    if not identity or not identity.get("account_id"):
        return True
    if account_id in (None, ""):
        return False
    return str(identity["account_id"]) == str(account_id)


def session_owns_patient(
    session_id: str,
    practice: str,
    patient_id: Any,
    bot_id: Optional[str] = None,
) -> bool:
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return False
    verified = identity.get("patient_id")
    if verified in (None, ""):
        return False
    return str(verified) == str(patient_id)


def deny_unbound_patient(
    session_id: str,
    practice: str,
    patient_id: Any,
    bot_id: Optional[str] = None,
):
    if session_owns_patient(session_id, practice, patient_id, bot_id=bot_id):
        return None
    from django.http import JsonResponse

    return JsonResponse({"error": "Not authorized for this patient."}, status=403)


def session_owns_customer(
    session_id: str,
    practice: str,
    customer_id: Any,
    bot_id: Optional[str] = None,
) -> bool:
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return False
    verified = identity.get("customer_id")
    if verified in (None, ""):
        return False
    return str(verified) == str(customer_id)


def deny_unbound_customer(
    session_id: str,
    practice: str,
    customer_id: Any,
    bot_id: Optional[str] = None,
):
    if session_owns_customer(session_id, practice, customer_id, bot_id=bot_id):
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
