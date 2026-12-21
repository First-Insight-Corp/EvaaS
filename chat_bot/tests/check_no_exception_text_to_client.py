"""Fails if mark_session_complete / upload_card put str(e) in client responses."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

fail = False


def _fn_body(name: str) -> str:
    m = re.search(rf"^def {name}\(.*?\n(?=^def |\Z)", views, re.M | re.S)
    assert m, f"missing {name}"
    return "\n".join(
        ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
    )


def _client_returns(body: str) -> list[str]:
    """Lines that return JSON/dicts to callers (not log-only)."""
    out = []
    for ln in body.splitlines():
        s = ln.strip()
        if s.startswith("return ") and (
            "JsonResponse" in s or s.startswith("return {") or 'return {"' in s
        ):
            out.append(s)
    return out


for name in (
    "mark_session_complete",
    "mark_session_complete_endpoint",
    "upload_card",
):
    body = _fn_body(name)
    for ln in _client_returns(body):
        if "str(e)" in ln or "{e}" in ln or "{str(e)}" in ln:
            print(f"FAIL: {name} client return embeds exception text: {ln}")
            fail = True
    else:
        print(f"OK: {name} client returns omit exception text")

msc = _fn_body("mark_session_complete")
assert "Failed to mark session complete." in msc
assert re.search(
    r'return\s+\{\s*["\']error["\']\s*:\s*str\(e\)\s*\}', msc
) is None, "FAIL: mark_session_complete still returns str(e)"

ep = _fn_body("mark_session_complete_endpoint")
assert re.search(r'JsonResponse\([^)]*str\(e\)', ep) is None
assert 'result.get("error")' in ep or "result.get('error')" in ep
assert "Failed to mark session complete." in ep
print("OK: mark_session_complete_endpoint opaque on upstream error")

uc = _fn_body("upload_card")
assert "Card extraction failed." in uc
assert "Request failed:" not in uc
assert "unexpected error occurred:" not in uc.lower()
assert "extract_info" not in "".join(_client_returns(uc))
print("OK: upload_card returns opaque extraction errors")

if fail:
    raise SystemExit(1)
print("OK: session-complete and upload_card do not leak backend hosts via str(e)")
