"""Fails if chatbot templates still broadcast JWTs via postMessage to '*'."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

for rel in ("templates/dev.html", "templates/dev_7_oct.html"):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    # Active (non-comment) lines must not post tokens or use target '*" for access_token.
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if stripped.startswith("//") or stripped.startswith("<!--"):
            continue
        if "postMessage" not in line:
            continue
        if re.search(r"token\s*:\s*data\.token", line) or re.search(
            r"token\s*:\s*[^,}]+", line
        ):
            if "access_token" in line or "token:" in line:
                print(f"FAIL: {rel}:{i} still posts a token via postMessage")
                FAIL = True
        if "access_token" in line and re.search(r"""postMessage\([^)]+['"]\*['"]""", line):
            print(f"FAIL: {rel}:{i} still postMessages access_token to '*'")
            FAIL = True

settings = (ROOT / "healthcare_chatbot" / "settings.py").read_text(
    encoding="utf-8", errors="replace"
)
# Active assignment only.
active = "\n".join(
    line for line in settings.splitlines() if not line.lstrip().startswith("#")
)
if re.search(r"""X_FRAME_OPTIONS\s*=\s*['"]ALLOWALL['"]""", active):
    print("FAIL: X_FRAME_OPTIONS still ALLOWALL")
    FAIL = True
if "FrameAncestorsMiddleware" not in active:
    print("FAIL: FrameAncestorsMiddleware not enabled")
    FAIL = True
if "CHATBOT_FRAME_ANCESTORS" not in active:
    print("FAIL: CHATBOT_FRAME_ANCESTORS missing")
    FAIL = True

if not FAIL:
    print("OK: JWT not posted to parent '*'; framing restricted")
raise SystemExit(1 if FAIL else 0)
