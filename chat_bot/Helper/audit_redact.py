"""Redact secrets and PHI before request/response bodies go to audit storage."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

# Cap audit body size so HTML/error dumps cannot flood the audit API.
MAX_AUDIT_BODY_CHARS = 8_000
# Do not json.loads / walk bodies larger than this — unbounded nested strings
# previously reached the regex chain at full length and stalled workers.
MAX_AUDIT_PARSE_CHARS = 32_000
# Bound container nesting so crafted deep JSON cannot RecursionError out of audit.
MAX_AUDIT_DEPTH = 32
_DEPTH_OMITTED = "[omitted: max depth]"

_REDACTED = "[REDACTED]"

# Exact normalized key names (separators stripped) that must never leave in cleartext.
_SENSITIVE_KEY_NORM = frozenset(
    {
        # secrets / auth
        "password",
        "vendorpassword",
        "vendorid",
        "token",
        "accesstoken",
        "refreshtoken",
        "authorization",
        "auth",
        "bearer",
        "jwt",
        "secret",
        "secretkey",
        "apikey",
        "scoutkey",
        "otp",
        "userotp",
        "onetimepassword",
        # contacts / demographics (request + MaximEyes payload spellings)
        "phone",
        "phonenumber",
        "patientphone",
        "recipientphone",
        "mobilenumber",
        "mobile",
        "email",
        "emailid",
        "emailaddress",
        "recipientaddress",
        "recipientemail",
        "dob",
        "dateofbirth",
        "patientdob",
        "birthdate",
        "birthday",
        "firstname",
        "lastname",
        "middlename",
        "fullname",
        "patientname",
        "insuredname",
        "subscribername",
        "ssn",
        "socialsecurity",
        "socialsecuritynumber",
        # ids
        "insuredid",
        "memberid",
        "subscriberid",
        "patientid",
        "patientnumber",
        "ptcustomerid",
        "customerid",
        "medicalrecord",
        "mrn",
        "wfminsuranceid",
        "welcomeforminsuracedataid",
        "welcomeforminsurancedataid",
        "scheduleid",
        "ptscheduleid",
        # address
        "address",
        "street",
        "zip",
        "zipcode",
        "postalcode",
        # free-text / chat / model I/O that routinely embeds PHI
        "input",
        "message",
        "usermessage",
        "answer",
        "transcribedtext",
        "transcript",
        "conversation",
        "conversationhistory",
        "chathistory",
        "userinfo",
        "query",
        # insurance card / image blobs
        "cardimage",
        "frontimage",
        "backimage",
        "insurancecard",
        "imagedata",
        "photo",
        "base64",
        "dataurl",
        "filedata",
        "upload",
    }
)

# If a normalized key *contains* any of these, treat the whole value as sensitive.
# Avoid bare fragments like "name", "id", "card", "data" (too many false positives).
_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "bearer",
    "authorization",
    "userotp",
    "otp",
    "phonenumber",
    "patientphone",
    "recipientphone",
    "mobilenumber",
    "emailid",
    "emailaddress",
    "recipientemail",
    "recipientaddress",
    "dateofbirth",
    "patientdob",
    "birthdate",
    "firstname",
    "lastname",
    "middlename",
    "insuredname",
    "patientname",
    "fullname",
    "subscribername",
    "patientnumber",
    "patientid",
    "customerid",
    "ptcustomer",
    "memberid",
    "insuredid",
    "subscriberid",
    "wfminsurance",
    "welcomeforminsurance",
    "welcomeforminsurace",
    "medicalrecord",
    "socialsecurity",
    "userinfo",
    "transcript",
    "transcribed",
    "conversationhistory",
    "chathistory",
    "cardimage",
    "frontimage",
    "backimage",
    "insurancecard",
    "imagedata",
    "dataurl",
)

# JWT / long bearer-like literals in free text.
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_ASSIGN_SECRET_RE = re.compile(
    r'(?i)("?(?:password|token|otp|userOTP|secret|authorization|phone_number|'
    r'email_id|first_name|last_name|dob|PatientDob|MobileNumber|EmailId|'
    r'patient_number|customer_id|insuredName)"?\s*[:=]\s*)'
    r'("([^"\\]|\\.)*"|\'([^\'\\]|\\.)*\'|[^\s,;]+)'
)
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_PHONE_RE = re.compile(
    r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"
)
_DATA_URI_IMAGE_RE = re.compile(
    r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]{80,}",
    re.IGNORECASE,
)
_LONG_BASE64_RE = re.compile(r"\b[A-Za-z0-9+/]{120,}={0,2}\b")


def _norm_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _is_sensitive_key(key: Any) -> bool:
    n = _norm_key(key)
    if not n:
        return False
    if n in _SENSITIVE_KEY_NORM:
        return True
    return any(fragment in n for fragment in _SENSITIVE_KEY_FRAGMENTS)


def _redact_obj(value: Any, depth: int = 0) -> Any:
    if depth >= MAX_AUDIT_DEPTH:
        return _DEPTH_OMITTED
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if _is_sensitive_key(k):
                out[k] = _REDACTED
            else:
                out[k] = _redact_obj(v, depth + 1)
        return out
    if isinstance(value, list):
        return [_redact_obj(v, depth + 1) for v in value]
    if isinstance(value, tuple):
        return [_redact_obj(v, depth + 1) for v in value]
    if isinstance(value, str):
        # Always truncate before regex — nested JSON strings skipped the body cap.
        return _redact_raw_string(value, truncate=True)
    return value


def _redact_raw_string(text: str, *, truncate: bool = True) -> str:
    if truncate and len(text) > MAX_AUDIT_BODY_CHARS:
        text = text[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
    text = _JWT_RE.sub(_REDACTED, text)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    text = _ASSIGN_SECRET_RE.sub(rf"\1{_REDACTED}", text)
    text = _DATA_URI_IMAGE_RE.sub(f"data:image;base64,{_REDACTED}", text)
    text = _LONG_BASE64_RE.sub(_REDACTED, text)
    text = _EMAIL_RE.sub(_REDACTED, text)
    text = _PHONE_RE.sub(_REDACTED, text)
    return text


def _safe_truncated_fallback(body: Any) -> str:
    """Last-resort audit payload — must not raise."""
    try:
        text = body if isinstance(body, str) else str(body)
        if len(text) > MAX_AUDIT_BODY_CHARS:
            return text[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
        return text or "[omitted: redact failed]"
    except Exception:
        return "[omitted: redact failed]"


def redact_audit_body(body: Optional[str]) -> Optional[str]:
    """
    Return a redacted string suitable for CB_InsertLogRequestAudit.

    Never raises: RecursionError / unexpected errors fall back to truncated text
    so send_audit_log still records the request (OTP / enum trails stay intact).
    """
    try:
        if body is None:
            return None
        if not isinstance(body, str):
            body = str(body)
        stripped = body.strip()
        if not stripped:
            return body
        # Avoid shipping full HTML chatbot pages into audit storage.
        lower = stripped[:200].lower()
        if lower.startswith("<!doctype html") or lower.startswith("<html"):
            return "[omitted html response]"
        # Oversized payloads: never json.loads / walk — truncate then regex once.
        if len(stripped) > MAX_AUDIT_PARSE_CHARS:
            return _redact_raw_string(stripped, truncate=True)
        try:
            parsed = json.loads(stripped)
        except (TypeError, ValueError, json.JSONDecodeError):
            return _redact_raw_string(body, truncate=True)
        try:
            redacted = _redact_obj(parsed, depth=0)
            out = json.dumps(redacted, ensure_ascii=False, default=str)
        except RecursionError:
            return _redact_raw_string(body, truncate=True)
        except Exception:
            return _redact_raw_string(body, truncate=True)
        if len(out) > MAX_AUDIT_BODY_CHARS:
            return out[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
        return out
    except Exception:
        return _safe_truncate_fallback(body)
