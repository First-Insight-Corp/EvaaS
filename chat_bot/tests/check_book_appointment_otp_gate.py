"""Fails if booking paths still trust request demographics without server OTP."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
api = (ROOT / "API" / "AppointmentAPI.py").read_text(
    encoding="utf-8", errors="replace"
)


def _fn(src: str, name: str) -> str:
    m = re.search(rf"def {name}\(.*?\n(?=\ndef |\Z)", src, re.S)
    assert m, f"missing {name}"
    return "\n".join(
        line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
    )


book_api = _fn(da, "book_appointment_api")
book_ui = _fn(api, "book_appointment_ui")

fail = False
for needle in ("get_otp_bound_lookup_fields", "forbidden"):
    if needle not in book_api:
        print(f"FAIL: book_appointment_api missing {needle}")
        fail = True
    else:
        print(f"OK: book_appointment_api uses {needle}")

for field, key in (
    ("FirstName", "first_name"),
    ("LastName", "last_name"),
    ("PatientDob", "dob"),
    ("MobileNumber", "phone_number"),
    ("EmailId", "email"),
):
    if re.search(rf'"{field}":\s*str\(data\.get', book_api):
        print(f"FAIL: book_appointment_api still takes {field} from request body")
        fail = True
    elif f'bound["{key}"]' not in book_api and f"bound['{key}']" not in book_api:
        print(f"FAIL: book_appointment_api missing bound overlay for {field}")
        fail = True
    else:
        print(f"OK: {field} comes from OTP-bound identity")

if "get_otp_bound_lookup_fields" not in book_ui:
    print("FAIL: book_appointment_ui missing OTP gate")
    fail = True
else:
    print("OK: book_appointment_ui gates on OTP-bound identity")

if "status=403" not in book_ui and "status = 403" not in book_ui:
    print("FAIL: book_appointment_ui does not return 403 without OTP")
    fail = True
else:
    print("OK: book_appointment_ui returns 403 without OTP")

if "booking_rate_limited" not in book_api:
    print("FAIL: book_appointment_api missing booking_rate_limited")
    fail = True
else:
    print("OK: book_appointment_api rate-limits schedule writes")
if "booking_contact_rate_key" not in book_api:
    print("FAIL: book_appointment_api missing stable contact booking key")
    fail = True
else:
    print("OK: book_appointment_api uses stable contact booking key")
if 'identity.get("identity_id")' in book_api:
    print("FAIL: book_appointment_api still rate-limits on reminted identity_id")
    fail = True
else:
    print("OK: book_appointment_api does not key budgets on reminted identity_id")
if "429" not in book_ui:
    print("FAIL: book_appointment_ui missing 429 for booking rate limit")
    FAIL = True
else:
    print("OK: book_appointment_ui returns 429 when rate-limited")

raise SystemExit(1 if fail else 0)
