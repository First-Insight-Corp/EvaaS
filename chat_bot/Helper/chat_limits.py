"""Bounds for guest chat volume and LLM context size."""
from __future__ import annotations

from typing import Any, List, Optional

# Keep these tight: guest tokens are free and every turn replays history to gpt-4o.
MAX_CHAT_INPUT_CHARS = 2000
MAX_HISTORY_MESSAGES = 40  # including system rows
MAX_LLM_CONTEXT_MESSAGES = 24
MAX_CHAT_TURNS_PER_MINUTE = 8
# visitor_id is reminted by AnonymousTokenView — also cap by client IP.
MAX_CHAT_TURNS_PER_IP_PER_MINUTE = 20
CHAT_RATE_WINDOW_SECONDS = 60
MAX_ANON_TOKENS_PER_IP_PER_MINUTE = 10
ANON_TOKEN_RATE_WINDOW_SECONDS = 60
# getAItags / get_tags_cs — paid LLM calls; must not be anonymous or unbounded.
MAX_TAG_CONVERSATION_CHARS = 8000
MAX_TAG_REQUESTS_PER_MINUTE = 6
MAX_TAG_REQUESTS_PER_IP_PER_MINUTE = 12
TAG_RATE_WINDOW_SECONDS = 60
# Staff handoff triggers outbound contact — keep budgets tight even after OTP.
MAX_HANDOFF_PER_SESSION_PER_HOUR = 3
MAX_HANDOFF_PER_IP_PER_HOUR = 10
HANDOFF_RATE_WINDOW_SECONDS = 60 * 60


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


def client_ip_from_request(request) -> str:
    """Best-effort client IP for rate limits (X-Forwarded-For when present)."""
    forwarded = (getattr(request, "META", {}) or {}).get("HTTP_X_FORWARDED_FOR") or ""
    if forwarded:
        return forwarded.split(",")[0].strip() or "unknown"
    return ((getattr(request, "META", {}) or {}).get("REMOTE_ADDR") or "unknown").strip()


def _rate_limited(key: str, limit: int, window: int) -> bool:
    """True if this key has already used `limit` slots in the window (then bump)."""
    from django.core.cache import cache

    used = int(cache.get(key) or 0)
    if used >= limit:
        return True
    cache.set(key, used + 1, timeout=window)
    return False


def chat_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """
    Throttle LLM turns. visitor_id alone is insufficient — AnonymousTokenView
    mints a fresh one per call — so also enforce a per-IP budget.
    """
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    if session_id and _rate_limited(
        f"chat_rate:{session_id}",
        MAX_CHAT_TURNS_PER_MINUTE,
        CHAT_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _rate_limited(
        f"chat_rate_ip:{ip}",
        MAX_CHAT_TURNS_PER_IP_PER_MINUTE,
        CHAT_RATE_WINDOW_SECONDS,
    )


def anonymous_token_rate_limited(client_ip: Optional[str] = None, request=None) -> bool:
    """Throttle unauthenticated token minting so visitors cannot be reminted at will."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    ip = (client_ip or "").strip() or "unknown"
    return _rate_limited(
        f"anon_token_ip:{ip}",
        MAX_ANON_TOKENS_PER_IP_PER_MINUTE,
        ANON_TOKEN_RATE_WINDOW_SECONDS,
    )


def truncate_tag_conversation(text: str) -> str:
    if text is None:
        return ""
    text = str(text)
    if len(text) <= MAX_TAG_CONVERSATION_CHARS:
        return text
    return text[:MAX_TAG_CONVERSATION_CHARS]


def tagging_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """Throttle paid tagging LLM calls by visitor and client IP."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    if session_id and _rate_limited(
        f"tag_rate:{session_id}",
        MAX_TAG_REQUESTS_PER_MINUTE,
        TAG_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _rate_limited(
        f"tag_rate_ip:{ip}",
        MAX_TAG_REQUESTS_PER_IP_PER_MINUTE,
        TAG_RATE_WINDOW_SECONDS,
    )


def handoff_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """Throttle staff-handoff actions by visitor and client IP."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    if session_id and _rate_limited(
        f"handoff_rate:{session_id}",
        MAX_HANDOFF_PER_SESSION_PER_HOUR,
        HANDOFF_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _rate_limited(
        f"handoff_rate_ip:{ip}",
        MAX_HANDOFF_PER_IP_PER_HOUR,
        HANDOFF_RATE_WINDOW_SECONDS,
    )
