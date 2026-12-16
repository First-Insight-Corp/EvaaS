"""
Quick test client for the eyecare-rag MCP server.

Start the server first in one terminal:
    python mcp_server.py

Then run this in another terminal (set MCP_AUTH_TOKEN to match the server if the
server has auth enabled):
    python mcp_client_test.py "How do I document a comprehensive eye exam?"

This is exactly the pattern your other agents use to consume the tool over
Streamable HTTP -- send the bearer token, list the tools, then call
``ask_eyecare_kb``.
"""

import os
import sys
import asyncio

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

_HERE = os.path.dirname(os.path.abspath(__file__))

# Make sure "chat_bot" is importable when launched from anywhere.
sys.path.insert(0, _HERE)

# Load .env from this file's directory so MCP_HOST / MCP_PORT / MCP_AUTH_TOKEN
# can be configured there. Must run before any os.getenv() below. Does not
# override variables already set in the shell.
from dotenv import load_dotenv
load_dotenv(os.path.join(_HERE, ".env"))

# Prefer loopback + scheme from env — never hardcode a public HTTP endpoint.
_MCP_HOST = os.getenv("MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
_MCP_PORT = os.getenv("MCP_PORT", "8001").strip() or "8001"
_MCP_SCHEME = os.getenv("MCP_URL_SCHEME", "").strip().lower()
if not _MCP_SCHEME:
    _MCP_SCHEME = (
        "https"
        if os.getenv("MCP_SSL_CERTFILE", "").strip()
        and os.getenv("MCP_SSL_KEYFILE", "").strip()
        else "http"
    )
SERVER_URL = os.getenv(
    "MCP_SERVER_URL",
    f"{_MCP_SCHEME}://{_MCP_HOST}:{_MCP_PORT}/mcp",
).strip()
AUTH_TOKEN = os.getenv("MCP_AUTH_TOKEN", "").strip()


async def main(question: str) -> None:
    headers = {"Authorization": f"Bearer {AUTH_TOKEN}"} if AUTH_TOKEN else None
    async with streamablehttp_client(SERVER_URL, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("Available tools:", [t.name for t in tools.tools])

            result = await session.call_tool("ask_eyecare_kb", {"query": question})
            for block in result.content:
                # Text blocks carry the answer.
                print("\n--- Answer ---\n", getattr(block, "text", block))


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else "What is MaximEyes and what can it do?"
    asyncio.run(main(q))
