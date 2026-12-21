"""Fails if home_practice can render an arbitrary backend defaultTheme."""
from pathlib import Path
import re
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
views_src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

assert "ALLOWED_CHATBOT_THEMES" in views_src
assert "resolve_chatbot_theme" in views_src
assert "dev.html" in views_src and "dev_7_oct.html" in views_src

# Load only the theme resolver without importing Django views.
ns: dict = {"frozenset": frozenset}
# Extract the allow-list + resolver from views.py.
chunk = views_src[
    views_src.find("ALLOWED_CHATBOT_THEMES") : views_src.find(
        "def authenticate_practice"
    )
]
exec(chunk, ns)
resolve = ns["resolve_chatbot_theme"]
allowed = ns["ALLOWED_CHATBOT_THEMES"]

assert resolve("dev.html") == "dev.html"
assert resolve("dev_7_oct.html") == "dev_7_oct.html"
assert resolve("evil.html") == "dev.html"
assert resolve("../evil.html") == "dev.html"
assert resolve("templates/dev.html") == "dev.html"
assert resolve("") == "dev.html"
assert resolve(None) == "dev.html"
assert "home.html" not in allowed

hp = re.search(r"^def home_practice\(.*?\n(?=^def |\Z)", views_src, re.M | re.S)
assert hp
body = "\n".join(
    ln for ln in hp.group(0).splitlines() if not ln.lstrip().startswith("#")
)
assert "resolve_chatbot_theme(file_name)" in body
assert re.search(r'return render\(request,\s*f?"\{file_name\}"', body)

print("OK: chatbot theme allow-list rejects unknown defaultTheme values")
