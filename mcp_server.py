"""
Standalone MCP server that exposes the EVAA-S agentic RAG agent as a single tool
so other agents (your multi-agent system) can call it over the network.

It wraps the existing LangGraph ReAct agent defined in
``chat_bot/agent/rag_agent.py`` (Gemini 2.5 Flash + Pinecone retrieval + bge
reranking). No Django is involved -- the agent only needs a query string.

Transport: Streamable HTTP. The MCP endpoint is served at:
    http://<MCP_HOST>:<MCP_PORT>/mcp        (default 0.0.0.0:8001)

Run it:
    python mcp_server.py

Configure via environment variables (optional):
    MCP_HOST         bind address   (default "0.0.0.0")
    MCP_PORT         port           (default "8001")
    MCP_AUTH_TOKEN   shared secret  -- if set, every request must send
                     ``Authorization: Bearer <token>``. If unset, the server
                     runs WITHOUT authentication (a loud warning is logged).

A remote agent connects with any MCP client pointed at the URL above, sends the
bearer token, and calls the ``ask_eyecare_kb`` tool.
"""

import os
import sys
import time
import hmac
import logging
from logging.handlers import RotatingFileHandler
from typing import Optional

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
    host=os.getenv("MCP_HOST", "0.0.0.0"),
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
    start_time = time.perf_counter()
    logger.info(
        "\n--- [MCP REQUEST] ---\nbot_id: %s\nquery: %s\nhistory_turns: %d",
        bot_id or "default",
        query,
        len(conversation_history or []),
    )

    if bot_id:
        set_active_namespace(bot_id)

    messages = []
    for turn in conversation_history or []:
        role = turn.get("role", "user")
        text = turn.get("content", "")
        if text:
            messages.append({"role": role, "content": text})
    messages.append({"role": "user", "content": query})

    try:
        result = agent_executor.invoke({"messages": messages})
        answer = _extract_answer(result)
    except Exception as exc:  # noqa: BLE001 - surface a clean message to callers
        elapsed = time.perf_counter() - start_time
        logger.exception("Agent invocation failed after %.2fs", elapsed)
        return f"The knowledge base agent hit an error: {exc}"

    elapsed = time.perf_counter() - start_time
    logger.info(
        "\n--- [MCP RESPONSE (%.2fs)] ---\n%s\n---------------------------",
        elapsed,
        answer,
    )
    return answer


if __name__ == "__main__":
    import uvicorn

    app = mcp.streamable_http_app()

    if AUTH_TOKEN:
        app.add_middleware(BearerAuthMiddleware, token=AUTH_TOKEN)
        logger.info("Bearer-token authentication is ENABLED.")
    else:
        logger.warning(
            "MCP_AUTH_TOKEN is not set -- the server is running WITHOUT "
            "authentication. Set MCP_AUTH_TOKEN to require a bearer token."
        )

    logger.info(
        "Starting MCP server (streamable-http) on %s:%s%s",
        mcp.settings.host, mcp.settings.port, mcp.settings.streamable_http_path,
    )
    uvicorn.run(app, host=mcp.settings.host, port=mcp.settings.port)
