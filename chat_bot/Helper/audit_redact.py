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
        "name",
        "fullname",
        "patientname",
        "insuredname",
        "subscribername",
        "membername",
        "provider",
        "providername",
        "location",
        "locationname",
        "reason",
        "reasonname",
        # Appointment booking UI field names (dev.html / AppointmentDA).
        "selectedreasonname",
        "selectedlocationname",
        "selectedproviderpame",
        "selectedprovidername",
        "apptdate",
        "appttime",
        "appointmentdate",
        "appointmenttime",
        "appointmentstatus",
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
        "idnumber",
        "idnumbernumber",
        # Insurance sync / OCR payload spellings (CB_SyncInsurrance, card OCR).
        "insurancecompanyname",
        "insurancegroupname",
        "insurancegroupnumber",
        "insuredgender",
        "insureddob",
        "insuredfirstname",
        "insuredlastname",
        "insuredmiddlename",
        "insuredsuffix",
        "patientrelationshiptoinsured",
        "customerinscompanyrelid",
        "coveragestartdate",
        "coverageenddate",
        "groupnumber",
        "groupname",
        "insurer",
        "insurername",
        "policynumber",
        "planid",
        "planname",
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
        # Generic API envelopes — views put names/DOB/appointments under these.
        "response",
        "sessionmessageslist",
        "sessionmessages",
        "content",
        "htmlcontent",
        "textcontent",
        "messagecontent",
        "innerhtml",
        "outerhtml",
        "markup",
        "html",
        "text",
        "body",
        "output",
        "reply",
        "botresponse",
        "userinput",
        "detail",
        "details",
        "description",
        "note",
        "notes",
        "summary",
        "error",
        "errmsg",
        "errormessage",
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
        "base64bitinscardfront",
        "base64bitinscardback",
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
    "membername",
    "patientnumber",
    "patientid",
    "customerid",
    "ptcustomer",
    "memberid",
    "insuredid",
    "subscriberid",
    "idnumber",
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
    "sessionmessage",
    # App booking / insurance keys (selected_*, insuranceGroup*, insured_*).
    "selectedreason",
    "selectedlocation",
    "selectedprovider",
    "reasonname",
    "locationname",
    "providername",
    "providerpame",
    "insurancegroup",
    "insurancecompany",
    "insuredgender",
    "insureddob",
    "insuredfirst",
    "insuredlast",
    "insuredmiddle",
    "insuredsuffix",
    "groupnumber",
    "groupname",
    "policynumber",
    "relationshiptoinsured",
    "inscompanyrel",
    "coveragestart",
    "coverageend",
    # Variant free-text keys (htmlContent, textContent, …) — not exact-only.
    "htmlcontent",
    "textcontent",
    "messagecontent",
    "innerhtml",
    "outerhtml",
    "cardimage",
    "frontimage",
    "backimage",
    "insurancecard",
    "imagedata",
    "dataurl",
    "base64bit",
    "inscard",
)

# JWT / long bearer-like literals in free text.
# Bound each segment; do not use \b with classes that mix word/non-word
# chars (unbounded + \b is quadratic on attacker-controlled strings).
_JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])"
    r"eyJ[A-Za-z0-9_-]{8,2048}\.[A-Za-z0-9_-]{8,2048}\.[A-Za-z0-9_-]{8,2048}"
    r"(?![A-Za-z0-9_-])"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
