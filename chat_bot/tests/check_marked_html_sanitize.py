"""Fails if widget themes insert marked.parse() HTML without sanitizing."""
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
    live = _active(src)

    assert "function sanitizeBotHtml(" in live, f"FAIL: {rel} missing sanitizeBotHtml"
    assert "function renderBotMarkdown(" in live, f"FAIL: {rel} missing renderBotMarkdown"
    assert "renderer.html=function" in live.replace(" ", ""), (
        f"FAIL: {rel} must drop raw HTML blocks from markdown"
    )
    assert "safeMarkdownHref" in live, f"FAIL: {rel} missing safeMarkdownHref"

    # Unwrap must re-visit promoted children (pre-snapshot walk skips nested XSS).
    san = live[
        live.find("function sanitizeBotHtml") : live.find("function sanitizeBotHtml")
        + 2800
    ]
    assert "Array.prototype.slice.call(parent.childNodes" not in san, (
        f"FAIL: {rel} sanitizeBotHtml still snapshots children before unwrap"
    )
    assert "resume" in san and "child.firstChild||next" in san.replace(" ", ""), (
        f"FAIL: {rel} sanitizeBotHtml must resume walk at unwrapped children"
    )

    # Default send_message branch must not append raw marked.parse output.
    send_at = live.find("function send_message")
    assert send_at != -1, f"FAIL: {rel} missing send_message"
    send_chunk = live[send_at : send_at + 25000]
    assert "renderBotMarkdown(" in send_chunk, (
        f"FAIL: {rel} send_message must use renderBotMarkdown"
    )
    # Live marked.parse only allowed inside renderBotMarkdown helper.
    helper = live[
        live.find("function renderBotMarkdown") : live.find(
            "function renderBotMarkdown"
        )
        + 2500
    ]
    outside = live.replace(helper, "")
    outside_active = _active(outside)
    assert "marked.parse(" not in outside_active, (
        f"FAIL: {rel} still calls marked.parse outside renderBotMarkdown"
    )

print("OK: widget themes sanitize marked HTML before DOM insert")

# displayPreviousMessages (dev.html) must not insert raw marked output.
dev = (ROOT / "templates/dev.html").read_text(encoding="utf-8", errors="replace")
hist = dev[dev.find("function displayPreviousMessages") : dev.find("function displayPreviousMessages") + 3500]
hist_live = _active(hist)
assert "renderBotMarkdown" in hist_live or "renderMd" in hist_live, (
    "FAIL: displayPreviousMessages must sanitize bot history markdown"
)
assert re.search(r"marked\.parse\s*\(", hist_live) is None, (
    "FAIL: displayPreviousMessages still uses raw marked.parse"
)
print("OK: displayPreviousMessages sanitizes history markdown")
