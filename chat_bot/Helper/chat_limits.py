"""Bounds for guest chat volume and LLM context size."""
from __future__ import annotations

from typing import Any, List

# Keep these tight: guest tokens are free and every turn replays history to gpt-4o.
MAX_CHAT_INPUT_CHARS = 2000
MAX_HISTORY_MESSAGES = 40  # including system rows
MAX_LLM_CONTEXT_MESSAGES = 24
MAX_CHAT_TURNS_PER_MINUTE = 8
CHAT_RATE_WINDOW_SECONDS = 60


def truncate_chat_input(text: str) -> str:
    if text is None:
        return ""
    text = str(text)
    if len(text) <= MAX_CHAT_INPUT_CHARS:
        return text
    return text[:MAX_CHAT_INPUT_CHARS]


def trim_history(history: List[Any], limit: int = MAX_HISTORY_MESSAGES) -> List[Any]:
    if not history:
        return []
    if len(history) <= limit:
        return history
    # Keep a leading system message when present, then the newest turns.
    head: List[Any] = []
    rest = history
    if isinstance(history[0], dict) and history[0].get("role") == "system":
        head = [history[0]]
        rest = history[1:]
    keep = limit - len(head)
    return head + rest[-keep:]


def llm_context(history: List[Any]) -> List[Any]:
    return trim_history(history, MAX_LLM_CONTEXT_MESSAGES)


def chat_rate_limited(session_id: str) -> bool:
    from django.core.cache import cache

    key = f"chat_rate:{session_id}"
    used = int(cache.get(key) or 0)
    if used >= MAX_CHAT_TURNS_PER_MINUTE:
        return True
    cache.set(key, used + 1, timeout=CHAT_RATE_WINDOW_SECONDS)
    return False
