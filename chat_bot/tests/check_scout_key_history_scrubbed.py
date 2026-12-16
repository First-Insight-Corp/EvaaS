"""Fails if a hard-coded SCOUT_KEY literal is still reachable in git history."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_LIT = re.compile(r"""SCOUT_KEY\s*=\s*["'][^"']+["']""", re.I)

settings = (ROOT / "healthcare_chatbot" / "settings.py").read_text(
    encoding="utf-8", errors="replace"
)
active = "\n".join(
    ln for ln in settings.splitlines() if not ln.lstrip().startswith("#")
)
assert 'os.getenv("SCOUT_KEY")' in settings or "os.getenv('SCOUT_KEY')" in settings
assert not _LIT.search(active), "FAIL: settings.py still has a SCOUT_KEY string literal"

# Pick sample commits that historically touched settings / Scout (bounded scan).
sample = subprocess.check_output(
    ["git", "rev-list", "--all", "--", "healthcare_chatbot/settings.py"],
    cwd=ROOT,
    text=True,
).split()
# Also include a few random tips from each ref.
tips = subprocess.check_output(
    ["git", "rev-list", "--all", "--max-count=30"],
    cwd=ROOT,
    text=True,
).split()
commits = list(dict.fromkeys(sample + tips))

literal_hits = 0
checked = 0
for commit in commits:
    checked += 1
    blob = subprocess.run(
        ["git", "show", f"{commit}:healthcare_chatbot/settings.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if blob.returncode != 0:
        continue
    for line in blob.stdout.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if _LIT.search(line):
            literal_hits += 1
            break

assert literal_hits == 0, (
    f"FAIL: {literal_hits} commit(s) still contain a SCOUT_KEY string literal "
    f"(checked {checked})"
)
print(f"OK: SCOUT_KEY literals scrubbed ({checked} commits checked); HEAD uses env")
