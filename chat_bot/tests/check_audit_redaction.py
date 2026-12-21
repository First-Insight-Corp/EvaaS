"""Fails if RequestAuditMiddleware still ships raw secrets/PHI to the audit API."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.audit_redact import (  # noqa: E402
    _is_sensitive_key,
    redact_audit_body,
)

sample = json.dumps(
    {
        "otp": "1234",
        "userOTP": "9999",
        "password": "django-admin-secret",
        "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb",
        "phone_number": "5551234567",
        "email_id": "patient@example.com",
        "first_name": "Pat",
        "dob": "1990-01-01",
        "path": "/ok/practice/bot",
        # App / MaximEyes spellings previously missed by exact denylist.
        "PatientDob": "1985-05-05",
        "MobileNumber": "5559876543",
        "EmailId": "insured@clinic.test",
        "FirstName": "Ada",
        "LastName": "Lovelace",
        "patient_number": "P-7788",
        "patientNumber": "P-7799",
        "insuredName": "Ada Lovelace",
        "memberId": "MEM-42",
        "wfmInsuranceId": "WFM-9",
        "input": "My DOB is 01/02/1990 and phone 555-111-2222",
        "message": "chat transcript with PHI",
        "answer": "model answer with demographics",
        "UserInfo": {"FirstName": "Pat", "Phone": "5550001111"},
        "cardImage": "data:image/png;base64," + ("A" * 200),
        "safe_flag": True,
    }
)
out = redact_audit_body(sample)
assert out is not None
parsed = json.loads(out)


def _values(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _values(v)
    else:
        yield obj


value_blob = " ".join(str(v) for v in _values(parsed))
for leaked in (
    "1234",
    "9999",
    "django-admin-secret",
    "5551234567",
    "patient@example.com",
    "1990-01-01",
    "1985-05-05",
    "5559876543",
    "insured@clinic.test",
    "Ada",
    "Lovelace",
    "P-7788",
    "P-7799",
    "MEM-42",
    "WFM-9",
    "chat transcript",
    "model answer",
    "5550001111",
    "AAAA",
):
    assert leaked not in value_blob, f"FAIL: audit value still contains {leaked!r}"
assert parsed.get("first_name") == "[REDACTED]"
assert parsed.get("path") == "/ok/practice/bot"
assert parsed.get("safe_flag") is True
assert parsed.get("PatientDob") == "[REDACTED]"
assert parsed.get("MobileNumber") == "[REDACTED]"
assert parsed.get("EmailId") == "[REDACTED]"
assert parsed.get("input") == "[REDACTED]"
assert parsed.get("message") == "[REDACTED]"
assert parsed.get("UserInfo") == "[REDACTED]"
assert parsed.get("cardImage") == "[REDACTED]"
assert "[REDACTED]" in out

raw = (
    "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb "
    "otp=4242 email=victim@example.com phone=555-444-3333 "
    "data:image/jpeg;base64," + ("B" * 150)
)
scrubbed = redact_audit_body(raw)
assert scrubbed is not None
assert "eyJ" not in scrubbed
assert "4242" not in scrubbed
assert "victim@example.com" not in scrubbed
assert "555-444-3333" not in scrubbed
assert "BBBB" not in scrubbed

assert redact_audit_body("<!DOCTYPE html><html>secret-page</html>") == "[omitted html response]"

from chat_bot.Helper.audit_redact import (  # noqa: E402
    MAX_AUDIT_BODY_CHARS,
    MAX_AUDIT_PARSE_CHARS,
    MAX_AUDIT_DEPTH,
)

# Nested JSON strings must truncate before regex (DoS via huge string values).
huge = "a" * (MAX_AUDIT_BODY_CHARS * 4)
nested = redact_audit_body(json.dumps({"note": huge, "path": "/ok"}))
assert nested is not None
assert len(nested) <= MAX_AUDIT_BODY_CHARS + 64
ar = (ROOT / "Helper" / "audit_redact.py").read_text(encoding="utf-8", errors="replace")
active_ar = "\n".join(
    ln for ln in ar.splitlines() if not ln.lstrip().startswith("#")
)
assert "_redact_raw_string(value, truncate=False)" not in active_ar
assert "MAX_AUDIT_PARSE_CHARS" in active_ar
assert "truncate=True" in active_ar
# Oversized bodies skip json.loads and must NOT regex-scrub a raw prefix
# (that drops key-based PHI redaction). Fail closed with an opaque omit.
oversized = redact_audit_body(
    '{"dob":"1990-01-01","first_name":"Pat","x":"'
    + ("b" * (MAX_AUDIT_PARSE_CHARS + 100))
    + '"}'
)
assert oversized is not None
assert "omitted" in oversized.lower()
assert "1990-01-01" not in oversized
assert "Pat" not in oversized
assert "_redact_raw_string(stripped, truncate=True)" not in active_ar

# Deep nesting must not RecursionError (would drop the whole audit record).
assert MAX_AUDIT_DEPTH <= 64
deep = None
for _ in range(MAX_AUDIT_DEPTH + 40):
    deep = {"a": deep, "otp": "9999"}
deep_out = redact_audit_body(json.dumps(deep))
assert deep_out is not None, "FAIL: deep JSON must still produce an audit body"
assert "9999" not in deep_out
assert "RecursionError" not in deep_out
# Walk must be depth-bounded in source (not only a bare try/except).
assert "MAX_AUDIT_DEPTH" in active_ar
assert "depth + 1" in active_ar or "depth+1" in active_ar.replace(" ", "")
# Outer contract: redact_audit_body must catch RecursionError / Exception.
assert "RecursionError" in active_ar
assert "except Exception" in active_ar

# Substring / variant keys must match, not only exact denylist entries.
assert _is_sensitive_key("patient_phone_number")
assert _is_sensitive_key("CB_PatientDob")
assert _is_sensitive_key("insurance_card_image")
assert not _is_sensitive_key("path")
assert not _is_sensitive_key("safe_flag")
assert _is_sensitive_key("response")
assert _is_sensitive_key("sessionMessagesList")
assert _is_sensitive_key("locationName")
assert _is_sensitive_key("htmlContent")
assert _is_sensitive_key("textContent")
assert _is_sensitive_key("HTML_Content")

html_payload = redact_audit_body(
    json.dumps(
        {
            "htmlContent": "<p>Patient Pat DOB 01/02/1990 appointment at 3pm</p>",
            "path": "/ok",
        }
    )
)
assert html_payload is not None
html_parsed = json.loads(html_payload)
assert html_parsed.get("htmlContent") == "[REDACTED]"
assert "Pat" not in html_payload
assert "01/02/1990" not in html_payload

# Generic envelopes must not ship appointment / chat prose in cleartext.
envelope = redact_audit_body(
    json.dumps(
        {
            "response": (
                "Appointment canceled for Name: Pat Patient\n"
                "DOB: 01/02/1990\nProvider: Dr Smith\nLocation: Main Clinic"
            ),
            "sessionMessagesList": [
                {"role": "user", "content": "My DOB is 03/04/1991"},
                {"role": "assistant", "content": "Your appointment is confirmed"},
            ],
            "path": "/ok/practice/bot",
            "status": 200,
        }
    )
)
assert envelope is not None
env = json.loads(envelope)
assert env.get("response") == "[REDACTED]"
assert env.get("sessionMessagesList") == "[REDACTED]"
assert env.get("path") == "/ok/practice/bot"
assert "Pat Patient" not in envelope
assert "01/02/1990" not in envelope
assert "Main Clinic" not in envelope

# JSON-encoded string values must be walked, not only top-level keys.
nested_json = redact_audit_body(
    json.dumps(
        {
            "payload": json.dumps(
                {
                    "response": "Name: Ada Lovelace DOB: 1990-01-01",
                    "first_name": "Ada",
                    "ok": True,
                }
            ),
            "path": "/ok",
        }
    )
)
assert nested_json is not None
assert "Ada" not in nested_json
assert "1990-01-01" not in nested_json
assert "Lovelace" not in nested_json

# Free-text prose (non-JSON body) must scrub labeled PHI, not only email/phone/JWT.
prose = redact_audit_body(
    "Booked for Name: Pat Patient DOB: 02/03/1988 "
    "Provider: Dr Eye Location: West Wing Reason: Follow up "
    "phone 555-222-3333"
)
assert prose is not None
assert "Pat Patient" not in prose
assert "02/03/1988" not in prose
assert "Dr Eye" not in prose
assert "West Wing" not in prose
assert "555-222-3333" not in prose

# App-specific insurance / booking keys previously missed by the denylist.
app_phi_keys = (
    "Member_Name",
    "IdNumber_Number",
    "selected_reason_name",
    "selected_location_name",
    "selected_provider_pame",
    "insuranceGroupNumber",
    "insuranceGroupName",
    "insurance_Company_Name",
    "insured_Gender",
    "insured_DOB",
    "insured_Id",
    "insured_FIRST_Name",
    "base64bitInsCardFront",
)
for k in app_phi_keys:
    assert _is_sensitive_key(k), f"FAIL: {k!r} not treated as sensitive"

app_payload = redact_audit_body(
    json.dumps(
        {
            "Member_Name": "Pat Patient",
            "IdNumber_Number": "MEM99XYZ",
            "selected_reason_name": "Annual eye exam",
            "selected_location_name": "Main Clinic",
            "selected_provider_pame": "Dr Eye",
            "insuranceGroupNumber": "GRP-7788",
            "insuranceGroupName": "Acme Vision",
            "insurance_Company_Name": "Acme Health",
            "insured_Gender": "F",
            "insured_DOB": "02/03/1988",
            "insured_Id": "INS-42",
            "base64bitInsCardFront": "AAAA" + ("B" * 40),
            "path": "/ok/practice/bot",
            "status": 200,
        }
    )
)
assert app_payload is not None
app_parsed = json.loads(app_payload)
for k in (
    "Member_Name",
    "IdNumber_Number",
    "selected_reason_name",
    "selected_location_name",
    "selected_provider_pame",
    "insuranceGroupNumber",
    "insuranceGroupName",
    "insurance_Company_Name",
    "insured_Gender",
    "insured_DOB",
    "insured_Id",
    "base64bitInsCardFront",
):
    assert app_parsed.get(k) == "[REDACTED]", f"FAIL: {k} still cleartext"
assert app_parsed.get("path") == "/ok/practice/bot"
for leaked in (
    "Pat Patient",
    "MEM99XYZ",
    "Annual eye exam",
    "Main Clinic",
    "Dr Eye",
    "GRP-7788",
    "Acme Vision",
    "Acme Health",
    "02/03/1988",
    "INS-42",
    "AAAA",
):
    assert leaked not in app_payload, f"FAIL: app PHI still in audit: {leaked!r}"

# Free-text labeled member / group IDs (value patterns, not only keys).
id_prose = redact_audit_body(
    "Member ID: ABC12XYZ Group Number: G-99 Insurance Company: Acme Health "
    "Member Name: Pat Patient"
)
assert id_prose is not None
assert "ABC12XYZ" not in id_prose
assert "G-99" not in id_prose
assert "Acme Health" not in id_prose
assert "Pat Patient" not in id_prose

src = (ROOT / "Helper" / "audit_redact.py").read_text(encoding="utf-8", errors="replace")
assert "_SENSITIVE_KEY_FRAGMENTS" in src
assert "_DATA_URI_IMAGE_RE" in src or "data:image" in src
assert "_is_sensitive_key" in src
assert "_redact_json_encoded_string" in src or "json.loads(text)" in src
assert "_DOB_PROSE_RE" in src or "date of birth" in src.lower()
assert "_MEMBER_ID_PROSE_RE" in src
assert "membername" in src
assert "idnumber" in src
assert "insurancegroupnumber" in src
assert "selectedreasonname" in src
assert '"response"' in src
# ReDoS: adjacent optional whitespace around optional separator must stay gone.
assert r"\s*[:=\-]?\s*" not in src
assert r"\s*[:=\-]?\s*" not in (ROOT / "Helper" / "audit_redact.py").read_text(
    encoding="utf-8", errors="replace"
).replace("\\\\", "")
assert "_SEP_DOB" in src and "{0,8}" in src

# Crafted DOB keyword + long whitespace must finish quickly (was quadratic).
import time

evil = "dob" + (" " * 50000) + "x"
t0 = time.perf_counter()
scrubbed_evil = redact_audit_body(evil)
elapsed = time.perf_counter() - t0
assert scrubbed_evil is not None
assert elapsed < 0.5, f"FAIL: DOB prose redact took {elapsed:.2f}s (ReDoS?)"
print(f"OK: DOB whitespace ReDoS probe finished in {elapsed:.3f}s")

# EMAIL / JWT must use bounded segments (no unbounded + \b ReDoS).
assert r"[A-Za-z0-9._%+-]+@" not in src
assert r"[A-Za-z0-9_-]{10,}\." not in src
assert "(?<![A-Za-z0-9._%+-])" in src
assert "(?<![A-Za-z0-9_-])" in src

# Near-email / near-JWT blobs that used to scan O(n²) under unbounded \b patterns.
evil_email = ("." * 20000) + "@" + ("." * 20000)
t0 = time.perf_counter()
scrubbed_email = redact_audit_body(evil_email)
elapsed_email = time.perf_counter() - t0
assert scrubbed_email is not None
assert elapsed_email < 0.5, f"FAIL: email redact took {elapsed_email:.2f}s (ReDoS?)"

evil_jwt = "eyJ" + ("a-" * 10000)
t0 = time.perf_counter()
scrubbed_jwt = redact_audit_body(evil_jwt)
elapsed_jwt = time.perf_counter() - t0
assert scrubbed_jwt is not None
assert elapsed_jwt < 0.5, f"FAIL: JWT redact took {elapsed_jwt:.2f}s (ReDoS?)"
print(
    f"OK: email/JWT ReDoS probes finished in "
    f"{elapsed_email:.3f}s / {elapsed_jwt:.3f}s"
)

mw = (ROOT / "middleware.py").read_text(encoding="utf-8", errors="replace")
assert "redact_audit_body" in mw
assert "request.body.decode" in mw
assert "RequestParameters\": (\n                    request.body.decode" not in mw.replace(
    "\r\n", "\n"
)
assert "redact_audit_body(raw_request)" in mw or "redact_audit_body(" in mw
print("OK: audit middleware redacts tokens, OTPs, passwords, PHI fields, free text, and blobs")
