"""Fails if credential cache ignores bot_id ownership on hit."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
start = src.find("def get_auth_maximEyes_credentials")
assert start != -1
chunk = src[start : start + 1800]
checks = [
    "practices_bot_bindings" in chunk,
    "bot_mismatch" in chunk or "bot_bindings.get(practice) != bot_id" in chunk,
    "CRED:" not in chunk,
    "DICT BEFORE" not in chunk,
]
if not all(checks):
    raise SystemExit(f"FAIL: get_auth_maximEyes_credentials still unsafe: {checks}")
print("OK: credential cache binds practice→bot_id and avoids logging raw creds")
