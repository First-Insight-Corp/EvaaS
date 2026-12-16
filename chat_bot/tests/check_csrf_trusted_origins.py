"""Fails if CSRF_TRUSTED_ORIGINS inherits clinic embed/CORS allowlists."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
settings = (ROOT / "healthcare_chatbot" / "settings.py").read_text(
    encoding="utf-8", errors="replace"
)
active = "\n".join(
    line for line in settings.splitlines() if not line.lstrip().startswith("#")
)

assert "or list(CORS_ALLOWED_ORIGINS)" not in active, (
    "FAIL: CSRF_TRUSTED_ORIGINS must not fall back to CORS_ALLOWED_ORIGINS"
)

csrf_start = active.find("CSRF_TRUSTED_ORIGINS")
assert csrf_start != -1
csrf_block = active[csrf_start:]
csrf_block = csrf_block[: csrf_block.find("CORS_URLS_REGEX")]
assert "CORS_ALLOWED_ORIGINS" not in csrf_block, (
    "FAIL: CSRF_TRUSTED_ORIGINS block references CORS_ALLOWED_ORIGINS"
)
assert "CHATBOT_FRAME_ANCESTORS" not in csrf_block, (
    "FAIL: CSRF_TRUSTED_ORIGINS block references CHATBOT_FRAME_ANCESTORS"
)
assert re.search(
    r'CSRF_TRUSTED_ORIGINS\s*=\s*\[[^\]]*os\.getenv\(\s*"CSRF_TRUSTED_ORIGINS"',
    csrf_block,
    re.DOTALL,
), "FAIL: CSRF_TRUSTED_ORIGINS must come only from its own env var"

assert "CSRF_COOKIE_HTTPONLY = True" in active
assert 'CSRF_COOKIE_SAMESITE = "Lax"' in active or "CSRF_COOKIE_SAMESITE = 'Lax'" in active
assert 'CSRF_COOKIE_SAMESITE = "None"' not in active
assert "CSRF_COOKIE_SAMESITE = 'None'" not in active

print(
    "OK: CSRF_TRUSTED_ORIGINS is explicit-only; CSRF cookie is HttpOnly + Lax"
)
