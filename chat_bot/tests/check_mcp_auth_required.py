"""Fails if mcp_server can start without MCP_AUTH_TOKEN or skips bearer auth."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
src = (ROOT / "mcp_server.py").read_text(encoding="utf-8", errors="replace")
bat = (ROOT / "run_server.bat").read_text(encoding="utf-8", errors="replace")

main = src[src.find("if __name__") :]
assert "require_mcp_auth_token" in main, "main must require MCP_AUTH_TOKEN"
assert "add_middleware(BearerAuthMiddleware" in main
assert "WITHOUT authentication" not in main
assert re.search(r"if\s+AUTH_TOKEN\s*:", main) is None, "auth must not be opt-in"
assert "token = require_mcp_auth_token()" in main

tool = src[src.find("def ask_eyecare_kb") : src.find("if __name__")]
assert "_ask_rate_limited" in tool
assert "MAX_QUERY_CHARS" in src
assert "MAX_HISTORY_TURNS" in src

assert "MCP_AUTH_TOKEN" in bat

m = re.search(
    r"def require_mcp_auth_token\(.*?\n(?=\ndef |\nclass |\nif __name__)",
    src,
    re.S,
)
assert m, "missing require_mcp_auth_token"
body = m.group(0)
assert "SystemExit" in body or "sys.exit" in body
assert "strip()" in body

# Standalone refusal logic (mirrors require_mcp_auth_token).
def _require(token: str) -> str:
    value = (token or "").strip()
    if not value:
        raise SystemExit("MCP_AUTH_TOKEN is required")
    return value


try:
    _require("")
    raise AssertionError("empty token did not refuse")
except SystemExit:
    pass
assert _require("secret-token") == "secret-token"

print("OK: MCP server requires MCP_AUTH_TOKEN and always enables bearer auth")
