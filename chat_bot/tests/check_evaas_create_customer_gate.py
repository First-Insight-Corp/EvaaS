"""Fails if EvaaS CreateOrGetCustomer is callable by anonymous guests."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
limits = (ROOT / "Helper" / "chat_limits.py").read_text(
    encoding="utf-8", errors="replace"
)

m = re.search(
    r"def get_customer_id_from_details_for_evaas\(.*?\n(?=\ndef |\Z)",
    views,
    re.S,
)
assert m, "missing get_customer_id_from_details_for_evaas"
body = "\n".join(
    line for line in m.group(0).splitlines() if not line.lstrip().startswith("#")
)

fail = False
for needle, label in (
    ("create_customer_rate_limited", "rate limit"),
    ("verify_parent_assertion", "parent assertion"),
    ("get_otp_bound_lookup_fields", "OTP bound fields"),
    ("Verified parent assertion or OTP identity required", "403 gate"),
    ("CB_CreateOrGetCustomer", "upstream create"),
):
    if needle not in body:
        print(f"FAIL: missing {label} ({needle})")
        fail = True
    else:
        print(f"OK: uses {label}")

# Gate must run before the upstream CreateOrGetCustomer POST.
gate_at = body.find("Verified parent assertion or OTP identity required")
post_at = body.find("requests.post")
if gate_at < 0 or post_at < 0 or gate_at > post_at:
    print("FAIL: identity gate is after or missing relative to requests.post")
    fail = True
else:
    print("OK: identity gate precedes CreateOrGetCustomer")

# Parent assertion must be verified against the request practice/bot.
if "practice=practice" not in body.replace(" ", "") or "bot_id=bot_id" not in body.replace(
    " ", ""
):
    print("FAIL: verify_parent_assertion not bound to practice/bot")
    fail = True
else:
    print("OK: parent assertion bound to practice/bot")
if "Parent assertion missing customer demographics" not in body:
    print("FAIL: parent path still allows unsigned-only demographics")
    fail = True
else:
    print("OK: parent path requires assertion demographics")

# Rate limit helper must exist.
if "def create_customer_rate_limited" not in limits:
    print("FAIL: missing create_customer_rate_limited")
    fail = True
else:
    print("OK: chat_limits exposes create_customer_rate_limited")

# Must not return the raw upstream body (existence/role oracle).
if "return JsonResponse(response_data)" in body or "return JsonResponse(upstream)" in body:
    print("FAIL: still returns full upstream CreateOrGetCustomer body")
    fail = True
else:
    print("OK: response is minimized (not full upstream body)")

if fail:
    raise SystemExit(1)
print("OK: EvaaS CreateOrGetCustomer requires identity + rate limit")
