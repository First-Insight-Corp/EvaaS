"""Bounds for guest chat volume and LLM context size."""
from __future__ import annotations

import ipaddress
import os
from functools import lru_cache
from typing import Any, List, Optional, Sequence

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
# Outbound practice email (transcription) — prevent guest spam/phishing volume.
MAX_TRANSCRIBE_EMAIL_PER_SESSION_PER_HOUR = 3
MAX_TRANSCRIBE_EMAIL_PER_IP_PER_HOUR = 10
TRANSCRIBE_EMAIL_RATE_WINDOW_SECONDS = 60 * 60
MAX_TRANSCRIBE_EMAIL_HTML_CHARS = 20_000
# CB_CreateOrGetCustomer — record creation / existence oracle; keep tight.
MAX_CREATE_CUSTOMER_PER_SESSION_PER_HOUR = 5
MAX_CREATE_CUSTOMER_PER_IP_PER_HOUR = 15
CREATE_CUSTOMER_RATE_WINDOW_SECONDS = 60 * 60
# CB_OnlineScheduling — persistent schedule writes; bound after OTP.
MAX_BOOKINGS_PER_IDENTITY_PER_HOUR = 3
MAX_BOOKINGS_PER_SESSION_PER_HOUR = 3
MAX_BOOKINGS_PER_IP_PER_HOUR = 8
MAX_BOOKINGS_PER_PRACTICE_PER_HOUR = 60
BOOKING_RATE_WINDOW_SECONDS = 60 * 60
# ReAct agent (temp_get_response_for_now_for_evaas) — guest can steer gpt-4o + Pinecone.
# LangGraph recursion counts model and tool nodes; 6 ≈ a few tool rounds, not dozens.
MAX_AGENT_RECURSION_LIMIT = 6
MAX_AGENT_OUTPUT_TOKENS = 1024
MAX_AGENT_LLM_TIMEOUT_SECONDS = 25.0
MAX_AGENT_WALL_SECONDS = 45.0
MAX_RAG_TOOL_CALLS_PER_TURN = 2
# EVAA get_response path (gpt-4o via OpenAI/Azure clients) — guests can inflate completions.
MAX_EVAA_OUTPUT_TOKENS = 1024
MAX_EVAA_CONTEXTUAL_QUERY_TOKENS = 256
MAX_EVAA_FORMAT_ANSWER_TOKENS = 32
MAX_EVAA_LLM_TIMEOUT_SECONDS = 30.0
MAX_EVAA_LLM_MAX_RETRIES = 0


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


@lru_cache(maxsize=1)
def _trusted_proxy_networks() -> tuple:
    """
    Optional TRUSTED_PROXIES env: comma-separated IPs/CIDRs of reverse proxies
    allowed to set X-Forwarded-For. Empty (default) means IIS/direct clients —
    never trust client-supplied XFF.
    """
    raw = (os.getenv("TRUSTED_PROXIES") or "").strip()
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _ip_in_networks(ip_str: str, networks: Sequence) -> bool:
    try:
        addr = ipaddress.ip_address((ip_str or "").strip())
    except ValueError:
        return False
    return any(addr in net for net in networks)


def rate_limit_ip_key(ip_str: str) -> str:
    """
    Stable rate-limit bucket for a client address.

    IPv6 allocations are typically /64; using the full address lets one /64
    mint unlimited fresh buckets. Collapse IPv6 to its /64; leave IPv4 as-is.
    """
    raw = (ip_str or "").strip() or "unknown"
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if isinstance(addr, ipaddress.IPv6Address):
        # Unwrap IPv4-mapped so ::ffff:a.b.c.d shares the IPv4 bucket.
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False).network_address) + "/64"
    return str(addr)


def client_ip_exact_from_request(request) -> str:
    """
    Exact client IP for audit / forensics (not rate-limit bucketing).

    Prefer REMOTE_ADDR. X-Forwarded-For is client-controlled on direct IIS /
    FastCGI, so it is ignored unless REMOTE_ADDR is in TRUSTED_PROXIES. When a
    trusted proxy is the peer, peel trusted hops from the right of XFF and use
    the first untrusted address (not the left-most attacker-chosen value).
    """
    meta = getattr(request, "META", {}) or {}
    remote = (meta.get("REMOTE_ADDR") or "").strip() or "unknown"
    forwarded = (meta.get("HTTP_X_FORWARDED_FOR") or "").strip()
    trusted = _trusted_proxy_networks()
    if not forwarded or not trusted or not _ip_in_networks(remote, trusted):
        return remote

    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    for hop in reversed(parts):
        if not _ip_in_networks(hop, trusted):
            return hop
    return remote


def client_ip_from_request(request) -> str:
    """
    Client IP key for rate limits (IPv6 collapsed to /64).

    Use client_ip_exact_from_request when the real address is required (audit).
    """
    return rate_limit_ip_key(client_ip_exact_from_request(request))


