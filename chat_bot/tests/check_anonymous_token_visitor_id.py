"""Fails if AnonymousTokenView still copies a caller-supplied session_id or is unthrottled."""
from pathlib import Path

views = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
marker = "class AnonymousTokenView"
start = views.find(marker)
assert start != -1, "AnonymousTokenView not found"
chunk = views[start : start + 1600]
bad = 'request.GET.get("session_id")' in chunk or "request.GET.get('session_id')" in chunk
if bad:
    raise SystemExit("FAIL: AnonymousTokenView still reads session_id from the query string")
if "uuid.uuid4()" not in chunk:
    raise SystemExit("FAIL: AnonymousTokenView does not mint visitor_id with uuid.uuid4()")
if "anonymous_token_rate_limited" not in chunk or "429" not in chunk:
    raise SystemExit("FAIL: AnonymousTokenView is not IP-throttled")
print("OK: AnonymousTokenView mints visitor_id server-side and is IP-throttled")
