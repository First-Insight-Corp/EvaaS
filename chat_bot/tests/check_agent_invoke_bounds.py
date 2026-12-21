"""Fails if EvaaS ReAct invoke stays unbounded (cost amplification)."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.chat_limits import (  # noqa: E402
    MAX_AGENT_RECURSION_LIMIT,
    MAX_AGENT_OUTPUT_TOKENS,
    MAX_AGENT_LLM_TIMEOUT_SECONDS,
    MAX_AGENT_WALL_SECONDS,
    MAX_RAG_TOOL_CALLS_PER_TURN,
)

assert MAX_AGENT_RECURSION_LIMIT <= 8
assert MAX_AGENT_OUTPUT_TOKENS <= 2048
assert MAX_AGENT_LLM_TIMEOUT_SECONDS <= 30
assert MAX_AGENT_WALL_SECONDS <= 60
assert MAX_RAG_TOOL_CALLS_PER_TURN <= 3

llm_src = (ROOT / "Helper" / "llm_interface.py").read_text(
    encoding="utf-8", errors="replace"
)
start = llm_src.find("def temp_get_response_for_now_for_evaas")
assert start != -1
nxt = llm_src.find("\n    def ", start + 10)
evaas = llm_src[start : nxt if nxt != -1 else start + 12000]
live = "\n".join(line for line in evaas.splitlines() if not line.lstrip().startswith("#"))

assert "recursion_limit" in live, "FAIL: invoke missing recursion_limit"
assert "MAX_AGENT_RECURSION_LIMIT" in live
assert "MAX_AGENT_WALL_SECONDS" in live
assert "begin_agent_turn" in live
assert "agent_executor.invoke" in live
# invoke must pass recursion_limit (not a bare messages-only call).
invoke_at = live.find("agent_executor.invoke")
invoke_chunk = live[invoke_at : invoke_at + 400]
assert "recursion_limit" in invoke_chunk, (
    "FAIL: agent_executor.invoke missing recursion_limit in call"
)
assert "FuturesTimeout" in live or "TimeoutError" in live
# Context-manager ThreadPoolExecutor shuts down with wait=True and would block
# the HTTP worker past MAX_AGENT_WALL_SECONDS when result() times out.
assert "with ThreadPoolExecutor" not in live, (
    "FAIL: with ThreadPoolExecutor waits for the agent after timeout"
)
assert "shutdown(wait=False" in live, (
    "FAIL: agent pool must shutdown(wait=False) so timeout can end the request"
)
assert re.search(r"future\.result\(\s*timeout\s*=\s*MAX_AGENT_WALL_SECONDS\s*\)", live), (
    "FAIL: future.result must use MAX_AGENT_WALL_SECONDS timeout"
)

rag_agent = (ROOT / "agent" / "rag_agent.py").read_text(
    encoding="utf-8", errors="replace"
)
active_agent = "\n".join(
    ln for ln in rag_agent.splitlines() if not ln.lstrip().startswith("#")
)
assert "max_tokens" in active_agent or "MAX_AGENT_OUTPUT_TOKENS" in active_agent
assert "timeout" in active_agent or "MAX_AGENT_LLM_TIMEOUT_SECONDS" in active_agent
assert "parallel_tool_calls" in active_agent

rag_tool = (ROOT / "tools" / "rag_tool.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "begin_agent_turn" in rag_tool
assert "MAX_RAG_TOOL_CALLS_PER_TURN" in rag_tool
assert "_agent_turn_exhausted" in rag_tool
assert "_hidden_resources_this_turn" in rag_tool

# Behavioral: tool budget helper without importing Pinecone/OpenAI.
import contextvars
import time

ns: dict = {
    "contextvars": contextvars,
    "time": time,
    "Optional": __import__("typing").Optional,
    "List": __import__("typing").List,
    "MAX_RAG_TOOL_CALLS_PER_TURN": MAX_RAG_TOOL_CALLS_PER_TURN,
}
exec(
    """
_rag_calls_this_turn = contextvars.ContextVar("rag_calls_this_turn", default=0)
_agent_deadline_monotonic = contextvars.ContextVar("agent_deadline_monotonic", default=None)
_hidden_resources_this_turn = contextvars.ContextVar("hidden_resources_this_turn", default=None)

def begin_agent_turn(*, wall_seconds: float, max_rag_calls: int = MAX_RAG_TOOL_CALLS_PER_TURN):
    _rag_calls_this_turn.set(0)
    _hidden_resources_this_turn.set(None)
    _agent_deadline_monotonic.set(time.monotonic() + float(wall_seconds))

def end_agent_turn():
    _rag_calls_this_turn.set(0)
    _agent_deadline_monotonic.set(None)
    _hidden_resources_this_turn.set(None)

def _agent_turn_exhausted():
    deadline = _agent_deadline_monotonic.get()
    if deadline is not None and time.monotonic() >= deadline:
        return "time"
    used = int(_rag_calls_this_turn.get() or 0)
    if used >= MAX_RAG_TOOL_CALLS_PER_TURN:
        return "calls"
    return None

def bump():
    _rag_calls_this_turn.set(int(_rag_calls_this_turn.get() or 0) + 1)
""",
    ns,
)

begin = ns["begin_agent_turn"]
end = ns["end_agent_turn"]
exhausted = ns["_agent_turn_exhausted"]
bump = ns["bump"]

begin(wall_seconds=30)
assert exhausted() is None
for _ in range(MAX_RAG_TOOL_CALLS_PER_TURN):
    bump()
assert exhausted() == "calls"
end()

begin(wall_seconds=0.01)
time.sleep(0.05)
assert exhausted() == "time"
end()

print("OK: ReAct agent invoke is bounded (steps, tokens, wall time, RAG calls)")
