"""Fails if vendor-credential cache can grow from attacker-chosen practice labels."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
fn = src[
    src.find("def get_auth_maximEyes_credentials") : src.find(
        "def get_auth_maximEyes_credentials"
    )
    + 4500
]
assert "_safe_path_segment" in src
assert "_bounded_practice_cache" in src
assert "_vendor_list_for_practice" in src
assert "MAX_PRACTICES_DICTIONARY_ENTRIES" in src
assert "replace_all=bootstrap" in fn
assert re.search(r"_PATH_SEGMENT_RE\s*=\s*re\.compile", src)

# Credentials must be stored under bot_id — not duplicated per practice label.
assert re.search(
    r"_bounded_practice_cache\(\s*practices_dictionary,\s*\n?\s*bot_id,",
    fn,
), "FAIL: practices_dictionary still keyed by practice label"
assert "bot_id not in practices_dictionary" in fn or "cache_miss = bot_id not in" in fn
# Practice label only updates the thin binding map.
assert "MAX_PRACTICE_BOT_BINDINGS" in src
assert "practices_bot_bindings" in fn or "PRACTICES_BOT_BINDINGS_KEY" in fn

# Behavioral check of the cache helper via exec of the small pure functions.
ns: dict = {"re": re}
chunk = src[
    src.find("_PATH_SEGMENT_RE") : src.find("def get_auth_maximEyes_credentials")
]
# Stub redis helpers used by _vendor_list_for_practice.
chunk = (
    "def redis_get(session_id, key, default=None):\n"
    "    return _REDIS.get((session_id, key), default)\n"
    "_REDIS = {}\n"
    + chunk
)
exec(chunk, ns)
safe = ns["_safe_path_segment"]
bounded = ns["_bounded_practice_cache"]
MAX = ns["MAX_PRACTICES_DICTIONARY_ENTRIES"]
resolve = ns["_vendor_list_for_practice"]
BIND_KEY = ns["PRACTICES_BOT_BINDINGS_KEY"]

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

# Bootstrap: attacker-chosen labels must not accumulate credential copies.
d = {}
for i in range(50):
    d = bounded(d, f"bot{i}", [{"vendorName": "WelcomeformAPI", "n": i}], replace_all=True)
assert list(d.keys()) == ["bot49"], f"FAIL: bootstrap cache grew: {d.keys()}"

# Visitor: hard cap on bot_id credential entries.
d = {}
for i in range(MAX + 10):
    d = bounded(d, f"bot{i}", [{"v": i}], replace_all=False)
assert len(d) <= MAX, f"FAIL: visitor cache size {len(d)} > {MAX}"
assert f"bot{MAX + 9}" in d

# Many practice labels for one bot_id must not duplicate the vendor list.
sid = "visitor-flood"
creds = [{"vendorName": "WelcomeformAPI", "accountId": "acct"}]
ns["_REDIS"][(sid, "practices_dictionary")] = {"realbot": creds}
ns["_REDIS"][(sid, BIND_KEY)] = {}
# Simulate N labels pointing at the same bot — dictionary stays one entry.
bindings = {}
for i in range(100):
    bindings = bounded(
        bindings,
        f"label{i}",
        "realbot",
        replace_all=False,
        max_entries=ns["MAX_PRACTICE_BOT_BINDINGS"],
    )
ns["_REDIS"][(sid, BIND_KEY)] = bindings
assert len(ns["_REDIS"][(sid, "practices_dictionary")]) == 1
assert resolve(sid, "label99") == creds
assert resolve(sid, "label0") in (creds, None)  # may have been evicted from bindings
# Credential payload never grows with label count.
assert len(ns["_REDIS"][(sid, "practices_dictionary")]["realbot"]) == 1

print("OK: practice credential cache keys by bot_id; labels are thin bounded aliases")
