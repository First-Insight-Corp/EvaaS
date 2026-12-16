"""
Standalone MCP server that exposes the EVAA-S agentic RAG agent as a single tool
so other agents (your multi-agent system) can call it over the network.

It wraps the existing LangGraph ReAct agent defined in
``chat_bot/agent/rag_agent.py`` (Gemini 2.5 Flash + Pinecone retrieval + bge
reranking). No Django is involved -- the agent only needs a query string.

Transport: Streamable HTTP(S). Defaults to loopback only so the bearer token
is not exposed on the LAN. Non-loopback binds require TLS.

    http://127.0.0.1:<MCP_PORT>/mcp          (default; local only)
    https://<MCP_HOST>:<MCP_PORT>/mcp        (when MCP_SSL_* are set)

Run it:
    python mcp_server.py

Configure via environment variables:
    MCP_HOST           bind address (default "127.0.0.1" — not 0.0.0.0)
    MCP_PORT           port         (default "8001")
    MCP_AUTH_TOKEN     required shared secret (min 32 chars). Every request
                       must send ``Authorization: Bearer <token>``.
    MCP_SSL_CERTFILE   PEM cert for HTTPS (required with key for non-loopback)
    MCP_SSL_KEYFILE    PEM key for HTTPS

A remote agent connects with any MCP client pointed at the URL above, sends the
bearer token, and calls the ``ask_eyecare_kb`` tool. Prefer a reverse proxy
with TLS termination in front of this process for multi-host deployments.
"""

import ipaddress
import os
import sys
import time
import hmac
import logging
import threading
from collections import defaultdict, deque
from logging.handlers import RotatingFileHandler
from typing import Optional, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))

# Make sure "chat_bot" is importable when launched from anywhere.
sys.path.insert(0, _HERE)

# Load .env from this file's directory so MCP_HOST / MCP_PORT / MCP_AUTH_TOKEN
# can be configured there. Must run before any os.getenv() below. Does not
# override variables already set in the shell.
from dotenv import load_dotenv
load_dotenv(os.path.join(_HERE, ".env"))

# Log to stderr so it never corrupts the MCP protocol stream, plus rotating log file.
_log_format = "%(asctime)s - %(levelname)s - %(message)s"
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format=_log_format,
)
logger = logging.getLogger("eyecare-rag-mcp")

# Add persistent rotating file handler
_log_dir = os.path.join(_HERE, "logs")
os.makedirs(_log_dir, exist_ok=True)
_file_handler = RotatingFileHandler(
    os.path.join(_log_dir, "mcp_server.log"),
    maxBytes=10 * 1024 * 1024,
    backupCount=5,
    encoding="utf-8",
)
_file_handler.setFormatter(logging.Formatter(_log_format))
logger.addHandler(_file_handler)

from mcp.server.fastmcp import FastMCP
from langchain_core.messages import AIMessage
from starlette.responses import JSONResponse

AUTH_TOKEN = os.getenv("MCP_AUTH_TOKEN", "").strip()
# Short static tokens are trivial to brute / leak; require a real secret.
MIN_MCP_AUTH_TOKEN_CHARS = 32

# Bound paid gpt-4o / Pinecone work even for authenticated callers.
MAX_QUERY_CHARS = 4000
MAX_HISTORY_TURNS = 20
MAX_HISTORY_CHARS = 8000
MAX_ASKS_PER_MINUTE = 20
_ASK_RATE_WINDOW_SECONDS = 60
_ask_timestamps: dict[str, deque] = defaultdict(deque)
_ask_rate_lock = threading.Lock()


def require_mcp_auth_token(token: Optional[str] = None) -> str:
    """Refuse to start unless a strong MCP_AUTH_TOKEN is configured."""
    value = (AUTH_TOKEN if token is None else token) or ""
    value = value.strip()
    if not value:
        raise SystemExit(
            "MCP_AUTH_TOKEN is required. Refusing to start an open MCP server "
            "on the network. Set MCP_AUTH_TOKEN to a strong shared secret."
        )
    if len(value) < MIN_MCP_AUTH_TOKEN_CHARS:
        raise SystemExit(
            f"MCP_AUTH_TOKEN must be at least {MIN_MCP_AUTH_TOKEN_CHARS} characters. "
            "Refusing to start with a short shared secret."
        )
    return value


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if h in ("127.0.0.1", "::1", "localhost"):
        return True
    try:
        return bool(ipaddress.ip_address(h).is_loopback)
    except ValueError:
        return False


