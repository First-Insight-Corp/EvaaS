"""Fails if credential cache ignores bot_id ownership on hit."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
start = src.find("def get_auth_maximEyes_credentials")
assert start != -1
chunk = src[start : start + 3500]
checks = [
    "PRACTICES_BOT_BINDINGS_KEY" in src or "practices_bot_bindings" in chunk,
    "bot_id not in practices_dictionary" in chunk
    or "cache_miss = bot_id not in" in chunk,
    "binding_stale" in chunk or "bot_bindings.get(practice) != bot_id" in chunk,
    "CRED:" not in chunk,
    "DICT BEFORE" not in chunk,
    # Must not store a full vendor-list copy under the practice label.
    "_bounded_practice_cache(\n                    practices_dictionary,\n                    practice,"
    not in chunk.replace("\r\n", "\n"),
]
if not all(checks):
    raise SystemExit(f"FAIL: get_auth_maximEyes_credentials still unsafe: {checks}")
assert "_vendor_list_for_practice" in src
print("OK: credential cache stores by bot_id; practice labels are thin aliases")
