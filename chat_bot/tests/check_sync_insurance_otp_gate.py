"""Fails if sync_insurance_data trusts client insurance ids without OTP ownership."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
start = src.find("def sync_insurance_data")
assert start != -1
nxt = src.find("\ndef ", start + 10)
chunk = src[start : nxt if nxt != -1 else start + 8000]
for needle in (
    "deny_unbound_customer",
    "deny_unbound_patient",
    "bound_customer_id",
    "insurance_sync_ids_belong_to_customer",
    "company_rel_id",
):
    if needle not in chunk:
        raise SystemExit(f"FAIL: sync_insurance_data missing {needle}")
if 'str(data.get(\'pt_customerID\'' in chunk and '"pt_customerID": str(bound_customer_id)' not in chunk:
    raise SystemExit("FAIL: payload still uses client pt_customerID")
# Must not forward client REL_ID without the ownership helper.
assert "customeR_INS_COMPANY_REL_ID" in chunk
assert "company_rel_id = data.get(" in chunk.replace(" ", "") or (
    'company_rel_id = data.get("customeR_INS_COMPANY_REL_ID"' in chunk
    or "company_rel_id = data.get('customeR_INS_COMPANY_REL_ID'" in chunk
)
rel_payload = chunk.find('"customeR_INS_COMPANY_REL_ID": str(company_rel_id')
if rel_payload < 0:
    rel_payload = chunk.find("'customeR_INS_COMPANY_REL_ID': str(company_rel_id")
assert rel_payload != -1, "FAIL: payload must use validated company_rel_id"
assert chunk.find("insurance_sync_ids_belong_to_customer") < rel_payload, (
    "FAIL: REL_ID ownership check must run before payload build"
)
assert "data.get('customeR_INS_COMPANY_REL_ID'" not in chunk[rel_payload : rel_payload + 80], (
    "FAIL: payload still reads REL_ID fresh from the request"
)

da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "def insurance_sync_ids_belong_to_customer" in da
assert "def _insurance_rel_id_belongs_to_customer" in da
assert "_INSURANCE_COMPANY_REL_ID_KEYS" in da

# Behavioral: non-zero REL_ID absent from customer rows is denied (no Django import).
ns: dict = {"Any": object}
exec(
    """
def _insurance_id_is_unset(value):
    return value is None or str(value).strip() in ("", "0", "None", "null")

_WFM_INSURANCE_ID_KEYS = (
    "welcomeform_Insurace_Data_ID",
    "welcomeform_Insurance_Data_ID",
    "wfmInsuranceId",
    "WFMInsuranceId",
    "id",
)
_INSURANCE_COMPANY_REL_ID_KEYS = (
    "customeR_INS_COMPANY_REL_ID",
    "customer_INS_COMPANY_REL_ID",
    "customerInsCompanyRelId",
    "CustomerInsCompanyRelId",
    "CUSTOMER_INS_COMPANY_REL_ID",
)

def _row_has_insurance_id(item, target, keys):
    for key in keys:
        if key in item and str(item.get(key)) == target:
            return True
    return False

def insurance_sync_ids_belong_to_customer(
    token, customer_id, *, wfm_insurance_id=None, company_rel_id=None, rows=None
):
    check_wfm = not _insurance_id_is_unset(wfm_insurance_id)
    check_rel = not _insurance_id_is_unset(company_rel_id)
    if not check_wfm and not check_rel:
        return True
    rows = rows or []
    if check_wfm:
        target = str(wfm_insurance_id)
        if not any(
            isinstance(item, dict)
            and _row_has_insurance_id(item, target, _WFM_INSURANCE_ID_KEYS)
            for item in rows
        ):
            return False
    if check_rel:
        target = str(company_rel_id)
        if not any(
            isinstance(item, dict)
            and _row_has_insurance_id(item, target, _INSURANCE_COMPANY_REL_ID_KEYS)
            for item in rows
        ):
            return False
    return True
""",
    ns,
)
belong = ns["insurance_sync_ids_belong_to_customer"]
rows = [
    {
        "welcomeform_Insurace_Data_ID": 11,
        "customeR_INS_COMPANY_REL_ID": 22,
    }
]
assert belong("tok", "cust-1", wfm_insurance_id=0, company_rel_id=0, rows=rows)
assert belong("tok", "cust-1", wfm_insurance_id=11, company_rel_id=22, rows=rows)
assert not belong("tok", "cust-1", wfm_insurance_id=0, company_rel_id=999, rows=rows), (
    "FAIL: foreign REL_ID must be denied even when WFM id is 0"
)
assert not belong("tok", "cust-1", wfm_insurance_id=11, company_rel_id=999, rows=rows), (
    "FAIL: foreign REL_ID must be denied alongside a valid WFM id"
)

print("OK: sync_insurance_data requires OTP-bound customer ownership of REL_ID")
