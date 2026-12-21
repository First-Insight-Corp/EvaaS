"""Fails if BotUserGuid is still bound from client demographics alone."""
from pathlib import Path

views = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
start = views.find("def get_customer_id_from_details_for_evaas")
assert start != -1
end = views.find("\ndef log_error", start)
chunk = views[start:end]

# Must not bind API userGuid from demographics response anymore.
if 'redis_set(session_id, f"BotUserGuid_{session_id}", botUserGuid)' in chunk:
    raise SystemExit("FAIL: still binds BotUserGuid from CreateOrGetCustomer response")
if "bind_verified_bot_user" not in chunk or "verify_parent_assertion" not in chunk:
    raise SystemExit("FAIL: parent assertion binding missing")
# Anonymous guests must be refused before CreateOrGetCustomer.
if "Verified parent assertion or OTP identity required" not in chunk:
    raise SystemExit("FAIL: CreateOrGetCustomer missing identity gate")
if "create_customer_rate_limited" not in chunk:
    raise SystemExit("FAIL: CreateOrGetCustomer missing rate limit")
if "return JsonResponse(response_data)" in chunk or "return JsonResponse(upstream)" in chunk:
    raise SystemExit("FAIL: still returns full upstream CreateOrGetCustomer body")

hist = views[views.find("def get_user_chat_history") : views.find("def get_user_chat_history") + 1200]
if "get_bound_bot_user_guid" not in hist:
    raise SystemExit("FAIL: chat history does not require verified BotUserGuid")

pa = (Path(__file__).resolve().parents[1] / "Helper" / "parent_assertion.py").read_text(
    encoding="utf-8", errors="replace"
)
code = "\n".join(
    line for line in pa.splitlines() if not line.lstrip().startswith("#")
)
if "JWT_SECRET_KEY" in code:
    raise SystemExit("FAIL: parent assertion still falls back to JWT_SECRET_KEY")
if "EVAA_PARENT_ASSERTION_SECRET" not in code:
    raise SystemExit("FAIL: dedicated parent assertion secret missing")
if "BOT_USER_BINDING_MAX_AGE_SECONDS" not in code or "verified_at" not in code:
    raise SystemExit("FAIL: BotUserGuid binding missing absolute lifetime")
if "clear_verified_bot_user" not in code:
    raise SystemExit("FAIL: clear_verified_bot_user missing")
if "PARENT_ASSERTION_AUDIENCE" not in code or "jti" not in code:
    raise SystemExit("FAIL: parent assertion missing audience/jti binding")
if "practice=practice" not in chunk.replace(" ", "") and "practice=practice," not in chunk.replace(" ", ""):
    # verify_parent_assertion(..., practice=practice, bot_id=bot_id)
    if "practice=practice" not in chunk and "bot_id=bot_id" not in chunk:
        raise SystemExit("FAIL: CreateOrGetCustomer does not bind assertion to practice/bot")

print("OK: EVAA BotUserGuid requires parent-signed assertion")
