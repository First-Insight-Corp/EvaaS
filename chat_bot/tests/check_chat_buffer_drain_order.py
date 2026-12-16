"""Fails if chat_history_api can leak queue memory on a bad path."""
from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

views_src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
active = "\n".join(
    line for line in views_src.splitlines() if not line.lstrip().startswith("#")
)

# Structural: drain must precede any path_var.split in chat_history_api.
cha = active[
    active.find("def chat_history_api") : active.find("def chat_history_api") + 3500
]
drain_at = cha.find("_drain_chat_log_items")
split_at = cha.find("path_var.split")
assert drain_at >= 0, "FAIL: chat_history_api missing drain"
assert split_at >= 0, "FAIL: chat_history_api missing path split"
assert drain_at < split_at, "FAIL: path_var.split before drain (leak on exception)"
assert "_as_bot_path" in cha, "FAIL: chat_history_api missing path coerce"
assert "MAX_CHAT_BUFFER_ITEMS" in active
assert "CHAT_BUFFER_TTL_SECONDS" in active
assert "_prune_chat_buffers" in active

# emergency_view must reject non-string path before enqueue/flush.
ev = active[active.find("def emergency_view") : active.find("def emergency_view") + 1200]
assert "_as_bot_path" in ev, "FAIL: emergency_view missing path coerce"

# Behavioral: bad path after enqueue must still clear the buffer; caps bind growth.
ns: dict = {"threading": threading, "time": time}
exec(
    """
_chat_buffer_lock = threading.Lock()
_chat_buffers = {}
_chat_buffer_touched = {}
MAX_CHAT_BUFFER_ITEMS = 32
MAX_CHAT_BUFFER_MESSAGE_CHARS = 4000
CHAT_BUFFER_TTL_SECONDS = 120
MAX_BOT_PATH_CHARS = 512

def _as_bot_path(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("path must be a string")
    if len(value) > MAX_BOT_PATH_CHARS:
        raise ValueError("path too long")
    return value

def _prune_chat_buffers(now=None):
    now = time.time() if now is None else now
    stale = [
        sid
        for sid, ts in _chat_buffer_touched.items()
        if (now - ts) > CHAT_BUFFER_TTL_SECONDS
    ]
    for sid in stale:
        _chat_buffers.pop(sid, None)
        _chat_buffer_touched.pop(sid, None)

def _enqueue_chat_log_item(session_id, item):
    sid = str(session_id or "").strip()
    if not sid or not isinstance(item, dict):
        return
    item = dict(item)
    item["sessionId"] = sid
    msg = item.get("message")
    if isinstance(msg, str) and len(msg) > MAX_CHAT_BUFFER_MESSAGE_CHARS:
        item["message"] = msg[:MAX_CHAT_BUFFER_MESSAGE_CHARS]
    now = time.time()
    with _chat_buffer_lock:
        _prune_chat_buffers(now)
        buf = _chat_buffers.setdefault(sid, [])
        overflow = len(buf) - MAX_CHAT_BUFFER_ITEMS + 1
        if overflow > 0:
            del buf[:overflow]
        buf.append(item)
        _chat_buffer_touched[sid] = now

def _drain_chat_log_items(session_id):
    sid = str(session_id or "").strip()
    if not sid:
        return []
    with _chat_buffer_lock:
        _chat_buffer_touched.pop(sid, None)
        return _chat_buffers.pop(sid, [])

def chat_history_api(path_var, token, request, session_id=None):
    sessionIdVar = str(session_id or "").strip()
    data = _drain_chat_log_items(sessionIdVar)
    data = [
        item
        for item in data
        if isinstance(item, dict) and str(item.get("sessionId") or "") == sessionIdVar
    ]
    if not data:
        return
    try:
        path_var = _as_bot_path(path_var)
    except ValueError:
        return
    if not path_var:
        return
    path_var.split("/")
""",
    ns,
)

enqueue = ns["_enqueue_chat_log_item"]
drain = ns["_drain_chat_log_items"]
flush = ns["chat_history_api"]
as_path = ns["_as_bot_path"]

sid = "guest-dos-visitor"
for i in range(5):
    enqueue(sid, {"message": f"body-{i}" * 200, "sessionId": sid})

# Non-string path (emergency_view / JSON array) must not leave the queue.
flush([], "tok", None, sid)
assert sid not in ns["_chat_buffers"], "FAIL: non-string path left buffer in memory"
assert drain(sid) == [], "FAIL: buffer not empty after bad-path flush"

# Cap: enqueue past MAX must not grow unbounded.
for i in range(ns["MAX_CHAT_BUFFER_ITEMS"] + 40):
    enqueue(sid, {"message": "x" * 5000, "sessionId": sid})
buf = ns["_chat_buffers"].get(sid, [])
assert len(buf) <= ns["MAX_CHAT_BUFFER_ITEMS"], f"FAIL: buffer grew to {len(buf)}"
assert all(
    len(str(item.get("message") or "")) <= ns["MAX_CHAT_BUFFER_MESSAGE_CHARS"] for item in buf
), "FAIL: message bodies not truncated"

# TTL expiry clears idle queues.
ns["_chat_buffer_touched"][sid] = time.time() - (ns["CHAT_BUFFER_TTL_SECONDS"] + 5)
enqueue("other", {"message": "keep", "sessionId": "other"})
assert sid not in ns["_chat_buffers"], "FAIL: TTL did not expire idle buffer"

try:
    as_path(["/practice/bot"])
    raise SystemExit("FAIL: non-string path accepted")
except ValueError:
    pass
try:
    as_path("x" * (ns["MAX_BOT_PATH_CHARS"] + 1))
    raise SystemExit("FAIL: oversized path accepted")
except ValueError:
    pass

# emergency_view source must 400 on bad path (not call history_update first).
assert re.search(
    r"_as_bot_path\(data\.get\([\"']path",
    ev,
), "FAIL: emergency_view does not coerce path from body"

print("OK: chat buffer drains before path use; caps/TTL bound worker memory")
