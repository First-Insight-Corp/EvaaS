"""Fails if landing pages still share one session with visitor OTP state."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from types import ModuleType

stub = ModuleType("chat_bot.redis_session")
stub.redis_set = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_get = lambda *a, **k: None  # type: ignore[attr-defined]
stub.redis_delete = lambda *a, **k: None  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper.verified_patient import (  # noqa: E402
    page_bootstrap_session_id,
    is_page_bootstrap_session,
    SHARED_BOOTSTRAP_SESSION_ID,
)

assert is_page_bootstrap_session(SHARED_BOOTSTRAP_SESSION_ID)
assert is_page_bootstrap_session(page_bootstrap_session_id("bot-1"))
assert not is_page_bootstrap_session("visitor-uuid-1234")
assert page_bootstrap_session_id("a") != page_bootstrap_session_id("b")

views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")

home = views[views.find("def home_practice(") : views.find("def home_practice(") + 2500]
assert "page_bootstrap_session_id" in home
assert 'session_id = "66af8813-cd41-4235-b9be-5712f6f96d6f"' not in home

redir = views[
    views.find("def home_practice_redirect") : views.find("def home_practice_redirect")
    + 1200
]
assert "page_bootstrap_session_id" in redir

auth = views[
    views.find("def get_auth_maximEyes_credentials") : views.find(
        "def get_auth_maximEyes_credentials"
    )
    + 1800
]
assert "is_page_bootstrap_session" in auth

print("OK: landing pages isolated from visitor OTP binding")
