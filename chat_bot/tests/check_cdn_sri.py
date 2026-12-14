"""Fails if chatbot CDN scripts lack pinned versions / integrity."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAIL = False

for rel in ("templates/dev.html", "templates/dev_7_oct.html"):
    text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    if "cdn.jsdelivr.net/npm/axios/dist/axios.min.js" in text:
        print(f"FAIL: axios is still unpinned in {rel}")
        FAIL = True
    elif "axios@1.7.9" not in text or "integrity=" not in text.split("axios@1.7.9", 1)[1][:200]:
        print(f"FAIL: axios@1.7.9 missing integrity in {rel}")
        FAIL = True
    else:
        print(f"OK: axios pinned with integrity in {rel}")

index = (ROOT / "templates/index.html").read_text(encoding="utf-8", errors="replace")
for needle in (
    'src="https://code.jquery.com/jquery-3.6.0.min.js"',
    'src="https://cdn.jsdelivr.net/npm/vue@2.6.14/dist/vue.js"',
    'src="https://cdn.jsdelivr.net/npm/vuetify@2.5.10/dist/vuetify.js"',
):
    idx = index.find(needle)
    if idx == -1:
        print(f"FAIL: missing tag {needle}")
        FAIL = True
        continue
    snippet = index[idx : idx + 220]
    if "integrity=" not in snippet or "crossorigin=" not in snippet:
        print(f"FAIL: no integrity/crossorigin near {needle}")
        FAIL = True
    else:
        print(f"OK: SRI present for {needle.split('/')[-1].rstrip('\"')}")

raise SystemExit(1 if FAIL else 0)
