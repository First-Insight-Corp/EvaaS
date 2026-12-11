"""Fails if the RAG agent still disables TLS verification."""
from pathlib import Path

src = (Path(__file__).resolve().parents[1] / "agent" / "rag_agent.py").read_text(
    encoding="utf-8", errors="replace"
)
if "verify=False" in src or "verify = False" in src:
    raise SystemExit("FAIL: rag_agent.py still disables TLS verification")
print("OK: rag_agent.py does not disable TLS verification")
