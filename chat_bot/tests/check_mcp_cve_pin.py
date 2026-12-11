"""Fails if requirements still pin the CVE-2025-53365 mcp 1.9.4 release."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
bad = []
for name in ("requirements.txt", "requirements_latest.txt", "requirements_agent_stack.txt"):
    text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
    if "mcp==1.9.4" in text or "mcp==1.9." in text:
        bad.append(name)

if bad:
    raise SystemExit(f"FAIL: vulnerable mcp pin still present in {bad}")
print("OK: mcp pin is past CVE-2025-53365 (1.10.0+)")
