"""Server-side binding of OTP-verified visitor → practice/contact/patient."""
from __future__ import annotations

import re
import secrets
import time
import uuid
from typing import Any, Optional

from chat_bot.redis_session import (
    redis_get,
    redis_set,
    redis_delete,
    redis_hset_cas_identity,
)

VERIFIED_IDENTITY_KEY = "verified_identity"
OTP_CHALLENGE_KEY = "otp_challenge"
# Ties visitor-keyed PHI (history / UserProfile) to the OTP identity that produced it.
PHI_OWNER_IDENTITY_KEY = "phi_owner_identity_id"
# Wall-clock start of visitor-keyed PHI on this guest JWT (pre-OTP demographics
# typed into chat, Redis history, UserProfile / ChatHistory). Without this,
# ensure_visitor_phi_scope left unstamped PHI until the 300-minute guest token.
VISITOR_PHI_STARTED_AT_KEY = "visitor_phi_started_at"
# Ties MaximEyes-restored sessionMessagesList to the OTP identity that saved it.
# Mere presence of a live OTP for this bot is not enough — a new OTP cycle on the
# same guest JWT clears local PHI but leaves the backend transcript restorable.
BACKEND_TRANSCRIPT_OWNER_KEY = "backend_transcript_owner_identity_id"
# Once set, homeSessionApi must never restore sessionMessagesList for this
# visitor_id. MaximEyes keys the transcript by the long-lived guest JWT, so a
# later OTP identity that CB_SaveChat's would otherwise overwrite OWNER and
# unlock every earlier patient's messages.
BACKEND_TRANSCRIPT_CONTAMINATED_KEY = "backend_transcript_restore_blocked"
OTP_SUCCESS = "One-Time Password (OTP) validated successfully."
# Absolute max age for OTP ownership on a guest JWT (shared kiosk / family PC).
# Independent of Redis hash TTL — other session writes must not extend OTP life.
VERIFIED_IDENTITY_MAX_AGE_SECONDS = 30 * 60
# Pre-OTP (and overall) visitor-keyed PHI must not last the full guest JWT life.
# Shared kiosk: next user with the same token must not read prior typed PHI.
VISITOR_PHI_MAX_AGE_SECONDS = VERIFIED_IDENTITY_MAX_AGE_SECONDS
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


# Single addr@domain only — reject list/display forms before they reach CB_SendOTP.
# Mailers that treat the recipient as an address list would otherwise send
# attacker-written HTML to several third parties under the practice brand.
_EMAIL_LIST_OR_DISPLAY_RE = re.compile(r'[\s,;:<>()\[\]\\"\']')
# Plus allowed here for identity/mailbox-key forms; OTP delivery still rejects +.
_EMAIL_LOCAL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._%+/-]*[a-z0-9])?$", re.I)
_EMAIL_DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$",
    re.I,
)


def _single_mailbox_shape(email: Optional[str]) -> str:
    """
    Return addr@domain if email is exactly one simple mailbox; else "".

    Rejects commas/semicolons/whitespace (address lists), angle-bracket /
    display-name forms, quotes, and strings with more than one @.
    Does not strip plus-tags — callers that forbid aliases check separately.
    """
    if not email or str(email).strip().lower() in ("", "na"):
        return ""
    addr = str(email).strip().lower()
    # Exact one @ — "a@b@c" and list/display punctuation never parse as one box.
    if addr.count("@") != 1:
        return ""
    if _EMAIL_LIST_OR_DISPLAY_RE.search(addr):
        return ""
    local, _, domain = addr.partition("@")
    if not local or not domain:
        return ""
    if ".." in local or ".." in domain:
        return ""
    if not _EMAIL_LOCAL_RE.fullmatch(local):
        return ""
    if not _EMAIL_DOMAIN_RE.fullmatch(domain):
        return ""
    return f"{local}@{domain}"


def _norm_email(email: Optional[str]) -> str:
    """
    Contact form for OTP identity / proved email.

    Only a single simple mailbox survives (trim + lowercase). Do not strip
    plus-tags or Gmail dots here — those collapse aliases that were never
    submitted for delivery. Multi-address / display-name forms become "".
    """
    return _single_mailbox_shape(email)


def _email_mailbox_key(email: Optional[str]) -> str:
    """
    Deliverable-mailbox key for recipient-wide OTP send/guess budgets only.

    local+tag@domain and local@domain share one budget; Gmail/Googlemail ignore
    dots in the local part. Never use this as the proved OTP identity email.
    """
    addr = _norm_email(email)
    if not addr or "@" not in addr:
        return addr
    local, _, domain = addr.partition("@")
    if not local or not domain:
        return ""
    # RFC 5233 subaddressing — tag is not a separate mailbox for rate limits.
    if "+" in local:
        local = local.split("+", 1)[0]
    if not local:
        return ""
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
        domain = "gmail.com"
        if not local:
            return ""
    return f"{local}@{domain}"


def require_single_mailbox_email(email: Optional[str]) -> str:
    """
    OTP may only target one unambiguous mailbox.

    Rejects address lists, display-name / angle-bracket forms, and multiple @
    (mailers may treat those as several recipients). Plus-aliases
    (local+tag@domain) are also rejected: delivery may go to a mailbox the
    submitter controls while identity matching claimed another form.
    """
    raw = str(email or "").strip()
    # Reject list/display shapes on the raw string before normalization so
    # "a@x.com, b@y.com" never becomes a single proved mailbox.
    if raw.count("@") != 1 or _EMAIL_LIST_OR_DISPLAY_RE.search(raw):
        raise ValueError(
            "Email address must be a single mailbox (lists and display names "
            "are not allowed)"
        )
    proved = _norm_email(raw)
    if not proved or "@" not in proved:
        raise ValueError("Valid email required for OTP")
    local, _, _domain = proved.partition("@")
    if "+" in local:
        raise ValueError(
            "Email address must be a single mailbox (plus-aliases are not allowed)"
        )
    return proved


