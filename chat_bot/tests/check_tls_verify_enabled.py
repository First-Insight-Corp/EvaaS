"""Fails if the RAG agent still disables TLS verification."""
from pathlib import Path
import re

src = (Path(__file__).resolve().parents[1] / "agent" / "rag_agent.py").read_text(
    encoding="utf-8", errors="replace"
)
# Strip comments so advisory notes about verify=False do not fail the check.
code = "\n".join(
    line for line in src.splitlines() if not line.lstrip().startswith("#")
)
if re.search(r"verify\s*=\s*False", code):
    raise SystemExit("FAIL: rag_agent.py still disables TLS verification")
if "http_client=httpx.Client" in code:
    raise SystemExit("FAIL: custom httpx client still overrides TLS defaults")
print("OK: rag_agent.py does not disable TLS verification")
