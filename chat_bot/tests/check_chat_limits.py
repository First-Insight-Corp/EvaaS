"""Fails if chat cost/DoS guards regress."""
from chat_bot.Helper.chat_limits import (
    truncate_chat_input,
    trim_history,
    llm_context,
    MAX_CHAT_INPUT_CHARS,
    MAX_HISTORY_MESSAGES,
    MAX_LLM_CONTEXT_MESSAGES,
)

assert len(truncate_chat_input("x" * (MAX_CHAT_INPUT_CHARS + 50))) == MAX_CHAT_INPUT_CHARS
hist = [{"role": "system", "content": "sys"}] + [
    {"role": "user", "content": str(i)} for i in range(100)
]
trimmed = trim_history(hist)
assert len(trimmed) <= MAX_HISTORY_MESSAGES
assert trimmed[0]["role"] == "system"
assert len(llm_context(hist)) <= MAX_LLM_CONTEXT_MESSAGES

from pathlib import Path

views = (Path(__file__).resolve().parents[1] / "views.py").read_text(
    encoding="utf-8", errors="replace"
)
chunk = views[views.find("def chatbot_view") : views.find("def chatbot_view") + 1200]
assert "chat_rate_limited" in chunk
assert "truncate_chat_input" in chunk
print("OK: chatbot input/history/rate limits in place")
