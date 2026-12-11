"""Fails if Welcomeform vendor passwords remain hardcoded in live source."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False
needles = (
    "REMOVED_WELCOMEFORM_SECRET",
    "REMOVED_WELCOMEFORM_SECRET",
    '"REMOVED_WELCOMEFORM_SECRET"',
)
for rel in (
    "chat_bot/tools/rag_tool.py",
    "chat_bot/Helper/utils_main.py",
    "chat_bot/config.py",
):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    # Ignore pure comment lines for the UUID/account, but password must never appear.
    active = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    for needle in needles:
        if needle in active:
            print(f"FAIL: {rel} still contains {needle!r}")
            FAIL = True
    if "WELCOMEFORM_VENDOR_PASSWORD" not in text and rel.endswith("rag_tool.py"):
        print(f"FAIL: {rel} does not read WELCOMEFORM_VENDOR_PASSWORD from env")
        FAIL = True

if not FAIL:
    print("OK: no hardcoded Welcomeform vendor credentials in live source")
raise SystemExit(1 if FAIL else 0)
