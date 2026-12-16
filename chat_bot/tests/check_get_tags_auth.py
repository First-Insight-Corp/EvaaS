"""Fails if getAItags / get_tags_cs is still an unauthenticated OpenAI sink."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
start = views.find("def get_tags_cs")
assert start != -1, "get_tags_cs not found"
pre = views[max(0, start - 300) : start]
body = views[start : start + 2000]
assert "@csrf_exempt" not in pre, "FAIL: get_tags_cs is still csrf_exempt"
assert "IsAuthenticated" in pre
assert "@api_view" in pre
assert "tagging_rate_limited" in body
assert "truncate_tag_conversation" in body
assert "get_visitor_id_from_request" in body
assert "429" in body

limits = (ROOT / "Helper" / "chat_limits.py").read_text(encoding="utf-8", errors="replace")
assert "def tagging_rate_limited" in limits
assert "MAX_TAG_CONVERSATION_CHARS" in limits
print("OK: get_tags_cs requires auth, size cap, and rate limit")
