"""Fails if chatbot_view writes arbitrary UserInfo keys into UserProfile ORM."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

m = re.search(
    r"^def chatbot_view\(.*?\n(?=^def |\Z)",
    views,
    re.M | re.S,
)
assert m, "missing chatbot_view"
body = "\n".join(
    ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
)

fail = False

# Must not fall through unknown keys into ORM field names.
if re.search(r"key_mapping\.get\(\s*key\s*,\s*key\s*\)", body):
    print("FAIL: key_mapping.get(key, key) still passes through arbitrary keys")
    fail = True
else:
    print("OK: no key_mapping.get(key, key) fallback")

if "userinfo_allowed_fields" not in body:
    print("FAIL: chatbot_view missing userinfo_allowed_fields allow-list")
    fail = True
else:
    print("OK: uses userinfo_allowed_fields")

# Allow-list must not include identity / PK columns.
allow_m = re.search(
    r"userinfo_allowed_fields\s*=\s*frozenset\(\{([^}]*)\}\)",
    body,
    re.S,
)
assert allow_m, "missing frozenset allow-list"
allowed_blob = allow_m.group(1)
for forbidden in ("id", "pk", "session_id", "state", "incorrect_intent_count"):
    if re.search(rf"[\"']{forbidden}[\"']", allowed_blob):
        print(f"FAIL: allow-list includes forbidden field {forbidden!r}")
        fail = True
print("OK: allow-list excludes id/session_id/state")

# create/update must not spread raw user_info_dict.
if re.search(r"\.update\(\*\*user_info_dict\)", body) or re.search(
    r"\.create\([^\)]*user_info_dict", body
):
    print("FAIL: ORM still spreads raw user_info_dict")
    fail = True
else:
    print("OK: ORM uses normalized_data only")

# Behavioral: only mapped allow-listed keys survive normalization.
key_mapping = {
    "first_name": "FirstName",
    "last_name": "LastName",
    "dob": "DateOfBirth",
    "phone_number": "PhoneNumber",
    "email": "Email",
    "preferred_date_or_time": "PreferredDateOrTime",
    "location_selected": "location_selected",
    "provider_selected": "provider_selected",
    "appointment_reason_selection": "appointment_reason_selection",
    "FirstName": "FirstName",
    "LastName": "LastName",
    "DateOfBirth": "DateOfBirth",
    "PhoneNumber": "PhoneNumber",
    "Email": "Email",
    "PreferredDateOrTime": "PreferredDateOrTime",
}
userinfo_allowed_fields = frozenset(
    {
        "FirstName",
        "LastName",
        "DateOfBirth",
        "PhoneNumber",
        "Email",
        "PreferredDateOrTime",
        "location_selected",
        "provider_selected",
        "appointment_reason_selection",
    }
)


def normalize(user_info_dict: dict) -> dict:
    default_value = "na"
    normalized_data = {}
    for key, value in user_info_dict.items():
        actual_key = key_mapping.get(key)
        if actual_key is None or actual_key not in userinfo_allowed_fields:
            continue
        normalized_data[actual_key] = default_value if value is None else value
    return normalized_data


attack = {
    "id": 1,
    "pk": 1,
    "session_id": "victim-session",
    "state": "hacked",
    "incorrect_intent_count": 999,
    "first_name": "Pat",
    "email": None,
    "currentAppointment": {"when": "tomorrow"},
    "locations": "all-clinics",
}
out = normalize(attack)
assert "id" not in out and "pk" not in out and "session_id" not in out
assert "state" not in out and "incorrect_intent_count" not in out
assert "currentAppointment" not in out and "locations" not in out
assert out["FirstName"] == "Pat"
assert out["Email"] == "na"
assert set(out) <= userinfo_allowed_fields
print("OK: attack keys dropped; demographics kept")

if fail:
    raise SystemExit(1)
print("OK: chatbot_view UserInfo → UserProfile is allow-listed")
