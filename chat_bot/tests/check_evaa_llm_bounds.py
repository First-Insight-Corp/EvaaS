"""Fails if EVAA-path gpt-4o calls stay unbounded (cost / worker hold)."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.chat_limits import (  # noqa: E402
    MAX_EVAA_OUTPUT_TOKENS,
    MAX_EVAA_CONTEXTUAL_QUERY_TOKENS,
    MAX_EVAA_FORMAT_ANSWER_TOKENS,
    MAX_EVAA_LLM_TIMEOUT_SECONDS,
    MAX_EVAA_LLM_MAX_RETRIES,
)

assert MAX_EVAA_OUTPUT_TOKENS <= 2048
assert MAX_EVAA_CONTEXTUAL_QUERY_TOKENS <= 512
assert MAX_EVAA_FORMAT_ANSWER_TOKENS <= 64
assert MAX_EVAA_LLM_TIMEOUT_SECONDS <= 60
assert MAX_EVAA_LLM_MAX_RETRIES <= 1

llm = (ROOT / "Helper" / "llm_interface.py").read_text(
    encoding="utf-8", errors="replace"
)


def _fn(name: str) -> str:
    m = re.search(rf"def {name}\(.*?\n(?=\n    def |\ndef |\Z)", llm, re.S)
    assert m, f"missing {name}"
    return "\n".join(
        ln for ln in m.group(0).splitlines() if not ln.lstrip().startswith("#")
    )


init_chunk = llm[
    llm.find("self.openaiclient = OpenAI") : llm.find("self.openaiclient = OpenAI") + 900
]
assert "timeout=" in init_chunk or "MAX_EVAA_LLM_TIMEOUT_SECONDS" in init_chunk
assert "max_retries=" in init_chunk or "MAX_EVAA_LLM_MAX_RETRIES" in init_chunk

for name, token_const in (
    ("get_contextual_query", "MAX_EVAA_CONTEXTUAL_QUERY_TOKENS"),
    ("format_answer_pinecone_using_llm", "MAX_EVAA_FORMAT_ANSWER_TOKENS"),
    ("get_response", "MAX_EVAA_OUTPUT_TOKENS"),
):
    body = _fn(name)
    assert "max_tokens=" in body, f"FAIL: {name} missing max_tokens"
    assert token_const in body, f"FAIL: {name} missing {token_const}"
    # Both Azure and OpenAI branches in these methods should be capped.
    creates = [ln for ln in body.splitlines() if "chat.completions.create" in ln]
    assert creates, f"FAIL: {name} has no completions.create"
    print(f"OK: {name} bounds completions ({token_const})")

print("OK: EVAA gpt-4o path has max_tokens, timeout, and retry caps")
