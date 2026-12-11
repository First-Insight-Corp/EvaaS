"""Fails if Welcomeform vendor credentials are hardcoded in live source.

Previously leaked secret values are matched by SHA-256 digest only — never store
plaintext passwords/IDs in this file.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

# Digests of credentials that were once committed; plaintext intentionally omitted.
_FORBIDDEN_DIGESTS = frozenset(
    {
        "2b217fd26f0506d7cfe87e08483838fe8bf130ce6b3a987d94adfd3d043454a5",
        "f7f82ecaa46e28b197fef118dfb3d50b74df506663960f61aee669543b1779cf",
        "3e1b02b082bf66013c3ecf074a53040f3867237254909a4c386bee5344f509c0",
    }
)

_STRING_LIT = re.compile(r"""['"]([^'"]{6,})['"]""")


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _active_code(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


for rel in (
    "chat_bot/tools/rag_tool.py",
    "chat_bot/Helper/utils_main.py",
    "chat_bot/config.py",
    "chat_bot/tests/check_no_hardcoded_vendor_creds.py",
):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    active = _active_code(text)

    for match in _STRING_LIT.finditer(active):
        if _digest(match.group(1)) in _FORBIDDEN_DIGESTS:
            print(f"FAIL: {rel} still contains a previously leaked credential literal")
            FAIL = True
            break

    if rel.endswith("rag_tool.py"):
        for name in (
            "WELCOMEFORM_VENDOR_PASSWORD",
            "WELCOMEFORM_VENDOR_ID",
            "WELCOMEFORM_ACCOUNT_ID",
        ):
            if name not in text:
                print(f"FAIL: {rel} does not reference {name}")
                FAIL = True

if not FAIL:
    print("OK: no hardcoded Welcomeform vendor credentials in live source")
raise SystemExit(1 if FAIL else 0)
