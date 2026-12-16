"""Fails if optical/insurance/appointment-status views skip OTP ownership checks."""
from pathlib import Path

views = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)

def section(name: str, length: int = 2200) -> str:
    i = views.find(f"def {name}")
    assert i != -1, name
    return views[i : i + length]

checks = [
    ("get_patient_appointment_status", "deny_unbound_patient"),
    ("get_optical_order_status_ui", "deny_unbound_patient"),
    ("get_patient_insurrance_details", "deny_unbound_customer"),
    ("handoff_to_staff", "deny_unbound_handoff_phone"),
]
fail = False
for fn, needle in checks:
    body = section(fn)
    if needle not in body:
        print(f"FAIL: {fn} missing {needle}")
        fail = True
    else:
        print(f"OK: {fn} gates on {needle}")
raise SystemExit(1 if fail else 0)
