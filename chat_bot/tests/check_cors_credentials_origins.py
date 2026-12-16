"""Credentialed CORS must not allow every origin (admin session exfiltration)."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
settings = (ROOT / "healthcare_chatbot" / "settings.py").read_text(
    encoding="utf-8", errors="replace"
)
active = "\n".join(
    line for line in settings.splitlines() if not line.lstrip().startswith("#")
)

assert "CORS_ALLOW_ALL_ORIGINS = True" not in active, (
    "FAIL: CORS_ALLOW_ALL_ORIGINS=True with credentials lets any site read admin"
)
assert "CORS_ALLOW_ALL_ORIGINS = False" in active
assert "CORS_ALLOW_CREDENTIALS = True" in active
assert "CORS_ALLOWED_ORIGINS" in active
assert "CORS_URLS_REGEX" in active
assert "admin" in active[active.find("CORS_URLS_REGEX") : active.find("CORS_URLS_REGEX") + 200]

# Must not re-enable the dangerous pair in live settings.
assert not re.search(
    r"CORS_ALLOW_ALL_ORIGINS\s*=\s*True",
    active,
)

print("OK: credentialed CORS uses an explicit origin allowlist; admin excluded")
