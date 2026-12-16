"""Redact secrets and PHI before request/response bodies go to audit storage."""
from __future__ import annotations

import json
import re
from typing import Any, Optional

# Cap audit body size so HTML/error dumps cannot flood the audit API.
MAX_AUDIT_BODY_CHARS = 8_000

# Key names (case-insensitive, separators stripped) that must never leave in cleartext.
_SENSITIVE_KEY_NORM = frozenset(
    {
        "password",
        "vendorpassword",
        "vendorid",  # paired with vendor auth; still sensitive in dumps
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
        "otp",
        "userotp",
        "onetimepassword",
        "phone",
        "phonenumber",
        "recipientphone",
        "email",
        "emailid",
        "recipientaddress",
        "recipientemail",
        "dob",
        "dateofbirth",
        "firstname",
        "lastname",
        "middlename",
        "ssn",
        "socialsecurity",
        "insuredid",
        "memberid",
        "patientid",
        "customerid",
        "medicalrecord",
        "mrn",
        "address",
        "street",
        "zip",
        "zipcode",
        "postalcode",
    }
)

_REDACTED = "[REDACTED]"

# JWT / long bearer-like literals in free text.
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_ASSIGN_SECRET_RE = re.compile(
    r'(?i)("?(?:password|token|otp|userOTP|secret|authorization)"?\s*[:=]\s*)("([^"\\]|\\.)*"|\'([^\'\\]|\\.)*\'|[^\s,;]+)'
)


def _norm_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _redact_obj(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if _norm_key(k) in _SENSITIVE_KEY_NORM:
                out[k] = _REDACTED
            else:
                out[k] = _redact_obj(v)
        return out
    if isinstance(value, list):
        return [_redact_obj(v) for v in value]
    if isinstance(value, str):
        return _redact_raw_string(value, truncate=False)
    return value


def _redact_raw_string(text: str, *, truncate: bool = True) -> str:
    if truncate and len(text) > MAX_AUDIT_BODY_CHARS:
        text = text[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
    text = _JWT_RE.sub(_REDACTED, text)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    text = _ASSIGN_SECRET_RE.sub(rf"\1{_REDACTED}", text)
    return text


def redact_audit_body(body: Optional[str]) -> Optional[str]:
    """Return a redacted string suitable for CB_InsertLogRequestAudit."""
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
    try:
        parsed = json.loads(stripped)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _redact_raw_string(body)
    redacted = _redact_obj(parsed)
    out = json.dumps(redacted, ensure_ascii=False, default=str)
    if len(out) > MAX_AUDIT_BODY_CHARS:
        return out[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
    return out
