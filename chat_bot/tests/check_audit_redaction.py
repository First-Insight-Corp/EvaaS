"""Fails if RequestAuditMiddleware still ships raw secrets/PHI to the audit API."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.audit_redact import redact_audit_body  # noqa: E402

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
    }
)
out = redact_audit_body(sample)
assert out is not None
assert "1234" not in out
assert "9999" not in out
assert "django-admin-secret" not in out
assert "5551234567" not in out
assert "patient@example.com" not in out
assert "Pat" not in out
assert "1990-01-01" not in out
assert "[REDACTED]" in out
assert "/ok/practice/bot" in out

raw = 'Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaa.bbb otp=4242'
scrubbed = redact_audit_body(raw)
assert scrubbed is not None
assert "eyJ" not in scrubbed
assert "4242" not in scrubbed

assert redact_audit_body("<!DOCTYPE html><html>secret-page</html>") == "[omitted html response]"

mw = (ROOT / "middleware.py").read_text(encoding="utf-8", errors="replace")
assert "redact_audit_body" in mw
assert "request.body.decode" in mw
# Must not send undecoded raw body straight into the audit payload.
assert "RequestParameters\": (\n                    request.body.decode" not in mw.replace(
    "\r\n", "\n"
)
assert "redact_audit_body(raw_request)" in mw or "redact_audit_body(" in mw
print("OK: audit middleware redacts tokens, OTPs, passwords, and PHI")