def resolve_mcp_tls_files(
    certfile: Optional[str] = None, keyfile: Optional[str] = None
) -> Tuple[Optional[str], Optional[str]]:
    cert = (certfile if certfile is not None else os.getenv("MCP_SSL_CERTFILE", "")).strip()
    key = (keyfile if keyfile is not None else os.getenv("MCP_SSL_KEYFILE", "")).strip()
    cert = cert or None
    key = key or None
    if bool(cert) ^ bool(key):
        raise SystemExit(
            "Both MCP_SSL_CERTFILE and MCP_SSL_KEYFILE are required together."
        )
    return cert, key


def normalize_mcp_host(host: Optional[str]) -> str:
    """
    Empty / whitespace MCP_HOST must not mean 'all interfaces'.

    asyncio/uvicorn treat host='' as 0.0.0.0; treat it as loopback instead.
    """
    h = (host or "").strip()
    return h or "127.0.0.1"


def require_safe_mcp_bind(
    host: str,
    certfile: Optional[str] = None,
    keyfile: Optional[str] = None,
) -> Tuple[str, Optional[str], Optional[str]]:
    """
    Refuse plain-HTTP binds on all interfaces / LAN addresses.

    Returns the normalized host that must be used for the actual listen socket
    (never bind a raw empty MCP_HOST after validating a rewritten loopback).
    Loopback may use HTTP for local agents. Anything else must use TLS so the
    shared bearer token cannot be sniffed on the network path.
    """
    cert, key = resolve_mcp_tls_files(certfile, keyfile)
    host = normalize_mcp_host(host)
    if host in ("0.0.0.0", "::", "[::]"):
        if not (cert and key):
            raise SystemExit(
                "Refusing to bind MCP on all interfaces without TLS. "
                "Set MCP_HOST=127.0.0.1 for local-only access, or set "
                "MCP_SSL_CERTFILE and MCP_SSL_KEYFILE for HTTPS."
            )
    elif not _is_loopback_host(host) and not (cert and key):
        raise SystemExit(
            f"Refusing to bind MCP on non-loopback host {host!r} without TLS. "
            "Set MCP_SSL_CERTFILE and MCP_SSL_KEYFILE, or use MCP_HOST=127.0.0.1."
        )
    return host, cert, key


def _ask_rate_limited(bucket: str = "global") -> bool:
    """True if this bucket has already used MAX_ASKS_PER_MINUTE in the window."""
    now = time.monotonic()
    with _ask_rate_lock:
        q = _ask_timestamps[bucket]
        while q and now - q[0] > _ASK_RATE_WINDOW_SECONDS:
            q.popleft()
        if len(q) >= MAX_ASKS_PER_MINUTE:
            return True
        q.append(now)
        return False


