"""Fails if openGlobalVideo still interpolates video URLs into innerHTML."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


def _active(text: str) -> str:
    return "\n".join(
        ln for ln in text.splitlines() if not ln.lstrip().startswith("//")
    )


for rel in ("templates/dev.html", "templates/dev_7_oct.html"):
    path = ROOT / rel
    assert path.is_file(), f"FAIL: missing {rel}"
    src = path.read_text(encoding="utf-8", errors="replace")
    start = src.find("function openGlobalVideo")
    assert start != -1, f"FAIL: {rel} missing openGlobalVideo"
    nxt = src.find("\n    function ", start + 10)
    fn = src[start : nxt if nxt != -1 else start + 8000]
    live = _active(fn)

    assert "createElement(\"iframe\")" in live.replace("'", '"') or (
        'createElement("iframe")' in live or "createElement('iframe')" in live
    ), f"FAIL: {rel} must build iframe via DOM"
    assert "iframe.src" in live or "iframe.src =" in live.replace(" ", ""), (
        f"FAIL: {rel} must set iframe.src as a property"
    )
    # No template-literal / string join of embedUrl into innerHTML.
    assert not re.search(r"innerHTML\s*=\s*[`'\"].*\$\{embedUrl\}", live), (
        f"FAIL: {rel} still interpolates embedUrl into innerHTML"
    )
    assert "src=\"${embedUrl}\"" not in live and "src='${embedUrl}'" not in live, (
        f"FAIL: {rel} still has src=${{embedUrl}} in markup string"
    )
    # Platform detection must use hostname, not includes() on the whole URL.
    assert "u.hostname" in live or "hostname" in live, (
        f"FAIL: {rel} must detect platform from URL hostname"
    )
    assert "_safeYoutubeId" in live and "_safeVimeoId" in live, (
        f"FAIL: {rel} must validate video id tokens"
    )
    # Reject substring platform sniffing on the raw link in the live function body.
    assert 'sanitizedLink.includes("vimeo.com")' not in live.replace("'", '"'), (
        f"FAIL: {rel} still substring-matches vimeo on the whole URL"
    )
    assert 'link.includes("vimeo.com")' not in live.replace("'", '"'), (
        f"FAIL: {rel} still substring-matches vimeo on the whole URL"
    )

print("OK: openGlobalVideo builds iframe safely without innerHTML URL injection")