# Separators must not use adjacent \s*…\s* (ReDoS on long whitespace runs).
_SEP_ASSIGN = r"[ \t]{0,8}[:=][ \t]{0,8}"
_SEP_DOB = r"(?:[ \t]{0,8}[:=\-][ \t]{0,8}|[ \t]{1,16})"
_ASSIGN_SECRET_RE = re.compile(
    r'(?i)("?(?:password|token|otp|userOTP|secret|authorization|phone_number|'
    r'email_id|first_name|last_name|dob|PatientDob|MobileNumber|EmailId|'
    r'patient_number|customer_id|insuredName|Member_Name|IdNumber_Number|'
    r'insuranceGroupNumber|insuranceGroupName|insurance_Company_Name|'
    r'insured_DOB|insured_Gender|insured_Id|selected_reason_name|'
    r'selected_location_name|selected_provider_pame|selected_provider_name|'
    r'Name|Patient|Provider|Location|Reason|ApptDate|ApptTime|appointment|'
    r'Member(?:[ \t_]{0,3}(?:Name|ID|Id|Number))?|Group(?:[ \t_]{0,3}Number)?)"?'
    + _SEP_ASSIGN
    + r")"
    r'("([^"\\]|\\.)*"|\'([^\'\\]|\\.)*\'|[^\s,;\n]+)'
)
# Same ReDoS pattern as JWT: bound segments; lookarounds instead of \b.
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])"
    r"[A-Za-z0-9._%+-]{1,64}@"
    r"[A-Za-z0-9.-]{1,253}\."
    r"[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9._%+-])"
)
_PHONE_RE = re.compile(
    r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"
)
_DATA_URI_IMAGE_RE = re.compile(
    r"data:image\/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]{80,}",
    re.IGNORECASE,
)
_LONG_BASE64_RE = re.compile(r"\b[A-Za-z0-9+/]{120,}={0,2}\b")
# Prose / appointment copy that bypasses key denylists.
_DOB_PROSE_RE = re.compile(
    r"(?i)\b(?:dob|date[ \t]{1,3}of[ \t]{1,3}birth|born(?:[ \t]{1,3}on)?|birthday)\b"
    + _SEP_DOB
    + r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})"
)
_NAME_PROSE_RE = re.compile(
    r"(?i)\b(?:patient[ \t]{1,3}name|full[ \t]{1,3}name|insured[ \t]{1,3}name|"
    r"member[ \t]{1,3}name|first[ \t]{1,3}name|last[ \t]{1,3}name|name)\b"
    + _SEP_ASSIGN
    + r"[A-Za-z][A-Za-z'\-]*(?:[ \t]+[A-Za-z][A-Za-z'\-]*){0,3}"
)
_APPT_PROSE_RE = re.compile(
    r"(?i)\b(?:appointment(?:[ \t]{1,3}status)?|provider|location|reason|"
    r"selected[ \t]{1,3}(?:reason|provider|location)|"
    r"appt(?:ointment)?[ \t]{1,3}(?:date|time)|date|time)\b"
    + _SEP_ASSIGN
    + r"[^\n,;]{1,200}"
)
# Labeled alphanumeric member / group / policy IDs in free text.
_MEMBER_ID_PROSE_RE = re.compile(
    r"(?i)\b(?:member[ \t]{1,3}(?:id|number)|insured[ \t]{1,3}id|"
    r"subscriber[ \t]{1,3}(?:id|number)|group[ \t]{1,3}(?:id|number|name)|"
    r"policy[ \t]{1,3}(?:id|number)|insurance[ \t]{1,3}(?:id|number|company)|"
    r"id[ \t]{1,3}number)\b"
    + _SEP_ASSIGN
    + r"[A-Za-z0-9][A-Za-z0-9\-_/]{1,64}"
)
_ISO_DATE_RE = re.compile(r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b")
_US_DATE_RE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")


def _norm_key(key: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def _is_sensitive_key(key: Any) -> bool:
    n = _norm_key(key)
    if not n:
        return False
    if n in _SENSITIVE_KEY_NORM:
        return True
    return any(fragment in n for fragment in _SENSITIVE_KEY_FRAGMENTS)


def _looks_like_json_container(text: str) -> bool:
    s = text.lstrip()
    return bool(s) and s[0] in "{["


def _redact_json_encoded_string(text: str, depth: int) -> str:
    """Parse JSON nested inside a string value, redact, and re-serialize."""
    if len(text) > MAX_AUDIT_PARSE_CHARS:
        return _redact_raw_string(text, truncate=True)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return _redact_raw_string(text, truncate=True)
    try:
        redacted = _redact_obj(parsed, depth + 1)
        out = json.dumps(redacted, ensure_ascii=False, default=str)
    except Exception:
        return _redact_raw_string(text, truncate=True)
    if len(out) > MAX_AUDIT_BODY_CHARS:
        return out[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
    return out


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
        # JSON-encoded string values (e.g. double-encoded response bodies).
        if _looks_like_json_container(value):
            return _redact_json_encoded_string(value, depth)
        # Always truncate before regex — nested JSON strings skipped the body cap.
        return _redact_raw_string(value, truncate=True)
    return value


def _redact_raw_string(text: str, *, truncate: bool = True) -> str:
    if truncate and len(text) > MAX_AUDIT_BODY_CHARS:
        text = text[:MAX_AUDIT_BODY_CHARS] + "...[truncated]"
    text = _JWT_RE.sub(_REDACTED, text)
    text = _BEARER_RE.sub(f"Bearer {_REDACTED}", text)
    text = _ASSIGN_SECRET_RE.sub(rf"\1{_REDACTED}", text)
    text = _DOB_PROSE_RE.sub(_REDACTED, text)
    text = _NAME_PROSE_RE.sub(_REDACTED, text)
    text = _APPT_PROSE_RE.sub(_REDACTED, text)
    text = _MEMBER_ID_PROSE_RE.sub(_REDACTED, text)
    text = _DATA_URI_IMAGE_RE.sub(f"data:image;base64,{_REDACTED}", text)
    text = _LONG_BASE64_RE.sub(_REDACTED, text)
    text = _EMAIL_RE.sub(_REDACTED, text)
    text = _PHONE_RE.sub(_REDACTED, text)
    text = _ISO_DATE_RE.sub(_REDACTED, text)
    text = _US_DATE_RE.sub(_REDACTED, text)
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
        # Oversized payloads: never json.loads / walk, and never regex-only
        # scrub of a raw prefix (that drops key-based PHI redaction). Omit.
        if len(stripped) > MAX_AUDIT_PARSE_CHARS:
            return (
                f"[omitted: body too large ({len(stripped)} chars; "
                f"max parse {MAX_AUDIT_PARSE_CHARS})]"
            )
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