def _norm_name(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def bot_id_from_path(path: str) -> str:
    parts = [p for p in (path or "").split("/") if p]
    return parts[-1] if parts else ""


def invalidate_backend_transcript_restore(session_id: Optional[str]) -> None:
    """
    Permanently refuse MaximEyes sessionMessagesList restore for this visitor_id.

    The backend transcript is keyed by the guest JWT, not by OTP identity_id.
    After an OTP remint / expiry / end-chat, a later saver must not overwrite the
    ownership stamp and unlock prior patients' messages.
    """
    if not session_id or is_page_bootstrap_session(session_id):
        return
    try:
        redis_set(session_id, BACKEND_TRANSCRIPT_CONTAMINATED_KEY, "1")
    except Exception:
        pass
    try:
        redis_delete(session_id, BACKEND_TRANSCRIPT_OWNER_KEY)
    except Exception:
        pass


def _backend_transcript_restore_blocked(session_id: Optional[str]) -> bool:
    if not session_id:
        return True
    flag = redis_get(session_id, BACKEND_TRANSCRIPT_CONTAMINATED_KEY)
    return flag not in (None, "", 0, "0", False)


def _visitor_had_otp_or_transcript_state(session_id: str) -> bool:
    """True if this guest JWT already carried OTP / transcript ownership."""
    for key in (
        VERIFIED_IDENTITY_KEY,
        PHI_OWNER_IDENTITY_KEY,
        BACKEND_TRANSCRIPT_OWNER_KEY,
        BACKEND_TRANSCRIPT_CONTAMINATED_KEY,
    ):
        val = redis_get(session_id, key)
        if val not in (None, "", 0, "0", False):
            return True
    return False


def clear_visitor_phi_state(session_id: Optional[str]) -> None:
    """
    Drop PHI keyed only by the long-lived guest visitor_id.

    Chat history / profile rows outlive OTP unless scrubbed here — shared browsers
    would otherwise show the previous patient's demographics and appointments.

    Does not clear BACKEND_TRANSCRIPT_CONTAMINATED_KEY — that flag must survive
    OTP remints so a later saver cannot re-stamp restore rights.
    """
    if not session_id or is_page_bootstrap_session(session_id):
        return
    for key in (
        f"history_{session_id}",
        f"user_message_{session_id}",
        f"step{session_id}",
        f"step_{session_id}",
        PHI_OWNER_IDENTITY_KEY,
        BACKEND_TRANSCRIPT_OWNER_KEY,
        VISITOR_PHI_STARTED_AT_KEY,
    ):
        try:
            redis_delete(session_id, key)
        except Exception:
            pass
    # Legacy per-tab customer_id_{tab_id} fields — attacker-chosen tab_id filled Redis.
    try:
        from chat_bot.redis_session import redis_delete_prefix

        redis_delete_prefix(session_id, "customer_id_", max_keys=256)
    except Exception:
        pass
    try:
        from chat_bot.models import ChatHistory, UserProfile

        UserProfile.objects.filter(session_id=session_id).delete()
        ChatHistory.objects.filter(session_id=session_id).delete()
    except Exception:
        # Tests / import-time without Django — Redis scrub above still applies.
        pass


def touch_visitor_phi_lifetime(session_id: Optional[str]) -> None:
    """
    Start the visitor-PHI lifetime clock on first write (pre-OTP or OTP).

    Does not refresh on later writes — absolute max age from first PHI write.
    """
    if not session_id or is_page_bootstrap_session(session_id):
        return
    if redis_get(session_id, VISITOR_PHI_STARTED_AT_KEY) not in (None, ""):
        return
    redis_set(session_id, VISITOR_PHI_STARTED_AT_KEY, time.time())


def _visitor_phi_present(session_id: str) -> bool:
    if redis_get(session_id, f"history_{session_id}") not in (None, "", [], {}):
        return True
    if redis_get(session_id, f"user_message_{session_id}") not in (None, ""):
        return True
    try:
        from chat_bot.models import ChatHistory, UserProfile

        if UserProfile.objects.filter(session_id=session_id).exists():
            return True
        if ChatHistory.objects.filter(session_id=session_id).exists():
            return True
    except Exception:
        pass
    return False


def _enforce_visitor_phi_max_age(session_id: str) -> None:
    """Scrub visitor-keyed PHI once VISITOR_PHI_MAX_AGE_SECONDS elapses."""
    started = redis_get(session_id, VISITOR_PHI_STARTED_AT_KEY)
    if started in (None, ""):
        # Legacy unstamped PHI — start the clock on first observe so it cannot
        # last the full guest JWT; do not leave it unbounded.
        if _visitor_phi_present(session_id):
            redis_set(session_id, VISITOR_PHI_STARTED_AT_KEY, time.time())
        return
    try:
        started_at = float(started)
    except (TypeError, ValueError):
        clear_visitor_phi_state(session_id)
        return
    if started_at <= 0 or (time.time() - started_at) > VISITOR_PHI_MAX_AGE_SECONDS:
        clear_visitor_phi_state(session_id)


def clear_verified_identity(session_id: Optional[str]) -> None:
    """End OTP ownership for this visitor (reset / end-chat / expiry)."""
    if not session_id or is_page_bootstrap_session(session_id):
        return
    # Backend transcript may still hold this visitor's messages under the guest
    # JWT — block restore before scrubbing so the next OTP cannot re-stamp.
    if _visitor_had_otp_or_transcript_state(session_id):
        invalidate_backend_transcript_restore(session_id)
    redis_delete(session_id, VERIFIED_IDENTITY_KEY)
    clear_otp_challenge(session_id)
    # PHI must not survive the OTP identity that authorized it.
    clear_visitor_phi_state(session_id)


def ensure_visitor_phi_scope(session_id: Optional[str]) -> None:
    """
    Before serving visitor-keyed chat/profile PHI, drop it if:
    - the absolute visitor-PHI lifetime elapsed (including pre-OTP, no owner stamp), or
    - the OTP owner expired / was replaced.
    """
    if not session_id or is_page_bootstrap_session(session_id):
        return
    _enforce_visitor_phi_max_age(session_id)
    owner = redis_get(session_id, PHI_OWNER_IDENTITY_KEY)
    identity = get_verified_identity(session_id)
    if owner in (None, ""):
        # Legacy: OTP still valid but stamp missing — bind now so expiry can scrub.
        if identity and identity.get("identity_id"):
            redis_set(session_id, PHI_OWNER_IDENTITY_KEY, str(identity["identity_id"]))
            touch_visitor_phi_lifetime(session_id)
        return
    if not identity or str(identity.get("identity_id") or "") != str(owner):
        invalidate_backend_transcript_restore(session_id)
        clear_visitor_phi_state(session_id)


def mark_backend_transcript_owner(
    session_id: Optional[str], bot_id: Optional[str] = None
) -> None:
    """
    Record authorship after a successful CB_SaveChat for this visitor.

    - With a live OTP identity: stamp that identity as the continuous author.
    - With no OTP identity: permanently block restore. MaximEyes already holds
      unowned (pre-OTP) messages under the guest JWT; the next OTP must not
      claim them by being the first identity to save.

    No-op once restore is blocked — the last saver must not inherit a transcript
    that still contains prior visitors' messages.
    """
    if not session_id or is_page_bootstrap_session(session_id):
        return
    if _backend_transcript_restore_blocked(session_id):
        return
    identity = get_verified_identity(session_id)
    if not identity or not identity.get("identity_id"):
        # Successful save without OTP — record unowned authorship so the first
        # later OTP cannot become owner of messages it did not write.
        invalidate_backend_transcript_restore(session_id)
        return
    if bot_id is not None and str(bot_id):
        if str(identity.get("bot_id") or "") != str(bot_id):
            return
    # Only the first continuous OTP author may hold the stamp; never overwrite
    # with a different identity_id (defense in depth vs remint races).
    existing = redis_get(session_id, BACKEND_TRANSCRIPT_OWNER_KEY)
    if existing not in (None, "") and str(existing) != str(identity["identity_id"]):
        invalidate_backend_transcript_restore(session_id)
        return
    redis_set(
        session_id,
        BACKEND_TRANSCRIPT_OWNER_KEY,
        str(identity["identity_id"]),
    )


def identity_owns_backend_transcript(
    session_id: Optional[str],
    identity: Optional[dict[str, Any]],
    bot_id: str,
) -> bool:
    """
    True only when this live OTP identity both matches the bot and previously
    saved the backend transcript, and no later OTP cycle contaminated the
    visitor-keyed MaximEyes transcript.
    """
    if not session_id or not identity:
        return False
    if _backend_transcript_restore_blocked(session_id):
        return False
    if str(identity.get("bot_id") or "") != str(bot_id):
        return False
    iid = str(identity.get("identity_id") or "")
    if not iid:
        return False
    owner = redis_get(session_id, BACKEND_TRANSCRIPT_OWNER_KEY)
    return str(owner or "") == iid


def get_verified_identity(session_id: str) -> Optional[dict[str, Any]]:
    identity = redis_get(session_id, VERIFIED_IDENTITY_KEY)
    if not isinstance(identity, dict):
        return None
    # Absolute age — do not trust Redis TTL alone (any redis_set refreshes it).
    try:
        verified_at = float(identity.get("verified_at") or 0)
    except (TypeError, ValueError):
        verified_at = 0.0
    if verified_at <= 0 or (time.time() - verified_at) > VERIFIED_IDENTITY_MAX_AGE_SECONDS:
        clear_verified_identity(session_id)
        return None
    return identity


def select_single_otp_channel(
    phone: Optional[str], email: Optional[str]
) -> tuple[bool, bool, str, str]:
    """
    Exactly one OTP recipient. A single code cannot prove possession of two channels.
    Returns (is_sms, is_email, normalized_phone_or_raw, normalized_email_or_raw).
    """
    phone_raw = (phone or "").strip()
    email_raw = (email or "").strip()
    phone_ok = bool(phone_raw and phone_raw.lower() != "na" and _norm_phone(phone_raw))
    email_ok = bool(
        email_raw and email_raw.lower() != "na" and _norm_email(email_raw)
    )
    if phone_ok and email_ok:
        raise ValueError("Send OTP to exactly one of phone or email")
    if not phone_ok and not email_ok:
        raise ValueError("Phone or email required for OTP")
    if phone_ok:
        return True, False, phone_raw, ""
    # Reject plus-aliases before delivery — proved identity must match submission.
    return False, True, "", require_single_mailbox_email(email_raw)


def remember_otp_challenge(
    session_id: str,
    *,
    phone: Optional[str],
    email: Optional[str],
    is_sms: bool,
    is_email: bool,
    bot_id: str,
    account_id: str,
) -> None:
    """Record which single recipient the OTP was issued to (server-side only).

    bot_id / account_id are fixed at send time so validate cannot re-point the
    credential label to a different practice bot.
    """
    if is_page_bootstrap_session(session_id):
        raise ValueError("Cannot issue OTP on a shared page session")
    if not bot_id or not account_id:
        raise ValueError("OTP challenge requires bot_id and account_id")
    if bool(is_sms) == bool(is_email):
        raise ValueError("OTP challenge must target exactly one channel")
    phone_n = _norm_phone(phone) if is_sms else ""
    # Identity email is the single mailbox submitted for delivery — not a
    # rate-limit collapse of plus-tags / Gmail dots.
    email_n = require_single_mailbox_email(email) if is_email else ""
    if is_sms and not phone_n:
        raise ValueError("OTP challenge requires a phone recipient")
    if is_email and not email_n:
        raise ValueError("OTP challenge requires an email recipient")
    redis_set(
        session_id,
        OTP_CHALLENGE_KEY,
        {
            # Identity forms for binding; recipient_* for backend validate/send.
            "phone": phone_n,
            "email": email_n,
            "recipient_phone": (phone or "").strip() if is_sms else "",
            "recipient_email": email_n if is_email else "",
            "is_sms": bool(is_sms),
            "is_email": bool(is_email),
            "bot_id": str(bot_id),
            "account_id": str(account_id),
            "challenge_id": str(uuid.uuid4()),
            "fail_count": 0,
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

    Knowing the code proves control of the single challenge recipient — never both
    phone and email from one validation.
    """
    if bool(challenge.get("is_sms")) == bool(challenge.get("is_email")):
        raise ValueError("OTP challenge must target exactly one channel")
    req_phone = _norm_phone(data.get("phone_number"))
    req_email = _request_email(data)
    if challenge.get("is_sms") and challenge.get("phone"):
        if req_phone != challenge["phone"]:
            raise ValueError("OTP phone does not match the challenge recipient")
        return challenge["phone"], ""
    if challenge.get("is_email") and challenge.get("email"):
        if req_email != challenge["email"]:
            raise ValueError("OTP email does not match the challenge recipient")
        return "", challenge["email"]
    raise ValueError("OTP did not prove any contact channel")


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
    # Challenge was issued for a specific bot/account — refuse cross-bot validate.
    if str(challenge.get("bot_id") or "") != str(bot_id):
        raise ValueError("OTP challenge is bound to a different bot")
    if str(challenge.get("account_id") or "") != str(account_id):
        raise ValueError("OTP challenge is bound to a different account")
    # New OTP cycle on the same guest JWT — drop prior PHI and permanently
    # block MaximEyes transcript restore (visitor_id still holds old messages).
    if _visitor_had_otp_or_transcript_state(session_id):
        invalidate_backend_transcript_restore(session_id)
    clear_visitor_phi_state(session_id)
    identity_id = str(uuid.uuid4())
    redis_set(
        session_id,
        VERIFIED_IDENTITY_KEY,
        {
            "practice": practice,
            "bot_id": str(bot_id),
            "account_id": str(account_id),
            # Stable id for compare-and-swap binds — do not reuse across OTP cycles.
            "identity_id": identity_id,
            # Wall-clock start of OTP ownership — never refreshed by later binds.
            "verified_at": time.time(),
            "phone": phone,
            "email": email,
            "first_name": _norm_name(data.get("first_name")),
            "last_name": _norm_name(data.get("last_name")),
            "dob": str(data.get("dob") or "").strip(),
            "patient_id": None,
            "customer_id": None,
        },
    )
    redis_set(session_id, PHI_OWNER_IDENTITY_KEY, identity_id)
    # Fresh absolute PHI clock for this OTP cycle (clear wiped any prior stamp).
    touch_visitor_phi_lifetime(session_id)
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
    Includes identity_id so bind_verified_patient can CAS onto this snapshot.
    """
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return None
    if not identity.get("phone") and not identity.get("email"):
        return None
    identity_id = str(identity.get("identity_id") or "")
    if not identity_id:
        return None
    return {
        "first_name": identity.get("first_name") or "",
        "last_name": identity.get("last_name") or "",
        "dob": str(identity.get("dob") or "").strip(),
        "phone_number": identity.get("phone") or "",
        "email": identity.get("email") or "",
        "identity_id": identity_id,
        "bot_id": str(identity.get("bot_id") or ""),
    }


def customer_lookup_contact_mismatch(response_data: Any) -> bool:
    """
    True when upstream found a patient by demographics but the OTP contact
    did not match — historically surfaced as matched: false.
    """
    if not isinstance(response_data, dict):
        return False
    if "matched" not in response_data:
        return False
    matched = response_data.get("matched")
    if matched is False:
        return True
    if isinstance(matched, (int, float)) and matched == 0:
        return True
    if isinstance(matched, str) and matched.strip().lower() in ("false", "0", "no"):
        return True
    return False


def new_patient_lookup_response() -> dict[str, Any]:
    """
    Client body for no-record / new-customer / contact-mismatch.

    Contact mismatch must use this same shape — a dedicated matched:false body
    is an existence oracle for name+DOB against the practice.
    """
    return {
        "customerId": "0",
        "patientNumber": None,
        "isNewPatient": True,
    }


def sanitize_customer_lookup_response(
    response_data: Any,
) -> tuple[dict[str, Any], bool]:
    """
    Normalize CB_GetCustomerIdFromDetails (and similar) for the widget.

    Returns (client_body, allow_bind). Contact-mismatch responses are rewritten
    to the new-patient body and must not bind patient/customer ids.
    """
    if not isinstance(response_data, dict):
        return new_patient_lookup_response(), False
    if customer_lookup_contact_mismatch(response_data):
        return new_patient_lookup_response(), False
    out = dict(response_data)
    # Never echo matched — even true would teach clients to key on the field.
    out.pop("matched", None)
    return out, True


def bind_verified_patient(
    session_id: str,
    patient_id: Any,
    customer_id: Any = None,
    *,
    bot_id: str,
    identity_id: str,
) -> bool:
    """
    Attach patient/customer ids only onto the identity that drove the lookup.

    Plain read-modify-write is unsafe: a concurrent OTP for another bot can
    replace the identity between lookup and bind. Requires bot_id + identity_id
    from get_otp_bound_lookup_fields and compare-and-swaps in Redis.
    """
    if not bot_id or not identity_id:
        return False
    identity = get_verified_identity(session_id)
    if not identity:
        return False
    if str(identity.get("bot_id") or "") != str(bot_id):
        return False
    if str(identity.get("identity_id") or "") != str(identity_id):
        return False
    updated = dict(identity)
    updated["patient_id"] = str(patient_id) if patient_id not in (None, "") else None
    if customer_id not in (None, ""):
        updated["customer_id"] = str(customer_id)
    return bool(
        redis_hset_cas_identity(
            session_id,
            VERIFIED_IDENTITY_KEY,
            str(identity_id),
            updated,
        )
    )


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


def get_otp_bound_patient_id(
    session_id: str, practice: str, bot_id: Optional[str] = None
) -> Optional[str]:
    """Patient number proved via OTP for this visitor+bot — never trust the client."""
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return None
    verified = identity.get("patient_id")
    if verified in (None, ""):
        return None
    return str(verified)


def session_owns_patient(
    session_id: str,
    practice: str,
    patient_id: Any,
    bot_id: Optional[str] = None,
) -> bool:
    verified = get_otp_bound_patient_id(session_id, practice, bot_id=bot_id)
    if verified is None:
        return False
    return verified == str(patient_id)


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


def get_chat_logging_attribution(
    session_id: str,
    practice: str,
    bot_id: Optional[str] = None,
) -> dict[str, str]:
    """
    customerId / patientPhone for CB_SaveChat.

    Never trust request-body customer_id or phone_number. Unverified guests
    log as customer \"0\" with an empty phone; OTP-bound sessions use only the
    identity stored by bind_verified_patient / store_otp_verified_identity.
    """
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return {"customer_id": "0", "phone_number": ""}
    cust = identity.get("customer_id")
    phone = _norm_phone(identity.get("phone"))
    return {
        "customer_id": str(cust) if cust not in (None, "", "0") else "0",
        "phone_number": phone or "",
    }


def get_otp_bound_handoff_phone(
    session_id: str, practice: str, bot_id: Optional[str] = None
) -> Optional[str]:
    """
    Phone digits staff may be contacted about — only the OTP-proved mobile
    for this visitor+bot. Never trust a client-supplied phoneNumber.
    """
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return None
    phone = _norm_phone(identity.get("phone"))
    return phone or None


def deny_unbound_handoff_phone(
    session_id: str,
    practice: str,
    bot_id: Optional[str] = None,
):
    """403 unless this JWT visitor holds an OTP-verified phone for this bot."""
    if get_otp_bound_handoff_phone(session_id, practice, bot_id=bot_id):
        return None
    from django.http import JsonResponse

    return JsonResponse(
        {"error": "OTP-verified phone required for staff handoff."},
        status=403,
    )


def get_otp_bound_email(
    session_id: str, practice: str, bot_id: Optional[str] = None
) -> Optional[str]:
    """
    Email for outbound practice mail — only the OTP-proved address for this
    visitor+bot. Never trust a client-supplied recipientAddress.
    """
    identity = get_verified_identity(session_id)
    if not identity or not _identity_scoped_to_request(identity, practice, bot_id):
        return None
    email = _norm_email(identity.get("email"))
    return email or None


def deny_unbound_email(
    session_id: str,
    practice: str,
    bot_id: Optional[str] = None,
):
    """403 unless this JWT visitor holds an OTP-verified email for this bot."""
    if get_otp_bound_email(session_id, practice, bot_id=bot_id):
        return None
    from django.http import JsonResponse

    return JsonResponse(
        {"error": "OTP-verified email required to send transcription."},
        status=403,
    )


def otp_response_is_success(response_text: str) -> bool:
    text = (response_text or "").strip().strip('"')
    return text == OTP_SUCCESS or OTP_SUCCESS in text


# Server-side OTP brute-force / send limits (do not rely on client JS).
# Keyspace must dwarf every guess budget below (4 digits ≈ 10k is too small).
OTP_CODE_DIGITS = 6
# Per issued code: hard fail cap, then the challenge is retired (code unusable).
MAX_OTP_ATTEMPTS = 5
# Per (recipient, client_ip) — slows one source without a contact-only lockout
# any third party can impose on the legitimate holder.
MAX_OTP_RECIPIENT_FAILURES = 8
OTP_RECIPIENT_FAILURE_TTL_SECONDS = 24 * 60 * 60
# Rolling per (recipient, IP) budget — short TTL so one IP cannot burn forever.
MAX_OTP_RECIPIENT_FAILURES_LIFETIME = 15
OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days
# Back-compat alias (tests / older imports).
OTP_RECIPIENT_LIFETIME_TTL_SECONDS = OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS
# Recipient-wide *hourly* guess budget (no IP). Bounds rotating-IP enumeration
# of a 6-digit code. Short TTL only — not a multi-day contact lockout.
MAX_OTP_RECIPIENT_GUESSES_HOURLY = 20
OTP_RECIPIENT_GUESSES_HOURLY_SECONDS = 60 * 60
MAX_OTP_SENDS = 3
OTP_SEND_WINDOW_SECONDS = 15 * 60
# No recipient-wide send caps: any guest who knows a phone/email could exhaust
# them and stop the patient from receiving OTP. Bound sends with caller-scoped
# keys (session / IP / recipient+IP) plus tenant/global channel budgets instead.
# Caps not tied to a single contact — stop SMS-pumping via rotating destinations / reminted JWTs.
MAX_OTP_SENDS_PER_SESSION = 5
MAX_OTP_SENDS_PER_IP = 10
# Tenant/global channel counters are observability only — never fail-closed.
# A handful of IPs each hitting the per-IP shared cap would otherwise exhaust
# these fixed pools and HTTP-429 every patient of a practice (or all practices).
MAX_OTP_SMS_PER_PRACTICE_PER_HOUR = 30  # soft metric watermark; not a deny gate
MAX_OTP_SMS_PER_HOUR_GLOBAL = 200
MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR = 30
MAX_OTP_EMAIL_PER_HOUR_GLOBAL = 200
# Fail-closed per-IP contribution toward shared SMS/email (15m IP caps reset).
MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR = 6
MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR = 6
OTP_SMS_BUDGET_WINDOW_SECONDS = 60 * 60
OTP_EMAIL_BUDGET_WINDOW_SECONDS = 60 * 60
# Billable OTP SMS: allowlist US + Canada geographic NPAs only (fail closed).
# A denylist of "high-cost" codes misses Caribbean/territory overlays (658, 242,
# 246, 670, 671, 684, …) and lets any unlisted prefix through. Toll-free,
# premium, non-geographic, and all non-US/CA +1 regions are absent here on
# purpose. Derived from libphonenumber +1 geocoding minus those regions.
_ALLOWED_US_CA_NANP_NPA = frozenset(
    {
        "201", "202", "203", "204", "205", "206", "207", "208", "209", "210", "212", "213",
        "214", "215", "216", "217", "218", "219", "220", "223", "224", "225", "226", "227",
        "228", "229", "231", "234", "235", "236", "239", "240", "248", "249", "250", "251",
        "252", "253", "254", "256", "257", "260", "262", "263", "267", "269", "270", "272",
        "273", "274", "276", "279", "281", "283", "289", "301", "302", "303", "304", "305",
        "306", "307", "308", "309", "310", "312", "313", "314", "315", "316", "317", "318",
        "319", "320", "321", "323", "324", "325", "326", "327", "329", "330", "331", "332",
        "334", "336", "337", "339", "341", "343", "346", "347", "350", "351", "352", "353",
        "354", "360", "361", "363", "364", "365", "367", "368", "369", "380", "382", "385",
        "386", "387", "401", "402", "403", "404", "405", "406", "407", "408", "409", "410",
        "412", "413", "414", "415", "416", "417", "418", "419", "423", "424", "425", "428",
        "430", "431", "432", "434", "435", "437", "438", "440", "442", "443", "445", "447",
        "448", "450", "458", "460", "463", "464", "468", "469", "470", "472", "474", "475",
        "478", "479", "480", "484", "501", "502", "503", "504", "505", "506", "507", "508",
        "509", "510", "512", "513", "514", "515", "516", "517", "518", "519", "520", "530",
        "531", "534", "539", "540", "541", "548", "551", "557", "559", "561", "562", "563",
        "564", "567", "570", "571", "572", "573", "574", "575", "579", "580", "581", "582",
        "584", "585", "586", "587", "601", "602", "603", "604", "605", "606", "607", "608",
        "609", "610", "612", "613", "614", "615", "616", "617", "618", "619", "620", "623",
        "626", "628", "629", "630", "631", "636", "639", "640", "641", "645", "646", "647",
        "650", "651", "656", "657", "659", "660", "661", "662", "667", "669", "672", "678",
        "680", "681", "682", "683", "686", "689", "701", "702", "703", "704", "705", "706",
        "707", "708", "709", "712", "713", "714", "715", "716", "717", "718", "719", "720",
        "724", "725", "726", "727", "728", "730", "731", "732", "734", "737", "738", "740",
        "742", "743", "747", "748", "753", "754", "757", "760", "762", "763", "765", "769",
        "770", "771", "772", "773", "774", "775", "778", "779", "780", "781", "782", "785",
        "786", "801", "802", "803", "804", "805", "806", "807", "808", "810", "812", "813",
        "814", "815", "816", "817", "818", "819", "820", "821", "825", "826", "828", "830",
        "831", "832", "835", "838", "839", "840", "843", "845", "847", "848", "850", "851",
        "854", "856", "857", "858", "859", "860", "862", "863", "864", "865", "867", "870",
        "872", "873", "878", "879", "901", "902", "903", "904", "905", "906", "907", "908",
        "909", "910", "912", "913", "914", "915", "916", "917", "918", "919", "920", "925",
        "928", "929", "930", "931", "934", "936", "937", "938", "940", "941", "942", "943",
        "945", "947", "948", "949", "951", "952", "954", "956", "959", "970", "971", "972",
        "973", "975", "978", "979", "980", "983", "984", "985", "986", "989",
    }
)


def generate_otp_code() -> str:
    """Cryptographically random numeric OTP for CB_SendOTP userOTP."""
    return f"{secrets.randbelow(10 ** OTP_CODE_DIGITS):0{OTP_CODE_DIGITS}d}"


def otp_code_is_well_formed(otp: Any) -> bool:
    text = str(otp or "").strip()
    return text.isdigit() and len(text) == OTP_CODE_DIGITS


def otp_recipient_key(challenge: dict[str, Any]) -> str:
    """Stable lockout key from the mailbox the code targets (alias-collapsed)."""
    if challenge.get("is_sms") and challenge.get("phone"):
        return f"phone:{challenge['phone']}"
    if challenge.get("is_email") and challenge.get("email"):
        # Budgets share one key across plus-tag / Gmail-dot variants; identity
        # still stores the exact single mailbox from require_single_mailbox_email.
        return f"email:{_email_mailbox_key(challenge['email'])}"
    raise ValueError("OTP challenge has no recipient")


def _normalize_client_ip(client_ip: Optional[str]) -> str:
    """Rate-limit bucket (IPv6 collapsed to /64)."""
    from chat_bot.Helper.chat_limits import rate_limit_ip_key

    return rate_limit_ip_key((client_ip or "").strip() or "unknown")


def sms_destination_allowed(phone: str) -> bool:
    """
    True if this phone may receive a billable OTP SMS.

    Guests can name any NANP number. Only US/Canada geographic NPAs are
    allowed — fail closed for Caribbean/territory overlays, toll-free,
    premium-rate, and every prefix not on the allowlist (callers should
    already normalize to +1).
    """
    digits = "".join(c for c in str(phone or "") if c.isdigit())
    if digits.startswith("1") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) != 10:
        return False
    return digits[:3] in _ALLOWED_US_CA_NANP_NPA


def _otp_send_account_key(account_id: str) -> str:
    """Tenant SMS budget — keyed on Welcomeform accountId, never a path label."""
    return f"otp_send_account:{(account_id or '').strip() or 'unknown'}"


# Back-compat alias (argument must still be account_id, not path practice).
_otp_send_practice_key = _otp_send_account_key


def _otp_send_global_sms_key() -> str:
    return "otp_send_sms_global"


def _otp_send_email_account_key(account_id: str) -> str:
    """Tenant email OTP budget — keyed on accountId, never a path label."""
    return f"otp_send_email_account:{(account_id or '').strip() or 'unknown'}"


_otp_send_email_practice_key = _otp_send_email_account_key


def _otp_send_shared_sms_ip_key(client_ip: str) -> str:
    """Per-IP contribution toward shared SMS (tenant/global) budgets."""
    return f"otp_send_shared_sms_ip:{_normalize_client_ip(client_ip)}"


def _otp_send_shared_email_ip_key(client_ip: str) -> str:
    """Per-IP contribution toward shared email (tenant/global) budgets."""
    return f"otp_send_shared_email_ip:{_normalize_client_ip(client_ip)}"


def _otp_send_global_email_key() -> str:
    return "otp_send_email_global"


def _otp_recipient_guesses_hourly_key(challenge: dict[str, Any]) -> str:
    return f"otp_fail_recipient_hourly:{otp_recipient_key(challenge)}"


def _otp_recipient_ip_daily_key(challenge: dict[str, Any], client_ip: str) -> str:
    return (
        f"otp_fail_recipient_ip_daily:"
        f"{otp_recipient_key(challenge)}:{_normalize_client_ip(client_ip)}"
    )


def _otp_recipient_ip_lifetime_key(challenge: dict[str, Any], client_ip: str) -> str:
    return (
        f"otp_fail_recipient_ip_lifetime:"
        f"{otp_recipient_key(challenge)}:{_normalize_client_ip(client_ip)}"
    )


# Back-compat aliases for tests / older names.
def _otp_recipient_failure_key(
    challenge: dict[str, Any], client_ip: str = "unknown"
) -> str:
    return _otp_recipient_ip_daily_key(challenge, client_ip)


def _otp_recipient_lifetime_failure_key(
    challenge: dict[str, Any], client_ip: str = "unknown"
) -> str:
    return _otp_recipient_ip_lifetime_key(challenge, client_ip)


def _otp_code_failure_key(session_id: str, challenge: dict[str, Any]) -> str:
    cid = str(challenge.get("challenge_id") or "").strip() or "unknown"
    return f"otp_fail_code:{session_id}:{cid}"


def _otp_attempt_keys(
    session_id: str,
    practice: str,
    *,
    challenge: Optional[dict[str, Any]] = None,
    data: Optional[dict[str, Any]] = None,
    client_ip: str = "unknown",
) -> tuple[str, ...]:
    # practice / validate-body contacts are attacker-controlled and must not
    # partition or reset lockouts. Failure keys are recipient+IP (+ per-code).
    del practice
    del data
    if not challenge:
        raise ValueError("OTP attempt keys require the send challenge")
    # Lifetime key intentionally omitted — clear_otp_failures must not wipe it.
    return (
        _otp_recipient_ip_daily_key(challenge, client_ip),
        _otp_code_failure_key(session_id, challenge),
    )


def _otp_send_keys(session_id: str, challenge: dict[str, Any]) -> tuple[str, ...]:
    """Per session+recipient send key (not a global per-recipient owner lock)."""
    recipient = otp_recipient_key(challenge)
    return (
        f"otp_send_session_recipient:{session_id}:{recipient}",
    )


def _otp_send_ip_key(challenge: dict[str, Any], client_ip: str) -> str:
    return (
        f"otp_send_recipient_ip:"
        f"{otp_recipient_key(challenge)}:{_normalize_client_ip(client_ip)}"
    )


def _otp_send_session_key(session_id: str) -> str:
    return f"otp_send_session:{session_id}"


def _otp_send_ip_global_key(client_ip: str) -> str:
    return f"otp_send_ip:{_normalize_client_ip(client_ip)}"


def _bump_counter(key: str, window: int) -> int:
    """Atomically increment a counter (add+incr; avoids get/set races)."""
    from django.core.cache import cache

    if cache.add(key, 1, timeout=window):
        return 1
    try:
        return int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, timeout=window)
        return 1


def _decr_counter(key: str) -> None:
    """Refund one unit after a denied reservation (best-effort)."""
    from django.core.cache import cache

    try:
        left = int(cache.decr(key))
        if left <= 0:
            cache.delete(key)
    except Exception:
        try:
            cache.delete(key)
        except Exception:
            pass


def _challenge_fail_count(challenge: Optional[dict[str, Any]]) -> int:
    if not challenge:
        return 0
    try:
        return int(challenge.get("fail_count") or 0)
    except (TypeError, ValueError):
        return 0


def _client_ip_from_request(request) -> str:
    from chat_bot.Helper.chat_limits import client_ip_from_request

    return client_ip_from_request(request) if request is not None else "unknown"


def _recipient_ip_failures_at_cap(
    challenge: dict[str, Any], client_ip: str
) -> bool:
    from django.core.cache import cache

    ip = _normalize_client_ip(client_ip)
    daily = int(cache.get(_otp_recipient_ip_daily_key(challenge, ip)) or 0)
    lifetime = int(cache.get(_otp_recipient_ip_lifetime_key(challenge, ip)) or 0)
    return (
        daily >= MAX_OTP_RECIPIENT_FAILURES
        or lifetime >= MAX_OTP_RECIPIENT_FAILURES_LIFETIME
    )


def _recipient_guesses_hourly_at_cap(challenge: dict[str, Any]) -> bool:
    from django.core.cache import cache

    return (
        int(cache.get(_otp_recipient_guesses_hourly_key(challenge)) or 0)
        >= MAX_OTP_RECIPIENT_GUESSES_HOURLY
    )


def otp_attempts_blocked(
    session_id: str,
    practice: str,
    data: Optional[dict[str, Any]] = None,
    *,
    challenge: Optional[dict[str, Any]] = None,
    client_ip: Optional[str] = None,
    request=None,
) -> bool:
    from django.core.cache import cache

    del practice
    del data
    if not challenge:
        raise ValueError("OTP attempt check requires the send challenge")
    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    code_used = int(cache.get(_otp_code_failure_key(session_id, challenge)) or 0)
    if code_used >= MAX_OTP_ATTEMPTS or _challenge_fail_count(challenge) >= MAX_OTP_ATTEMPTS:
        return True
    if _recipient_guesses_hourly_at_cap(challenge):
        return True
    return _recipient_ip_failures_at_cap(challenge, client_ip or "unknown")


def reserve_otp_attempt(
    session_id: str,
    practice: str,
    *,
    challenge: dict[str, Any],
    client_ip: Optional[str] = None,
    request=None,
) -> tuple[bool, Optional[dict[str, Any]]]:
    """
    Atomically consume one guess slot before calling CB_ValidateOTP.

    Caller-scoped budgets (per-code, recipient+IP) are consumed first.
    The recipient-wide hourly guess counter is bumped only after those pass;
    if it then rejects, that unit is refunded so a refused guess cannot lock
    out the contact for every other caller.
    """
    del practice
    if not challenge:
        raise ValueError("OTP attempt reservation requires the send challenge")
    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    ip = _normalize_client_ip(client_ip)

    live = get_otp_challenge(session_id)
    if not live:
        return False, None
    if str(live.get("challenge_id") or "") != str(challenge.get("challenge_id") or ""):
        # Stale snapshot — do not validate against a replaced/retired code.
        return False, None

    # 1) Caller-controlled scopes first — never touch recipient-wide yet.
    daily_count = _bump_counter(
        _otp_recipient_ip_daily_key(live, ip),
        OTP_RECIPIENT_FAILURE_TTL_SECONDS,
    )
    lifetime_count = _bump_counter(
        _otp_recipient_ip_lifetime_key(live, ip),
        OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS,
    )
    code_count = _bump_counter(
        _otp_code_failure_key(session_id, live),
        OTP_RECIPIENT_FAILURE_TTL_SECONDS,
    )
    live["fail_count"] = code_count
    challenge["fail_count"] = code_count
    redis_set(session_id, OTP_CHALLENGE_KEY, live)

    if (
        code_count > MAX_OTP_ATTEMPTS
        or daily_count > MAX_OTP_RECIPIENT_FAILURES
        or lifetime_count > MAX_OTP_RECIPIENT_FAILURES_LIFETIME
    ):
        clear_otp_challenge(session_id)
        return False, None

    # 2) Recipient-wide hourly only after the caller cleared their own limits.
    hourly_key = _otp_recipient_guesses_hourly_key(live)
    hourly_global = _bump_counter(
        hourly_key,
        OTP_RECIPIENT_GUESSES_HOURLY_SECONDS,
    )
    if hourly_global > MAX_OTP_RECIPIENT_GUESSES_HOURLY:
        _decr_counter(hourly_key)
        clear_otp_challenge(session_id)
        return False, None
    return True, live


def record_otp_failure(
    session_id: str,
    practice: str,
    data: Optional[dict[str, Any]] = None,
    *,
    challenge: Optional[dict[str, Any]] = None,
    client_ip: Optional[str] = None,
    request=None,
) -> bool:
    """
    Legacy helper: prefer reserve_otp_attempt before the backend call.
    Still available for paths that already reserved; returns lockout state.
    """
    del data
    if not challenge:
        raise ValueError("OTP failure recording requires the send challenge")
    locked = otp_attempts_blocked(
        session_id,
        practice,
        challenge=challenge,
        client_ip=client_ip,
        request=request,
    )
    if locked:
        clear_otp_challenge(session_id)
    return locked


def clear_otp_failures(
    session_id: str,
    practice: str,
    data: Optional[dict[str, Any]] = None,
    *,
    challenge: Optional[dict[str, Any]] = None,
    client_ip: Optional[str] = None,
    request=None,
) -> None:
    """
    Clear per-code / daily IP counters after a successful OTP.

    Clears the short recipient-hourly guess counter so a verified owner recovers.
    Does not clear per-IP rolling or recipient send budgets.
    """
    from django.core.cache import cache

    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    for key in _otp_attempt_keys(
        session_id,
        practice,
        challenge=challenge,
        data=data,
        client_ip=client_ip or "unknown",
    ):
        cache.delete(key)
    if challenge:
        try:
            cache.delete(_otp_recipient_guesses_hourly_key(challenge))
        except ValueError:
            pass


def otp_send_blocked(
    session_id: str,
    challenge: dict[str, Any],
    *,
    client_ip: Optional[str] = None,
    request=None,
    account_id: str = "",
    practice: str = "",
) -> bool:
    """
    Read-only view of send budgets. Prefer reserve_otp_send before CB_SendOTP
    so concurrent requests cannot all pass a stale check.

    account_id must be the Welcomeform tenant id from bot credentials — not a
    client path label (practice= is accepted only as a deprecated alias).
    """
    from django.core.cache import cache

    # account_id/practice retained for API compatibility; tenant/global soft
    # counters are not deny gates (see reserve_otp_send).
    _ = (account_id or practice or "").strip()
    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    ip = _normalize_client_ip(client_ip)
    # Attacker who already burned failure budget from this IP cannot keep
    # requesting codes for the same victim; the owner on another IP still can.
    if _recipient_ip_failures_at_cap(challenge, ip):
        return True
    if int(cache.get(_otp_send_ip_key(challenge, ip)) or 0) >= MAX_OTP_SENDS:
        return True
    if int(cache.get(_otp_send_session_key(session_id)) or 0) >= MAX_OTP_SENDS_PER_SESSION:
        return True
    if int(cache.get(_otp_send_ip_global_key(ip)) or 0) >= MAX_OTP_SENDS_PER_IP:
        return True
    for key in _otp_send_keys(session_id, challenge):
        if int(cache.get(key) or 0) >= MAX_OTP_SENDS:
            return True
    if challenge.get("is_sms"):
        if (
            int(cache.get(_otp_send_shared_sms_ip_key(ip)) or 0)
            >= MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR
        ):
            return True
    if challenge.get("is_email"):
        if (
            int(cache.get(_otp_send_shared_email_ip_key(ip)) or 0)
            >= MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR
        ):
            return True
    return False


def _shared_otp_send_keys(
    challenge: dict[str, Any],
    *,
    account_id: str,
    client_ip: str,
) -> list[str]:
    """Tenant/global (+ per-IP shared contribution) keys reserved for a send."""
    tenant = (account_id or "").strip()
    ip = _normalize_client_ip(client_ip)
    keys: list[str] = []
    if challenge.get("is_sms"):
        keys.extend(
            (
                _otp_send_account_key(tenant),
                _otp_send_global_sms_key(),
                _otp_send_shared_sms_ip_key(ip),
            )
        )
    if challenge.get("is_email"):
        keys.extend(
            (
                _otp_send_email_account_key(tenant),
                _otp_send_global_email_key(),
                _otp_send_shared_email_ip_key(ip),
            )
        )
    return keys


def release_otp_send_shared(
    challenge: dict[str, Any],
    *,
    account_id: str = "",
    client_ip: Optional[str] = None,
    request=None,
) -> None:
    """
    Refund tenant/global shared OTP budgets after CB_SendOTP fails.

    Caller-scoped counters stay (they bound that guest). Shared tenant/global
    (+ per-IP shared contribution) units are given back when nothing was
    actually delivered, so a failed send cannot starve other patients.
    """
    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    for key in _shared_otp_send_keys(
        challenge, account_id=account_id, client_ip=client_ip or "unknown"
    ):
        _decr_counter(key)


def reserve_otp_send(
    session_id: str,
    challenge: dict[str, Any],
    *,
    client_ip: Optional[str] = None,
    request=None,
    account_id: str = "",
    practice: str = "",
) -> bool:
    """
    Atomically consume one OTP-send slot before calling CB_SendOTP.

    Caller-scoped budgets (session / IP / recipient+IP) are consumed first.
    After those pass, the per-IP shared contribution cap is fail-closed so one
    source cannot rotate fictitious recipients without bound.

    Tenant/global channel counters are bumped for visibility only — they must
    not deny. Fixed fail-closed tenant/global pools let a handful of IPs each
    hit the per-IP shared cap and HTTP-429 every patient of that practice (or
    the whole platform).

    There is no recipient-wide send counter: a guest who knows a contact must
    not be able to exhaust a budget that blocks the patient on another IP.

    On CB_SendOTP failure, call release_otp_send_shared so a failed delivery
    does not keep shared metric / per-IP contribution units.

    account_id must be the Welcomeform accountId resolved from bot_id — never
    the client-supplied path practice label (practice= is a deprecated alias).
    """
    tenant = (account_id or practice or "").strip()
    if request is not None and not client_ip:
        client_ip = _client_ip_from_request(request)
    ip = _normalize_client_ip(client_ip)
    if _recipient_ip_failures_at_cap(challenge, ip):
        return False
    if challenge.get("is_sms") and not sms_destination_allowed(
        str(challenge.get("phone") or "")
    ):
        return False

    # 1) Caller-controlled scopes first — never touch shared yet.
    recipient_ip_count = _bump_counter(
        _otp_send_ip_key(challenge, ip), OTP_SEND_WINDOW_SECONDS
    )
    session_recipient_counts = [
        _bump_counter(key, OTP_SEND_WINDOW_SECONDS)
        for key in _otp_send_keys(session_id, challenge)
    ]
    session_count = _bump_counter(
        _otp_send_session_key(session_id), OTP_SEND_WINDOW_SECONDS
    )
    ip_count = _bump_counter(_otp_send_ip_global_key(ip), OTP_SEND_WINDOW_SECONDS)

    if (
        recipient_ip_count > MAX_OTP_SENDS
        or any(c > MAX_OTP_SENDS for c in session_recipient_counts)
        or session_count > MAX_OTP_SENDS_PER_SESSION
        or ip_count > MAX_OTP_SENDS_PER_IP
    ):
        return False

    # 2) Shared scopes only after the caller cleared their own limits.
    #    Per-IP shared contribution is the only fail-closed shared gate.
    #    Tenant/global are soft metrics — never deny on them.
    shared_keys: list[str] = []
    shared_sms_ip = 0
    shared_email_ip = 0
    if challenge.get("is_sms"):
        sms_ip_key = _otp_send_shared_sms_ip_key(ip)
        sms_account_key = _otp_send_account_key(tenant)
        sms_global_key = _otp_send_global_sms_key()
        shared_sms_ip = _bump_counter(sms_ip_key, OTP_SMS_BUDGET_WINDOW_SECONDS)
        shared_keys.append(sms_ip_key)
        _bump_counter(sms_account_key, OTP_SMS_BUDGET_WINDOW_SECONDS)
        shared_keys.append(sms_account_key)
        _bump_counter(sms_global_key, OTP_SMS_BUDGET_WINDOW_SECONDS)
        shared_keys.append(sms_global_key)
    if challenge.get("is_email"):
        email_ip_key = _otp_send_shared_email_ip_key(ip)
        email_account_key = _otp_send_email_account_key(tenant)
        email_global_key = _otp_send_global_email_key()
        shared_email_ip = _bump_counter(email_ip_key, OTP_EMAIL_BUDGET_WINDOW_SECONDS)
        shared_keys.append(email_ip_key)
        _bump_counter(email_account_key, OTP_EMAIL_BUDGET_WINDOW_SECONDS)
        shared_keys.append(email_account_key)
        _bump_counter(email_global_key, OTP_EMAIL_BUDGET_WINDOW_SECONDS)
        shared_keys.append(email_global_key)

    shared_denied = (
        (challenge.get("is_sms") and shared_sms_ip > MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR)
        or (
            challenge.get("is_email")
            and shared_email_ip > MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR
        )
    )
    if shared_denied:
        # Give shared units back — a deny must not inflate soft metrics either.
        for key in shared_keys:
            _decr_counter(key)
        return False
    return True


def record_otp_send(
    session_id: str,
    challenge: dict[str, Any],
    *,
    client_ip: Optional[str] = None,
    request=None,
    account_id: str = "",
    practice: str = "",
) -> None:
    """Legacy helper: prefer reserve_otp_send before the backend call."""
    reserve_otp_send(
        session_id,
        challenge,
        client_ip=client_ip,
        request=request,
        account_id=account_id or practice,
    )
