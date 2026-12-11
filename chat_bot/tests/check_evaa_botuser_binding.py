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

hist = views[views.find("def get_user_chat_history") : views.find("def get_user_chat_history") + 1200]
if "get_bound_bot_user_guid" not in hist:
    raise SystemExit("FAIL: chat history does not require verified BotUserGuid")
print("OK: EVAA BotUserGuid requires parent-signed assertion")
