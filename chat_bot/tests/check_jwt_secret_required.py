"""Fails if settings silently default JWT/Django secrets to empty or insecure values."""
from pathlib import Path
import re

src = (Path(__file__).resolve().parents[2] / "healthcare_chatbot" / "settings.py").read_text(
    encoding="utf-8", errors="replace"
)
code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))

if re.search(r'os\.getenv\(\s*["\']JWT_SECRET_KEY["\']\s*,\s*["\']["\']\s*\)', code):
    raise SystemExit("FAIL: JWT_SECRET_KEY still defaults to empty string")
if "django-insecure-dev-only" in code:
    raise SystemExit("FAIL: DJANGO_SECRET_KEY still defaults to django-insecure-dev-only")
if "_require_secret" not in code:
    raise SystemExit("FAIL: _require_secret helper missing")
if 'JWT_SECRET_KEY = _require_secret("JWT_SECRET_KEY")' not in code:
    raise SystemExit("FAIL: JWT_SECRET_KEY is not required via _require_secret")
if 'SECRET_KEY = _require_secret("DJANGO_SECRET_KEY")' not in code:
    raise SystemExit("FAIL: DJANGO_SECRET_KEY is not required via _require_secret")
print("OK: JWT and Django secrets are required at startup")
