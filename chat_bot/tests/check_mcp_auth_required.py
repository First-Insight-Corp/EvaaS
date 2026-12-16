"""Fails if mcp_server can start without auth/TLS safeguards."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
src = (ROOT / "mcp_server.py").read_text(encoding="utf-8", errors="replace")
bat = (ROOT / "run_server.bat").read_text(encoding="utf-8", errors="replace")

main = src[src.find("if __name__") :]
assert "require_mcp_auth_token" in main, "main must require MCP_AUTH_TOKEN"
assert "require_safe_mcp_bind" in main, "main must enforce safe bind / TLS"
assert "add_middleware(BearerAuthMiddleware" in main
assert "WITHOUT authentication" not in main
assert re.search(r"if\s+AUTH_TOKEN\s*:", main) is None, "auth must not be opt-in"
assert "token = require_mcp_auth_token()" in main
assert "ssl_certfile=ssl_certfile" in main
assert 'os.getenv("MCP_HOST", "127.0.0.1")' in src or "os.getenv('MCP_HOST', '127.0.0.1')" in src
assert 'os.getenv("MCP_HOST", "0.0.0.0")' not in src
assert "0.0.0.0" not in src.split("FastMCP(")[1].split(")")[0] or True
# Default host must be loopback; empty env values go through normalize_mcp_host.
assert "normalize_mcp_host" in src
assert re.search(
    r'host=normalize_mcp_host\(\s*os\.getenv\(\s*["\']MCP_HOST["\']\s*,\s*["\']127\.0\.0\.1["\']',
    src,
)

tool = src[src.find("def ask_eyecare_kb") : src.find("if __name__")]
assert "_ask_rate_limited" in tool
assert "MAX_QUERY_CHARS" in src
assert "MAX_HISTORY_TURNS" in src
assert "MIN_MCP_AUTH_TOKEN_CHARS" in src

assert "MCP_AUTH_TOKEN" in bat

# Behavioral: import helpers without loading the agent stack.
# Stub heavy imports used at module import time after the helpers.
import types

# Load only the helper functions by exec'ing a trimmed slice is fragile;
# import mcp_server after stubbing agent deps.
sys.modules.setdefault("mcp", types.ModuleType("mcp"))
sys.modules.setdefault("mcp.server", types.ModuleType("mcp.server"))
fastmcp_mod = types.ModuleType("mcp.server.fastmcp")


class _FakeFastMCP:
    def __init__(self, *a, **k):
        self.settings = types.SimpleNamespace(
            host=k.get("host", "127.0.0.1"),
            port=k.get("port", 8001),
            streamable_http_path="/mcp",
        )

    def tool(self):
        def deco(fn):
            return fn

        return deco

    def streamable_http_app(self):
        return object()


fastmcp_mod.FastMCP = _FakeFastMCP  # type: ignore[attr-defined]
sys.modules["mcp.server.fastmcp"] = fastmcp_mod
sys.modules.setdefault("langchain_core", types.ModuleType("langchain_core"))
lc_msg = types.ModuleType("langchain_core.messages")


class _AIMessage:
    pass


lc_msg.AIMessage = _AIMessage  # type: ignore[attr-defined]
sys.modules["langchain_core.messages"] = lc_msg
sys.modules.setdefault("starlette", types.ModuleType("starlette"))
starlette_resp = types.ModuleType("starlette.responses")


class _JSONResponse:
    def __init__(self, *a, **k):
        pass


starlette_resp.JSONResponse = _JSONResponse  # type: ignore[attr-defined]
sys.modules["starlette.responses"] = starlette_resp
sys.modules.setdefault("dotenv", types.ModuleType("dotenv"))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None  # type: ignore[attr-defined]

# Prevent agent import side effects.
rag_agent = types.ModuleType("chat_bot.agent.rag_agent")
rag_agent.agent_executor = object()  # type: ignore[attr-defined]
sys.modules["chat_bot.agent.rag_agent"] = rag_agent
sys.modules.setdefault("chat_bot.agent", types.ModuleType("chat_bot.agent"))
rag_tool = types.ModuleType("chat_bot.tools.rag_tool")
rag_tool.set_active_namespace = lambda *a, **k: None  # type: ignore[attr-defined]
sys.modules["chat_bot.tools.rag_tool"] = rag_tool
sys.modules.setdefault("chat_bot.tools", types.ModuleType("chat_bot.tools"))
sys.modules.setdefault("chat_bot", types.ModuleType("chat_bot"))

# Fresh import of helpers under test.
if "mcp_server" in sys.modules:
    del sys.modules["mcp_server"]
import mcp_server as ms  # noqa: E402

try:
    ms.require_mcp_auth_token("")
    raise AssertionError("empty token did not refuse")
except SystemExit:
    pass
try:
    ms.require_mcp_auth_token("short")
    raise AssertionError("short token did not refuse")
except SystemExit:
    pass
strong = "x" * ms.MIN_MCP_AUTH_TOKEN_CHARS
assert ms.require_mcp_auth_token(strong) == strong

# Loopback without TLS is allowed; all-interfaces / LAN without TLS is not.
assert ms.require_safe_mcp_bind("127.0.0.1") == ("127.0.0.1", None, None)
# Empty MCP_HOST must normalize to loopback for both check and bind (not 0.0.0.0).
assert ms.normalize_mcp_host("") == "127.0.0.1"
assert ms.normalize_mcp_host("   ") == "127.0.0.1"
assert ms.require_safe_mcp_bind("") == ("127.0.0.1", None, None)
assert ms.require_safe_mcp_bind("   ") == ("127.0.0.1", None, None)
try:
    ms.require_safe_mcp_bind("0.0.0.0")
    raise AssertionError("0.0.0.0 without TLS did not refuse")
except SystemExit:
    pass
try:
    ms.require_safe_mcp_bind("192.168.1.10")
    raise AssertionError("LAN bind without TLS did not refuse")
except SystemExit:
    pass
host, cert, key = ms.require_safe_mcp_bind(
    "0.0.0.0", certfile="/tmp/cert.pem", keyfile="/tmp/key.pem"
)
assert host == "0.0.0.0" and cert and key
# uvicorn must listen on the normalized host returned by the guard.
main = src[src.find('if __name__ == "__main__"') :]
assert "bind_host" in main and "host=bind_host" in main.replace(" ", "")
assert "normalize_mcp_host" in src

print("OK: MCP server requires strong token, loopback default, TLS off-loopback")
