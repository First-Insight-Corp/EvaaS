"""Fails if homeSessionApi restores sessionMessagesList after OTP expiry."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

m = re.search(
    r"^def homeSessionApi\(.*?\n(?=^def |\Z)",
    views,
    re.M | re.S,
)
assert m, "missing homeSessionApi"
body = "\n".join(
    ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
)

fail = False
for needle in (
    "get_verified_identity",
    "ensure_visitor_phi_scope",
    "sessionMessagesList",
):
    if needle not in body:
        print(f"FAIL: homeSessionApi missing {needle}")
        fail = True
    else:
        print(f"OK: uses {needle}")

# Must not dump transcript solely because issessionMessagesPresent is true.
if re.search(
    r"if\s+issessionMessagesPresent\s*:\s*\n\s*json_str\s*=\s*json\.dumps\(sessionMessagesList\)",
    body,
):
    print("FAIL: still returns sessionMessagesList whenever backend flag is set")
    fail = True
else:
    print("OK: transcript restore is not flag-only")

if "otp_owns_transcript" not in body and "get_verified_identity" not in body:
    print("FAIL: no OTP ownership check before returning transcript")
    fail = True

# Structural: null out transcript when OTP missing.
if "json_str = None" not in body:
    print("FAIL: never clears sessionMessagesList when OTP absent")
    fail = True
else:
    print("OK: can return null transcript")

if fail:
    raise SystemExit(1)
print("OK: homeSessionApi ties sessionMessagesList to OTP identity lifetime")
