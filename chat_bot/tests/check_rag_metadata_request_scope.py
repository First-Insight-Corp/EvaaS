"""Fails if RAG UI metadata can leak across requests via a module global."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

rag_src = (ROOT / "tools" / "rag_tool.py").read_text(encoding="utf-8", errors="replace")
llm_src = (ROOT / "Helper" / "llm_interface.py").read_text(
    encoding="utf-8", errors="replace"
)

# Structural: no process-wide last_rag_metadata assignment.
active_rag = "\n".join(
    line for line in rag_src.splitlines() if not line.lstrip().startswith("#")
)
assert "last_rag_metadata: Optional[dict] = None" not in active_rag
assert "global last_rag_metadata" not in active_rag
assert "ContextVar" in active_rag
assert "def take_last_rag_metadata" in active_rag
assert "def clear_last_rag_metadata" in active_rag

start = llm_src.find("def temp_get_response_for_now_for_evaas")
assert start != -1
# Bound the method loosely: next top-level-ish def after a blank separator, or +8k chars.
nxt = llm_src.find("\n    def ", start + 10)
evaas = llm_src[start : nxt if nxt != -1 else start + 8000]
live = "\n".join(line for line in evaas.splitlines() if not line.lstrip().startswith("#"))
assert "clear_last_rag_metadata()" in live
assert "take_last_rag_metadata()" in live
stripped = (
    live.replace("take_last_rag_metadata()", "")
    .replace("clear_last_rag_metadata()", "")
    .replace("set_last_rag_metadata(", "")
)
assert "last_rag_metadata" not in stripped
assert live.find("clear_last_rag_metadata()") < live.find("agent_executor.invoke")
assert live.find("agent_executor.invoke") < live.find("take_last_rag_metadata()")

# Behavioral: ContextVar isolation across threads (simulates concurrent requests).
# Mirror the helpers without importing Pinecone.
import contextvars
from typing import Optional

ns: dict = {"contextvars": contextvars, "Optional": Optional}
exec(
    """
_last_rag_metadata = contextvars.ContextVar("last_rag_metadata", default=None)

def clear_last_rag_metadata():
    _last_rag_metadata.set(None)

def set_last_rag_metadata(metadata):
    _last_rag_metadata.set(metadata)

def get_last_rag_metadata():
    return _last_rag_metadata.get()

def take_last_rag_metadata():
    meta = _last_rag_metadata.get()
    _last_rag_metadata.set(None)
    return meta
""",
    ns,
)

clear_last_rag_metadata = ns["clear_last_rag_metadata"]
get_last_rag_metadata = ns["get_last_rag_metadata"]
set_last_rag_metadata = ns["set_last_rag_metadata"]
take_last_rag_metadata = ns["take_last_rag_metadata"]

errors: list[str] = []


def worker(label: str, barrier: threading.Barrier) -> None:
    clear_last_rag_metadata()
    set_last_rag_metadata({"PDF_Sources": [{"source": label}]})
    barrier.wait()
    got = take_last_rag_metadata()
    if not got or (got.get("PDF_Sources") or [{}])[0].get("source") != label:
        errors.append(f"{label} saw {got!r}")
    if get_last_rag_metadata() is not None:
        errors.append(f"{label} metadata not cleared after take")


barrier = threading.Barrier(2)
threads = [
    threading.Thread(target=worker, args=("tenant-a", barrier)),
    threading.Thread(target=worker, args=("tenant-b", barrier)),
]
for t in threads:
    t.start()
for t in threads:
    t.join()

clear_last_rag_metadata()
set_last_rag_metadata({"PDF_Sources": [{"source": "stale"}]})
clear_last_rag_metadata()
assert take_last_rag_metadata() is None, "FAIL: uncleared metadata returned when tool did not run"

if errors:
    raise SystemExit("FAIL: " + "; ".join(errors))
print("OK: RAG metadata is request-scoped (ContextVar) and cleared when unused")
