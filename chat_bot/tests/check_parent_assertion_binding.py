"""Fails if parent assertions are accepted without audience/practice/bot/replay checks."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

# Minimal django.core.cache stub for jti replay.
_cache: dict = {}
dj_cache = ModuleType("django.core.cache")


class _Cache:
    def get(self, key, default=None):
        return _cache.get(key, default)

    def add(self, key, value, timeout=None):
        if key in _cache:
            return False
        _cache[key] = value
        return True

    def set(self, key, value, timeout=None):
        _cache[key] = value


dj_cache.cache = _Cache()  # type: ignore[attr-defined]
sys.modules["django.core.cache"] = dj_cache
sys.modules.setdefault("django.core", ModuleType("django.core"))
sys.modules.setdefault("django", ModuleType("django"))

# Stub redis_session so parent_assertion imports without a live Redis.
_redis_store: dict = {}
rs = ModuleType("chat_bot.redis_session")


def _redis_get(session_id, key):
    return _redis_store.get((session_id, key))


def _redis_set(session_id, key, value):
    _redis_store[(session_id, key)] = value


def _redis_delete(session_id, key):
    _redis_store.pop((session_id, key), None)


rs.redis_get = _redis_get  # type: ignore[attr-defined]
rs.redis_set = _redis_set  # type: ignore[attr-defined]
rs.redis_delete = _redis_delete  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = rs

os.environ["EVAA_PARENT_ASSERTION_SECRET"] = "test-parent-assertion-secret-key"

import jwt  # noqa: E402
import importlib  # noqa: E402

import chat_bot.Helper.parent_assertion as pa  # noqa: E402

importlib.reload(pa)

assert pa.PARENT_ASSERTION_AUDIENCE == "evaas"
assert pa.PARENT_ASSERTION_MAX_AGE_SECONDS <= 15 * 60


def _token(**overrides):
    now = int(time.time())
    claims = {
        "userGuid": "guid-1",
        "aud": pa.PARENT_ASSERTION_AUDIENCE,
        "iat": now,
        "exp": now + 300,
        "jti": f"jti-{now}-{overrides.get('jti_suffix', 'a')}",
        "practice": "practice-a",
        "botId": "bot-a",
        "email": "user@example.com",
        "firstName": "Ada",
        "lastName": "Lovelace",
        "phone": "2125551212",
    }
    claims.update(overrides)
    # Allow callers to drop keys by setting None.
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(
        claims, os.environ["EVAA_PARENT_ASSERTION_SECRET"], algorithm="HS256"
    )


_cache.clear()
ok = pa.verify_parent_assertion(
    _token(jti_suffix="ok"), practice="practice-a", bot_id="bot-a"
)
assert ok and ok.get("userGuid") == "guid-1"

# Wrong practice / bot must fail.
_cache.clear()
assert (
    pa.verify_parent_assertion(
        _token(jti_suffix="wp"), practice="other-practice", bot_id="bot-a"
    )
    is None
), "FAIL: assertion accepted for wrong practice"
assert (
    pa.verify_parent_assertion(
        _token(jti_suffix="wb"), practice="practice-a", bot_id="other-bot"
    )
    is None
), "FAIL: assertion accepted for wrong bot"

# Missing practice/bot claims must fail.
_cache.clear()
tok = _token(jti_suffix="mp", practice=None, botId=None)
assert (
    pa.verify_parent_assertion(tok, practice="practice-a", bot_id="bot-a") is None
), "FAIL: assertion without practice/bot claims accepted"

# Wrong / missing audience must fail.
_cache.clear()
assert (
    pa.verify_parent_assertion(
        _token(jti_suffix="wa", aud="other-service"),
        practice="practice-a",
        bot_id="bot-a",
    )
    is None
), "FAIL: wrong audience accepted"

# Stale iat must fail.
_cache.clear()
old = int(time.time()) - (pa.PARENT_ASSERTION_MAX_AGE_SECONDS + 30)
assert (
    pa.verify_parent_assertion(
        _token(jti_suffix="old", iat=old, exp=old + 300),
        practice="practice-a",
        bot_id="bot-a",
    )
    is None
), "FAIL: over-age assertion accepted"

# Replay of the same jti must fail.
_cache.clear()
tok = _token(jti_suffix="replay")
assert pa.verify_parent_assertion(tok, practice="practice-a", bot_id="bot-a")
assert (
    pa.verify_parent_assertion(tok, practice="practice-a", bot_id="bot-a") is None
), "FAIL: assertion jti replay accepted"

# Unsigned-request-style call without practice/bot args must fail closed.
_cache.clear()
assert pa.verify_parent_assertion(_token(jti_suffix="noparams")) is None

# Source / call-site guarantees.
src = (ROOT / "Helper" / "parent_assertion.py").read_text(
    encoding="utf-8", errors="replace"
)
code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
assert "require" in code and "iat" in code and "aud" in code
assert "jti" in code
assert "PARENT_ASSERTION_AUDIENCE" in code
assert "PARENT_ASSERTION_MAX_AGE_SECONDS" in code
assert "JWT_SECRET_KEY" not in code

views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
fn = views[
    views.find("def get_customer_id_from_details_for_evaas") : views.find(
        "\ndef ", views.find("def get_customer_id_from_details_for_evaas") + 1
    )
]
live = "\n".join(line for line in fn.splitlines() if not line.lstrip().startswith("#"))
assert "practice=practice" in live.replace(" ", "") or "practice=practice," in live
assert "bot_id=bot_id" in live.replace(" ", "")
assert live.find("verify_parent_assertion") < live.find("CB_CreateOrGetCustomer")
assert "Parent assertion missing customer demographics" in live
# Parent path must not trust unsigned body demographics as the sole source.
parent_branch = live[live.find("elif claims:") : live.find("else:")]
assert 'data.get("first_name"' not in parent_branch
assert 'data.get("phone_number"' not in parent_branch

print(
    "OK: parent assertions require aud + practice/bot + iat age + jti anti-replay"
)
