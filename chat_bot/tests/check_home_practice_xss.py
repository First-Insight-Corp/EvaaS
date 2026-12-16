"""home_practice must not reflect the URL bot id into HTML (shared-widget XSS)."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
active = "\n".join(
    line for line in views.splitlines() if not line.lstrip().startswith("#")
)

assert "_practice_unavailable_response" in active
assert "_is_safe_bot_path_id" in active

# No live reflection of the path segment into an HTML HttpResponse body.
assert "The Practice {id}" not in active, "FAIL: still interpolates id into Practice unavailable HTML"
assert not re.search(
    r'HttpResponse\(\s*f["\'].*\{id\}',
    active,
), "FAIL: HttpResponse still embeds {id}"

hp = active[active.find("def home_practice(") : active.find("def home_practice(") + 2500]
assert "_is_safe_bot_path_id(id)" in hp
assert "_practice_unavailable_response()" in hp

# Live unavailable branches must use the static helper (not f-strings with id).
hp_fn = active[
    active.find("\ndef home_practice(") : active.find("\ndef homeSessionApi(")
]
assert hp_fn.count("_practice_unavailable_response()") >= 2
assert "The Practice {id}" not in hp_fn

hs = active[active.find("def homeSessionApi(") : active.find("def homeSessionApi(") + 9000]
# homeSessionApi uses builtin id today; still must not emit HTML with path input.
assert 'HttpResponse(f"The Practice {id}' not in hs
assert '"The practice is not available."' in hs

print("OK: home_practice does not reflect untrusted bot id into HTML")
