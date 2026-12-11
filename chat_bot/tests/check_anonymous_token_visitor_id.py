"""Fails if AnonymousTokenView still copies a caller-supplied session_id."""
from pathlib import Path

views = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
marker = "class AnonymousTokenView"
start = views.find(marker)
assert start != -1, "AnonymousTokenView not found"
chunk = views[start : start + 900]
bad = 'request.GET.get("session_id")' in chunk or "request.GET.get('session_id')" in chunk
if bad:
    raise SystemExit("FAIL: AnonymousTokenView still reads session_id from the query string")
if "uuid.uuid4()" not in chunk:
    raise SystemExit("FAIL: AnonymousTokenView does not mint visitor_id with uuid.uuid4()")
print("OK: AnonymousTokenView mints visitor_id server-side")
