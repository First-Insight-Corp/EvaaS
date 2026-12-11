"""Fails if insurance delete/sync skip OTP-bound customer checks."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
for fn, needle in (
    ("delete_insurance_api", "deny_unbound_customer"),
    ("delete_insurance_api", "_insurance_id_belongs_to_customer"),
    ("save_insurance_maximeyes_api", "deny_unbound_customer"),
):
    start = src.find(f"def {fn}")
    assert start != -1, fn
    chunk = src[start : start + 1800]
    if needle not in chunk:
        raise SystemExit(f"FAIL: {fn} missing {needle}")
print("OK: insurance delete/sync require OTP-bound customer")
