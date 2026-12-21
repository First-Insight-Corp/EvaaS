"""Fails if chatbot LLM paths still init Langtrace (PHI prompt export)."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
llm = (ROOT / "Helper" / "llm_interface.py").read_text(encoding="utf-8", errors="replace")
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

# Only enforce on live (non-comment) lines.
active_llm = "\n".join(
    line for line in llm.splitlines() if not line.lstrip().startswith("#")
)
active_views = "\n".join(
    line for line in views.splitlines() if not line.lstrip().startswith("#")
)

assert "langtrace.init" not in active_llm, (
    "FAIL: llm_interface still calls langtrace.init (PHI prompts would export)"
)
assert "langtrace_python_sdk" not in active_llm, (
    "FAIL: llm_interface still imports Langtrace SDK at module load"
)
assert "LANGTRACE_API_KEY" not in active_llm, (
    "FAIL: llm_interface still wires LANGTRACE_API_KEY into telemetry"
)
assert "langtrace.init" not in active_views, (
    "FAIL: views.py still initializes Langtrace"
)

# Decorators on PHI chat helpers must be local no-ops, not SDK spans.
assert "def with_langtrace_root_span" in active_llm
assert "from langtrace_python_sdk.utils.with_root_span import" not in active_llm
# No-op must return the function unchanged (not wrap with a span).
noop = active_llm[
    active_llm.find("def with_langtrace_root_span") : active_llm.find(
        "def with_langtrace_root_span"
    )
    + 400
]
assert re.search(r"return fn\b", noop), (
    "FAIL: with_langtrace_root_span must be a no-op that returns fn"
)

print("OK: chatbot LLM paths do not export prompts/completions via Langtrace")
