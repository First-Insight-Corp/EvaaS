"""Fails if homeSessionApi still races visitor ids through a shared Redis slot."""
from pathlib import Path
import re

src = (
    Path(__file__).resolve().parents[1] / "views.py"
).read_text(encoding="utf-8", errors="replace")
fn = src[src.find("def homeSessionApi") : src.find("def homeSessionApi") + 4500]

assert "session_id = visitor_id" in fn
assert "is_page_bootstrap_session" in fn
assert 'default_id=""' in fn or "default_id=''" in fn
# Must not write then read a bot-wide session_id_<website_id> slot.
assert "redis_set(session_id_key" not in fn
assert "redis_get(session_id_key" not in fn
assert not re.search(
    r"session_id\s*=\s*redis_get\(\s*session_id_key",
    fn,
)
print("OK: homeSessionApi binds session_id to JWT visitor_id")
