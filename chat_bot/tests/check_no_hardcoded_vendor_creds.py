"""Fails if Welcomeform vendor credentials or bearer tokens are hardcoded.

Previously leaked secret values are matched by SHA-256 digest only — never store
plaintext passwords/IDs/tokens in this file.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

# Digests of credentials that were once committed; plaintext intentionally omitted.
_FORBIDDEN_DIGESTS = frozenset(
    {
        # vendor / account literals previously in rag_tool / utils
        "REMOVED_CREDENTIAL_DIGEST",
        "REMOVED_CREDENTIAL_DIGEST",
        "REMOVED_CREDENTIAL_DIGEST",
        # practice-API bearer tokens previously in example_chroma.ipynb / AppointmentDA
        "REMOVED_CREDENTIAL_DIGEST",
        "REMOVED_CREDENTIAL_DIGEST",
        "REMOVED_CREDENTIAL_DIGEST",
        "REMOVED_CREDENTIAL_DIGEST",
    }
)

_STRING_LIT = re.compile(r"""['"]([^'"]{6,})['"]""")
# Long base64-ish bearer literals (Welcomeform practice tokens).
_BEARER_LIT = re.compile(r"""['\"][A-Za-z0-9+/]{80,}={0,2}['\"]""")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _active_code(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def _scan_text(rel: str, text: str, *, include_comments: bool = False) -> None:
    global FAIL
    body = text if include_comments else _active_code(text)
    for match in _STRING_LIT.finditer(body):
        if _digest(match.group(1)) in _FORBIDDEN_DIGESTS:
            print(f"FAIL: {rel} still contains a previously leaked credential literal")
            FAIL = True
            return
    for line in body.splitlines():
        if not _BEARER_LIT.search(line):
            continue
        if "getenv" in line or "os.environ" in line:
            continue
        # Skip digest string literals in this guard file itself.
        if rel.endswith("check_no_hardcoded_vendor_creds.py"):
            continue
        print(f"FAIL: {rel} still contains a hardcoded bearer-like token literal")
        FAIL = True
        return


for rel in (
    "chat_bot/tools/rag_tool.py",
    "chat_bot/Helper/utils_main.py",
    "chat_bot/config.py",
    "chat_bot/DataAccess/AppointmentDA.py",
    "chat_bot/tests/check_no_hardcoded_vendor_creds.py",
):
    path = ROOT / rel
    if not path.exists():
        print(f"FAIL: missing {rel}")
        FAIL = True
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    # Comments in AppointmentDA previously held live bearer tokens — scan them too.
    _scan_text(rel, text, include_comments=rel.endswith("AppointmentDA.py"))
    if rel.endswith("rag_tool.py"):
        for name in (
            "WELCOMEFORM_VENDOR_PASSWORD",
            "WELCOMEFORM_VENDOR_ID",
            "WELCOMEFORM_ACCOUNT_ID",
        ):
            if name not in text:
                print(f"FAIL: {rel} does not reference {name}")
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
    print("OK: no hardcoded Welcomeform vendor credentials or bearer tokens in live source")
raise SystemExit(1 if FAIL else 0)
