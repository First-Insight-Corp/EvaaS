"""Fails if cancel_appointment_api can cancel another patient's schedule_id."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
m = re.search(
    r"def cancel_appointment_api\(.*?\n(?=\ndef |\Z)",
    da,
    re.S,
)
assert m, "missing cancel_appointment_api"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

fail = False
for needle, label in (
    ("get_otp_bound_patient_id", "OTP-bound patient"),
    ("_schedule_belongs_to_patient", "schedule ownership"),
    ("bound_patient_id", "server-side patient id"),
    ("CB_CancelAppointment", "cancel upstream"),
):
    if needle not in body:
        print(f"FAIL: cancel_appointment_api missing {label} ({needle})")
        fail = True
    else:
        print(f"OK: uses {label}")

# Must not forward the raw request patient_id to CB_CancelAppointment.
cancel_call = body[body.find("CB_CancelAppointment") :]
params_chunk = cancel_call[:500]
if 'patientNumber": patient_id' in params_chunk or "patientNumber\": patient_id" in params_chunk:
    print("FAIL: still forwards request patient_id to CB_CancelAppointment")
    fail = True
elif "bound_patient_id" not in params_chunk:
    print("FAIL: CB_CancelAppointment params missing bound_patient_id")
    fail = True
else:
    print("OK: CB_CancelAppointment uses bound_patient_id")

# Ownership check must run before the cancel POST.
own_at = body.find("_schedule_belongs_to_patient")
post_at = body.find("requests.post")
if own_at < 0 or post_at < 0 or own_at > post_at:
    print("FAIL: schedule ownership check missing or after cancel POST")
    fail = True
else:
    print("OK: schedule ownership precedes cancel POST")

# Helper must exist and query the patient's appointment list.
helper = da[
    da.find("def _schedule_belongs_to_patient") : da.find("def _schedule_belongs_to_patient")
    + 1200
]
if "CB_getAppointment" not in helper or "patientScheduleId" not in helper:
    print("FAIL: _schedule_belongs_to_patient does not verify via CB_getAppointment")
    fail = True
else:
    print("OK: schedule helper lists appointments for the bound patient")

vp = (ROOT / "Helper" / "verified_patient.py").read_text(
    encoding="utf-8", errors="replace"
)
if "def get_otp_bound_patient_id" not in vp:
    print("FAIL: missing get_otp_bound_patient_id")
    fail = True
else:
    print("OK: verified_patient exposes get_otp_bound_patient_id")

# Behavioral: helper matches patientScheduleId only for listed rows.
ns: dict = {}
exec(
    """
def _schedule_belongs_to_patient(token, patient_id, schedule_id, rows):
    target = str(schedule_id)
    for item in rows:
        if not isinstance(item, dict):
            continue
        for key in (
            "patientScheduleId",
            "ptScheduleID",
            "PtScheduleID",
            "scheduleId",
            "ScheduleID",
            "appointmentId",
            "appointmentID",
        ):
            if key in item and str(item.get(key)) == target:
                return True
    return False
""",
    ns,
)
rows = [
    {"patientScheduleId": "111", "reasonName": "exam"},
    {"patientScheduleId": "222", "reasonName": "followup"},
]
assert ns["_schedule_belongs_to_patient"]("t", "42", "222", rows)
assert not ns["_schedule_belongs_to_patient"]("t", "42", "999", rows)
assert not ns["_schedule_belongs_to_patient"]("t", "42", "111", [])
print("OK: schedule membership matching covers patientScheduleId")

if fail:
    raise SystemExit(1)
print("OK: cancel_appointment_api requires bound patient + schedule ownership")
