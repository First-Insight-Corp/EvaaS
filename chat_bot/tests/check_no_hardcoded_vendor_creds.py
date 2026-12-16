"""Fails if Welcomeform vendor credentials or bearer tokens are hardcoded.

Do not store digests of previously leaked secrets in this file: a weak shared
vendor password is offline-crackable from those digests. Structural checks only.

Removing secrets from HEAD is not enough — operators must rotate Welcomeform
vendor passwords and practice-API bearer tokens after any git exposure.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

# Long base64-ish bearer literals (Welcomeform practice tokens).
_BEARER_LIT = re.compile(r"""['\"][A-Za-z0-9+/]{80,}={0,2}['\"]""")
# Hardcoded Authenticate payload fields (must come from env / API lookup).
_HARDCODED_VENDOR_FIELD = re.compile(
    r"""["']vendor(?:Password|Id)["']\s*:\s*["'][^"']+["']"""
    r"""|["']accountId["']\s*:\s*["'][^"']+["']"""
    r"""|vendorPassword\s*=\s*["'][^"']+["']""",
    re.IGNORECASE,
)
# Scout APM agent key must come from env — never a string literal (incl. comments).
_SCOUT_KEY_LIT = re.compile(
    r"""SCOUT_KEY\s*=\s*["'][^"']+["']""",
    re.IGNORECASE,
)


def _active_code(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def _scan_text(rel: str, text: str, *, include_comments: bool = False) -> None:
    global FAIL
    body = text if include_comments else _active_code(text)
    if rel.endswith("check_no_hardcoded_vendor_creds.py"):
        return
    if _HARDCODED_VENDOR_FIELD.search(body):
        # Allow only getenv / match[...] indirection in rag_tool — not string literals.
        for line in body.splitlines():
            if not _HARDCODED_VENDOR_FIELD.search(line):
                continue
            if "getenv" in line or "match[" in line or "match.get" in line:
                continue
            print(f"FAIL: {rel} still hardcodes Welcomeform vendor/account fields")
            FAIL = True
            return
    for line in body.splitlines():
        if not _BEARER_LIT.search(line):
            continue
        if "getenv" in line or "os.environ" in line:
            continue
        print(f"FAIL: {rel} still contains a hardcoded bearer-like token literal")
        FAIL = True
        return
    if _SCOUT_KEY_LIT.search(body):
        for line in body.splitlines():
            if not _SCOUT_KEY_LIT.search(line):
                continue
            if "getenv" in line or "os.environ" in line:
                continue
            print(f"FAIL: {rel} still hardcodes SCOUT_KEY as a string literal")
            FAIL = True
            return


for rel in (
    "chat_bot/tools/rag_tool.py",
    "chat_bot/Helper/utils_main.py",
    "chat_bot/config.py",
    "chat_bot/DataAccess/AppointmentDA.py",
    "healthcare_chatbot/settings.py",
    "chat_bot/tests/check_no_hardcoded_vendor_creds.py",
):
    path = ROOT / rel
    if not path.exists():
        print(f"FAIL: missing {rel}")
        FAIL = True
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    # settings.py + AppointmentDA: scan comments too (leaked keys often left commented).
    _scan_text(
        rel,
        text,
        include_comments=rel.endswith(("AppointmentDA.py", "settings.py")),
    )
    if rel.endswith("rag_tool.py"):
        for name in (
            "WELCOMEFORM_VENDOR_PASSWORD",
            "WELCOMEFORM_VENDOR_ID",
            "WELCOMEFORM_ACCOUNT_ID",
        ):
            if name not in text:
                print(f"FAIL: {rel} does not reference {name}")
                FAIL = True
    if rel.endswith("config.py"):
        # Env defaults for these secrets must be empty.
        for name in (
            "WELCOMEFORM_VENDOR_PASSWORD",
            "WELCOMEFORM_VENDOR_ID",
            "WELCOMEFORM_ACCOUNT_ID",
        ):
            if re.search(
                rf'{name}\s*=\s*os\.getenv\(\s*["\']{name}["\']\s*,\s*["\'][^"\']+["\']',
                text,
            ):
                print(f"FAIL: {rel} sets a non-empty default for {name}")
                FAIL = True
    if rel.endswith("settings.py"):
        if "os.getenv(\"SCOUT_KEY\")" not in text and "os.getenv('SCOUT_KEY')" not in text:
            print(f"FAIL: {rel} does not load SCOUT_KEY from the environment")
            FAIL = True
        if re.search(r'SCOUT_KEY\s*=\s*["\'][^"\']+["\']', text):
            print(f"FAIL: {rel} still contains a SCOUT_KEY string literal")
            FAIL = True

nb_path = ROOT / "chat_bot/example_chroma.ipynb"
if nb_path.exists():
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    joined: list[str] = []
    for cell in nb.get("cells", []):
        src = cell.get("source", [])
        if isinstance(src, list):
            joined.extend(src)
        elif isinstance(src, str):
            joined.append(src)
    _scan_text("chat_bot/example_chroma.ipynb", "".join(joined), include_comments=True)

if not FAIL:
    print(
        "OK: no hardcoded Welcomeform credentials in live source "
        "(rotate any historically exposed secrets)"
    )
raise SystemExit(1 if FAIL else 0)