def _rate_limited(key: str, limit: int, window: int) -> bool:
    """
    Atomically consume one slot. True if this key is over `limit`.

    get+set races let concurrent guests all see a stale count and exceed the
    budget (tokens, LLM turns, tagging, handoff, email). add+incr serializes.
    """
    from django.core.cache import cache

    if cache.add(key, 1, timeout=window):
        return False
    try:
        used = int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, timeout=window)
        return False
    return used > limit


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
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
    return _rate_limited(
        f"chat_rate_ip:{ip}",
        MAX_CHAT_TURNS_PER_IP_PER_MINUTE,
        CHAT_RATE_WINDOW_SECONDS,
    )


def anonymous_token_rate_limited(client_ip: Optional[str] = None, request=None) -> bool:
    """Throttle unauthenticated token minting so visitors cannot be reminted at will."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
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
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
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
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
    return _rate_limited(
        f"handoff_rate_ip:{ip}",
        MAX_HANDOFF_PER_IP_PER_HOUR,
        HANDOFF_RATE_WINDOW_SECONDS,
    )


def transcribe_email_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """Throttle outbound transcription emails by visitor and client IP."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    if session_id and _rate_limited(
        f"transcribe_email_rate:{session_id}",
        MAX_TRANSCRIBE_EMAIL_PER_SESSION_PER_HOUR,
        TRANSCRIBE_EMAIL_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
    return _rate_limited(
        f"transcribe_email_rate_ip:{ip}",
        MAX_TRANSCRIBE_EMAIL_PER_IP_PER_HOUR,
        TRANSCRIBE_EMAIL_RATE_WINDOW_SECONDS,
    )


def create_customer_rate_limited(
    session_id: str, client_ip: Optional[str] = None, request=None
) -> bool:
    """Throttle CreateOrGetCustomer — guest tokens remint; also cap by IP."""
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    if session_id and _rate_limited(
        f"create_customer_rate:{session_id}",
        MAX_CREATE_CUSTOMER_PER_SESSION_PER_HOUR,
        CREATE_CUSTOMER_RATE_WINDOW_SECONDS,
    ):
        return True
    ip = (client_ip or "").strip() or "unknown"
    return _rate_limited(
        f"create_customer_rate_ip:{rate_limit_ip_key(ip)}",
        MAX_CREATE_CUSTOMER_PER_IP_PER_HOUR,
        CREATE_CUSTOMER_RATE_WINDOW_SECONDS,
    )


def booking_contact_rate_key(
    *,
    account_id: str = "",
    phone: str = "",
    email: str = "",
) -> str:
    """
    Stable per-contact booking key for a tenant.

    Must not use OTP identity_id — that UUID is reminted every OTP cycle and
    would reset the per-identity budget. Phone/email proved at OTP stay fixed.
    """
    account = (account_id or "").strip()
    phone_n = (phone or "").strip()
    email_n = (email or "").strip().lower()
    if not phone_n and not email_n:
        return ""
    return f"{account}|{phone_n}|{email_n}"


def booking_rate_limited(
    session_id: str,
    *,
    account_id: str = "",
    practice: str = "",
    identity_id: str = "",
    client_ip: Optional[str] = None,
    request=None,
) -> bool:
    """
    Throttle CB_OnlineScheduling writes by OTP contact, visitor, IP, and tenant.

    account_id must be the Welcomeform accountId from the OTP-bound identity —
    never a client path practice label (practice= is a deprecated alias).
    identity_id should be booking_contact_rate_key(...) so OTP remint cannot
    reset the per-contact budget.
    """
    if request is not None and not client_ip:
        client_ip = client_ip_from_request(request)
    ip = rate_limit_ip_key((client_ip or "").strip() or "unknown")
    if identity_id and _rate_limited(
        f"book_rate_identity:{identity_id}",
        MAX_BOOKINGS_PER_IDENTITY_PER_HOUR,
        BOOKING_RATE_WINDOW_SECONDS,
    ):
        return True
    if session_id and _rate_limited(
        f"book_rate_session:{session_id}",
        MAX_BOOKINGS_PER_SESSION_PER_HOUR,
        BOOKING_RATE_WINDOW_SECONDS,
    ):
        return True
    if _rate_limited(
        f"book_rate_ip:{ip}",
        MAX_BOOKINGS_PER_IP_PER_HOUR,
        BOOKING_RATE_WINDOW_SECONDS,
    ):
        return True
    tenant = (account_id or practice or "").strip() or "unknown"
    return _rate_limited(
        f"book_rate_account:{tenant}",
        MAX_BOOKINGS_PER_PRACTICE_PER_HOUR,
        BOOKING_RATE_WINDOW_SECONDS,
    )
