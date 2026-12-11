"""Fails if sync_insurance_data still trusts client patient ids without OTP binding."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
start = src.find("def sync_insurance_data")
assert start != -1
chunk = src[start : start + 3500]
for needle in (
    "deny_unbound_customer",
    "deny_unbound_patient",
    "bound_customer_id",
    "_insurance_id_belongs_to_customer",
):
    if needle not in chunk:
        raise SystemExit(f"FAIL: sync_insurance_data missing {needle}")
if 'str(data.get(\'pt_customerID\'' in chunk and '"pt_customerID": str(bound_customer_id)' not in chunk:
    raise SystemExit("FAIL: payload still uses client pt_customerID")
print("OK: sync_insurance_data requires OTP-bound patient/customer ids")
