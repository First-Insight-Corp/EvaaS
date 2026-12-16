"""Fails if appointment book/cancel/status paths still print PHI to stdout."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")


def _fn_body(src: str, name: str) -> str:
    m = re.search(rf"def {name}\(.*?\n(?=\ndef |\Z)", src, re.S)
    assert m, f"missing {name}"
    return "\n".join(
        line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
    )


book = _fn_body(da, "book_appointment_api")
cancel = _fn_body(da, "cancel_appointment_api")
optical = _fn_body(views, "get_optical_order_status_ui")
status = _fn_body(views, "get_patient_appointment_status")

assert "Reschedule data" not in book
assert not re.search(r"print\(.*appointment_data", book)
assert "Data for cancel appointment" not in cancel
assert not re.search(r"print\(.*\{data\}", cancel)
assert "Patient number here" not in optical
assert "Response here optical order status" not in optical
assert not re.search(r"print\(.*External API Error", optical)
assert "patient appt status here" not in status

print("OK: appointment book/cancel/status paths no longer print PHI payloads")
