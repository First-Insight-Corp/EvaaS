"""Fails if EVAA BotUserGuid binding has no absolute lifetime or is never cleared."""
from __future__ import annotations

import sys
import time
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

_store: dict = {}


def _redis_set(session_id, key, value, *a, **k):  # type: ignore[no-untyped-def]
    _store[(session_id, key)] = value


def _redis_get(session_id, key, *a, **k):  # type: ignore[no-untyped-def]
    return _store.get((session_id, key))


def _redis_delete(session_id, key, *a, **k):  # type: ignore[no-untyped-def]
    _store.pop((session_id, key), None)


stub = ModuleType("chat_bot.redis_session")
stub.redis_set = _redis_set  # type: ignore[attr-defined]
stub.redis_get = _redis_get  # type: ignore[attr-defined]
stub.redis_delete = _redis_delete  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

from chat_bot.Helper import parent_assertion as pa  # noqa: E402

sid = "visitor-evaa-1"
pa.bind_verified_bot_user(sid, "guid-patient-a")
assert pa.get_bound_bot_user_guid(sid) == "guid-patient-a"
assert pa.session_has_verified_bot_user(sid)

# Absolute age — Redis TTL refresh must not keep PHI history open.
binding_key = pa.BINDING_KEY.format(session_id=sid)
stale = dict(_store[(sid, binding_key)])
stale["verified_at"] = time.time() - (pa.BOT_USER_BINDING_MAX_AGE_SECONDS + 5)
_store[(sid, binding_key)] = stale
assert pa.get_bound_bot_user_guid(sid) is None, "FAIL: expired BotUserGuid still accepted"
assert (sid, binding_key) not in _store, "FAIL: expired binding not cleared"

# Legacy flag/guid without verified_at must not grant access.
_store[(sid, pa.VERIFIED_FLAG_KEY.format(session_id=sid))] = True
_store[(sid, pa.GUID_KEY.format(session_id=sid))] = "legacy-guid"
assert pa.get_bound_bot_user_guid(sid) is None, "FAIL: legacy binding still trusted"
assert (sid, pa.GUID_KEY.format(session_id=sid)) not in _store

# clear_verified_bot_user ends ownership.
pa.bind_verified_bot_user(sid, "guid-patient-b")
pa.clear_verified_bot_user(sid)
assert pa.get_bound_bot_user_guid(sid) is None

# Session-end paths must clear EVAA binding (not only OTP).
views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
for fn, needle in (
    ("end_chat", "clear_verified_bot_user(session_id)"),
    ("reset_chat_session", "clear_verified_bot_user(visitor_id)"),
    ("mark_session_complete", "clear_verified_bot_user(session_id)"),
):
    # Prefer a live def (skip commented-out earlier copies).
    idx = views.find(f"\ndef {fn}")
    if idx < 0:
        idx = views.find(f"def {fn}")
    chunk = views[idx : idx + 1200]
    live = "\n".join(
        line for line in chunk.splitlines() if not line.lstrip().startswith("#")
    )
    assert needle in live, f"FAIL: {fn} must clear EVAA BotUserGuid binding"

src = (ROOT / "Helper" / "parent_assertion.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "BOT_USER_BINDING_MAX_AGE_SECONDS" in src
assert "verified_at" in src
assert "clear_verified_bot_user" in src

print("OK: EVAA BotUserGuid binding has absolute lifetime and session-end clear")
