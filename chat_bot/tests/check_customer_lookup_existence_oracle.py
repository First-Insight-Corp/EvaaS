"""Fails if contact-mismatch lookup bodies remain distinguishable from new-patient."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

for fn_name in (
    "get_customer_id_from_details",
    "get_customer_id_from_details_for_evaas",
):
    m = re.search(
        rf"^def {fn_name}\(.*?\n(?=^def |\Z)",
        views,
        re.M | re.S,
    )
    assert m, f"missing {fn_name}"
    body = "\n".join(
        ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
    )
    assert (
        "sanitize_customer_lookup_response" in body
        or "customer_lookup_contact_mismatch" in body
    ), f"FAIL: {fn_name} does not collapse contact-mismatch oracle"
    # Must not return a dedicated matched:false body to clients.
    assert not re.search(
        r"""JsonResponse\(\s*\{\s*["']matched["']\s*:\s*False""",
        body,
    ), f"FAIL: {fn_name} still returns matched:false"
    print(f"OK: {fn_name} collapses contact-mismatch responses")

sys.path.insert(0, str(ROOT.parents[0]))
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_get = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_delete = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_hset_cas_identity = lambda *a, **k: False  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper import verified_patient as vp  # noqa: E402

mismatch = {"matched": False, "customerId": "99", "patientNumber": "P1", "isNewPatient": False}
safe, allow = vp.sanitize_customer_lookup_response(mismatch)
assert allow is False
assert safe == vp.new_patient_lookup_response()
assert "matched" not in safe
assert safe.get("isNewPatient") is True
assert safe.get("patientNumber") is None

ok = {
    "matched": True,
    "customerId": "42",
    "patientNumber": "P2",
    "isNewPatient": False,
}
safe_ok, allow_ok = vp.sanitize_customer_lookup_response(ok)
assert allow_ok is True
assert "matched" not in safe_ok
assert safe_ok.get("customerId") == "42"
assert safe_ok.get("patientNumber") == "P2"

newish = {"customerId": "0", "patientNumber": None, "isNewPatient": True}
safe_new, allow_new = vp.sanitize_customer_lookup_response(newish)
assert allow_new is True
assert "matched" not in safe_new
# No-record / new-customer pass-through must stay distinct from a matched:false
# *key* — but after sanitize, mismatch equals new_patient_lookup_response().
assert vp.sanitize_customer_lookup_response({"matched": False})[0] == (
    vp.new_patient_lookup_response()
)

assert vp.customer_lookup_contact_mismatch({"matched": "false"})
assert not vp.customer_lookup_contact_mismatch({"isNewPatient": True})

print(
    "OK: matched:false customer lookup is indistinguishable from new-patient; "
    "no dedicated mismatch body"
)
