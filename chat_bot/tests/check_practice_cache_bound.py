"""Fails if shared landing credential cache can grow from attacker path segments."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

# Import helpers from views without loading the full Django app stack.
import importlib.util

spec = importlib.util.spec_from_file_location(
    "views_cache_helpers",
    ROOT / "views.py",
)
# Avoid executing views.py (heavy imports). Assert on source instead + local copy of logic.

src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
fn = src[src.find("def get_auth_maximEyes_credentials") : src.find("def get_auth_maximEyes_credentials") + 3500]
assert "_safe_path_segment" in src
assert "_bounded_practice_cache" in src
assert "MAX_PRACTICES_DICTIONARY_ENTRIES" in src
assert "replace_all=bootstrap" in fn
assert re.search(r"_PATH_SEGMENT_RE\s*=\s*re\.compile", src)

# Behavioral check of the cache helper via exec of the small pure functions.
ns: dict = {}
exec(
    "import re\n"
    + src[
        src.find("_PATH_SEGMENT_RE") : src.find("def get_auth_maximEyes_credentials")
    ],
    ns,
)
safe = ns["_safe_path_segment"]
bounded = ns["_bounded_practice_cache"]
MAX = ns["MAX_PRACTICES_DICTIONARY_ENTRIES"]

try:
    safe("../etc", name="practice")
    raise SystemExit("FAIL: path traversal segment accepted")
except ValueError:
    pass
try:
    safe("a" * 65, name="practice")
    raise SystemExit("FAIL: oversized segment accepted")
except ValueError:
    pass
assert safe("maxtraining2", name="practice") == "maxtraining2"

# Bootstrap: attacker-chosen labels must not accumulate.
d = {}
for i in range(50):
    d = bounded(d, f"evil{i}", {"v": i}, replace_all=True)
assert list(d.keys()) == ["evil49"], f"FAIL: bootstrap cache grew: {d.keys()}"

# Visitor: hard cap.
d = {}
for i in range(MAX + 10):
    d = bounded(d, f"p{i}", {"v": i}, replace_all=False)
assert len(d) <= MAX, f"FAIL: visitor cache size {len(d)} > {MAX}"
assert f"p{MAX + 9}" in d
print("OK: practice credential cache validates segments and bounds size")
