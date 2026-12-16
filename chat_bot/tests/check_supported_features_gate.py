"""Fails if booking/cancel/insurance/status endpoints skip supportedFeatures flags."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def _fn(src: str, name: str) -> str:
    m = re.search(rf"def {name}\(.*?\n(?=\ndef |\Z)", src, re.S)
    assert m, f"missing {name}"
    return "\n".join(
        line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
    )


da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
api = (ROOT / "API" / "AppointmentAPI.py").read_text(
    encoding="utf-8", errors="replace"
)
helper = (ROOT / "Helper" / "supported_features.py").read_text(
    encoding="utf-8", errors="replace"
)

assert "def practice_feature_enabled" in helper
assert "def store_supported_features" in helper
assert "fail closed" in helper.lower()
assert "supportedFeatures_bot_" in helper

book = _fn(da, "book_appointment_api")
cancel = _fn(da, "cancel_appointment_api")
delete_ins = _fn(da, "delete_insurance_api")
save_ins = _fn(da, "save_insurance_maximeyes_api")
get_appts = _fn(da, "get_patient_appointment_api")

fail = False
for body, label, needle in (
    (book, "book_appointment_api", "CB_ALLOW_APPOINTMENT_BOOKING"),
    (cancel, "cancel_appointment_api", "CB_ALLOW_APPOINTMENT_CANCELING"),
    (delete_ins, "delete_insurance_api", "CB_ACCEPT_INSURANCE_DETAILS"),
    (save_ins, "save_insurance_maximeyes_api", "CB_ACCEPT_INSURANCE_DETAILS"),
    (get_appts, "get_patient_appointment_api", "deny_unless_any_feature"),
):
    if needle not in body:
        print(f"FAIL: {label} missing {needle}")
        fail = True
    else:
        print(f"OK: {label} checks {needle}")

# Client isReschedule / IsAppointmentIsReschedule must not pick the feature flag.
if "CB_ALLOW_APPOINTMENT_RESCHEDULING" in book and re.search(
    r"feature_key\s*=\s*\([\s\S]*CB_ALLOW_APPOINTMENT_RESCHEDULING[\s\S]*isReschedule",
    book,
):
    print("FAIL: book still selects RESCHEDULING from client isReschedule")
    fail = True
elif "if isReschedule" in book and "CB_ALLOW_APPOINTMENT_RESCHEDULING" in book[
    : book.find("feature_forbidden_dict") + 80
]:
    # Gate call must be BOOKING-only before any isReschedule upstream use.
    gate = book[book.find("feature_forbidden_dict") : book.find("feature_forbidden_dict") + 200]
    if "CB_ALLOW_APPOINTMENT_RESCHEDULING" in gate:
        print("FAIL: book feature_forbidden_dict still references RESCHEDULING")
        fail = True
    else:
        print("OK: book feature gate is BOOKING-only")
else:
    gate = book[book.find("feature_forbidden_dict") : book.find("feature_forbidden_dict") + 250]
    if "CB_ALLOW_APPOINTMENT_BOOKING" not in gate:
        print("FAIL: book feature_forbidden_dict missing BOOKING")
        fail = True
    else:
        print("OK: book feature gate is BOOKING-only")

cancel_gate = cancel[
    cancel.find("feature_forbidden_dict") : cancel.find("feature_forbidden_dict") + 250
]
if "CB_ALLOW_APPOINTMENT_CANCELING" not in cancel_gate:
    print("FAIL: cancel feature gate missing CANCELING")
    fail = True
elif "CB_ALLOW_APPOINTMENT_RESCHEDULING" in cancel_gate:
    print("FAIL: cancel still selects RESCHEDULING from client flag")
    fail = True
else:
    print("OK: cancel feature gate is CANCELING-only")

for name, needle in (
    ("get_optical_order_status_ui", "CB_ALLOW_OPTICAL_ORDER_CHECKS"),
    ("get_patient_appointment_status", "CB_ALLOW_APPOINTMENT_STATUS_CHECKING"),
    ("update_appointment_status", "CB_ALLOW_APPOINTMENT_CONFIRMATIONS"),
    ("sync_insurance_data", "CB_ACCEPT_INSURANCE_DETAILS"),
):
    body = _fn(views, name)
    if needle not in body or "deny_unless_feature" not in body:
        print(f"FAIL: {name} missing feature gate ({needle})")
        fail = True
    else:
        print(f"OK: {name} gates on {needle}")

if "store_supported_features" not in views:
    print("FAIL: views never store supportedFeatures for endpoint gates")
    fail = True
else:
    print("OK: store_supported_features used from views")

cancel_ui = _fn(api, "cancel_appointment_ui")
if "forbidden" not in cancel_ui or "403" not in cancel_ui:
    print("FAIL: cancel_appointment_ui does not return 403 when feature forbidden")
    fail = True
else:
    print("OK: cancel_appointment_ui returns 403 on forbidden")

gi = _fn(views, "get_information")
if "CB_ALLOW_APPOINTMENT_BOOKING" not in gi:
    print("FAIL: get_information lost supportedFeatures prompt map")
    fail = True
else:
    print("OK: get_information still maps supportedFeatures for the LLM")

# Endpoint gates must use bot_id binding (path last segment), not prompt-only.
if "bot_id=" not in book or "feature_forbidden_dict" not in book:
    print("FAIL: book_appointment_api missing bot-bound feature_forbidden_dict")
    fail = True

if fail:
    raise SystemExit(1)
print("OK: supportedFeatures enforced on booking/cancel/insurance/status endpoints")
