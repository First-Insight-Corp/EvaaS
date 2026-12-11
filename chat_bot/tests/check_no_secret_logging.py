"""Fails if views.py still logs credentials, JWTs, or full chat context."""
from pathlib import Path
import re

src = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
# Active (non-comment) lines only.
code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))

patterns = [
    (r"JWT token string", "JWT print in get_visitor_id_from_request"),
    (r"Token fetched successfully:\s*\{token\}", "bearer print in get_practice_token"),
    (r"PRACTICES DICT", "credential cache dump"),
    (r"CRED:\s*\{cred\}", "raw credential dump"),
    (r"context in get info", "full chat context log"),
    (r"Got our history here", "full history print"),
]
fail = False
for pat, label in patterns:
    if re.search(pat, code):
        print(f"FAIL: {label}")
        fail = True
    else:
        print(f"OK: no {label}")
raise SystemExit(1 if fail else 0)