class BearerAuthMiddleware:
    """Pure-ASGI bearer-token gate.

    Implemented at the raw ASGI layer (not Starlette's BaseHTTPMiddleware) so it
    passes the request straight through when authorized -- it never buffers the
    response, which would otherwise break the streamed Streamable-HTTP replies.
    Lifespan/websocket scopes pass through untouched.
    """

    def __init__(self, app, token: str):
        self.app = app
        self._expected = f"Bearer {token}"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        provided = headers.get(b"authorization", b"").decode("latin-1")

        # Constant-time compare to avoid leaking the token via timing.
        if not hmac.compare_digest(provided, self._expected):
            response = JSONResponse(
                {"error": "Unauthorized: missing or invalid bearer token."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)

# Importing the agent eagerly builds the Pinecone client + Gemini LLM + graph
# once, at startup, so the first request is fast and missing config fails loudly.
logger.info("Loading agentic RAG agent (this initializes Pinecone + Gemini)...")
from chat_bot.agent.rag_agent import agent_executor
from chat_bot.tools.rag_tool import set_active_namespace
logger.info("Agent loaded. Knowledge base is ready.")


mcp = FastMCP(
    "eyecare-rag",
    instructions=(
        "Knowledge-base assistant for the MaximEyes PMS (Practice Management "
        "System) and EHR (Electronic Health Records) eyecare software. Use the "
        "ask_eyecare_kb tool to answer questions about how to use the "
        "application, its features, workflows, and eyecare/ophthalmology "
        "domain topics. It performs agentic retrieval (Pinecone + reranking) "
        "and returns a reasoned answer with any relevant resource links."
    ),
    # Default loopback — never advertise 0.0.0.0 so bearer tokens stay off the LAN.
    # Normalize here too: MCP_HOST= (empty) must not become all-interfaces.
    host=normalize_mcp_host(os.getenv("MCP_HOST", "127.0.0.1")),
    port=int(os.getenv("MCP_PORT", "8001")),
)


def _extract_answer(result: dict) -> str:
    """Pull the final assistant text out of the LangGraph result."""
    ai_messages = [m for m in result.get("messages", []) if isinstance(m, AIMessage)]
    if not ai_messages:
        return "I couldn't find relevant information in the knowledge base."
    content = ai_messages[-1].content
    # Gemini returns a string; guard against the list-of-parts shape just in case.
    if isinstance(content, list):
        content = " ".join(
            part.get("text", "") if isinstance(part, dict) else str(part)
            for part in content
        )
    content = (content or "").strip()
    return content or "I couldn't find relevant information in the knowledge base."


@mcp.tool()
def ask_eyecare_kb(
    query: str,
    conversation_history: Optional[list[dict]] = None,
    bot_id: Optional[str] = None,
) -> str:
    """Answer a question about the MaximEyes eyecare PMS/EHR product using the
    knowledge base via agentic RAG (retrieval + reranking + reasoning).

    Use this whenever you need authoritative information about how to use the
    eyecare application, its features and workflows, troubleshooting steps, or
    related eyecare/ophthalmology domain questions. The answer may include
    markdown resource links (PDF page references, video timestamps, web URLs).

    Args:
        query: The user's question, phrased as a standalone question.
        conversation_history: Optional prior turns for multi-turn context, as a
            list of {"role": "user"|"assistant", "content": "..."} dicts in
            chronological order. Omit for a single-shot question.
        bot_id: Optional practice or bot identifier (e.g. 'hr4s', 'qa4s') used
            to select the Pinecone vector database namespace. If omitted,
            uses the configured default namespace.

    Returns:
        The agent's final natural-language answer.
    """
    if _ask_rate_limited("ask_eyecare_kb"):
        return (
            "Rate limit exceeded for ask_eyecare_kb. "
            "Try again shortly."
        )

    query = (query or "").strip()
    if not query:
        return "A non-empty query is required."
    if len(query) > MAX_QUERY_CHARS:
        query = query[:MAX_QUERY_CHARS]

    history = list(conversation_history or [])[-MAX_HISTORY_TURNS:]
    history_chars = 0
    trimmed_history: list[dict] = []
    for turn in history:
        if not isinstance(turn, dict):
            continue
        role = turn.get("role", "user")
        text = str(turn.get("content", "") or "")
        if not text:
            continue
        remain = MAX_HISTORY_CHARS - history_chars
        if remain <= 0:
            break
        if len(text) > remain:
            text = text[:remain]
        trimmed_history.append({"role": role, "content": text})
        history_chars += len(text)

    start_time = time.perf_counter()
    logger.info(
        "\n--- [MCP REQUEST] ---\nbot_id: %s\nquery_chars: %d\nhistory_turns: %d",
        bot_id or "default",
        len(query),
        len(trimmed_history),
    )

    if bot_id:
        set_active_namespace(bot_id)

    messages = []
    for turn in trimmed_history:
        messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": query})

    try:
        result = agent_executor.invoke({"messages": messages})
        answer = _extract_answer(result)
    except Exception as exc:  # noqa: BLE001 - surface a clean message to callers
        elapsed = time.perf_counter() - start_time
        logger.exception("Agent invocation failed after %.2fs", elapsed)
        return f"The knowledge base agent hit an error: {type(exc).__name__}"

    elapsed = time.perf_counter() - start_time
    logger.info(
        "\n--- [MCP RESPONSE (%.2fs)] ---\nanswer_chars: %d\n---------------------------",
        elapsed,
        len(answer or ""),
    )
    return answer


if __name__ == "__main__":
    import uvicorn

    token = require_mcp_auth_token()
    bind_host, ssl_certfile, ssl_keyfile = require_safe_mcp_bind(mcp.settings.host)
    app = mcp.streamable_http_app()
    app.add_middleware(BearerAuthMiddleware, token=token)
    logger.info("Bearer-token authentication is ENABLED (required).")
    scheme = "https" if ssl_certfile else "http"
    if scheme == "http":
        logger.info(
            "TLS disabled — listening on loopback only (%s). "
            "Set MCP_SSL_CERTFILE/MCP_SSL_KEYFILE for remote HTTPS.",
            bind_host,
        )
    else:
        logger.info("TLS enabled via MCP_SSL_CERTFILE / MCP_SSL_KEYFILE.")

    logger.info(
        "Starting MCP server (streamable-%s) on %s://%s:%s%s",
        scheme,
        scheme,
        bind_host,
        mcp.settings.port,
        mcp.settings.streamable_http_path,
    )
    uvicorn.run(
        app,
        host=bind_host,
        port=mcp.settings.port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )
