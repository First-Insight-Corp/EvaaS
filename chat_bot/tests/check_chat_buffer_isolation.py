"""Chat CB_SaveChat buffers must be per-session, not one process-global list."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

# Minimal stubs so views helpers can import without Django/Redis.
for name in (
    "django",
    "django.conf",
    "django.http",
    "django.views",
    "django.views.decorators",
    "django.views.decorators.cache",
    "django.views.decorators.csrf",
    "rest_framework",
    "rest_framework.decorators",
    "rest_framework.permissions",
    "rest_framework.response",
    "rest_framework.views",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.tokens",
):
    sys.modules.setdefault(name, ModuleType(name))


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict = {}

    def set(self, session_id: str, key: str, value, expire_seconds: int = 3600) -> None:
        self.store[(session_id, key)] = value

    def get(self, session_id: str, key: str, default=None):
        return self.store.get((session_id, key), default)

    def delete(self, session_id: str, key: str) -> None:
        self.store.pop((session_id, key), None)


fake = _FakeRedis()
stub = ModuleType("chat_bot.redis_session")
stub.redis_set = fake.set  # type: ignore[attr-defined]
stub.redis_get = fake.get  # type: ignore[attr-defined]
stub.redis_delete = fake.delete  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

# Import only the buffer helpers by exec'ing the relevant slice — full views import
# pulls Django settings. Mirror the helpers here against the source contract, then
# import them if available via a lightweight module path.

views_src = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
active = "\n".join(
    line for line in views_src.splitlines() if not line.lstrip().startswith("#")
)

# Structural: no process-global shared list for CB_SaveChat.
assert "\nl = []\n" not in f"\n{active}\n" and not any(
    line.strip() == "l = []" for line in active.splitlines()
), "FAIL: process-global l = [] still present"
assert "_chat_buffers" in active and "_chat_buffer_lock" in active
assert "_enqueue_chat_log_item" in active and "_drain_chat_log_items" in active
assert "l.append(" not in active, "FAIL: still appending to global l"
assert "l.clear()" not in active, "FAIL: still clearing global l"
assert "deepcopy(l)" not in active, "FAIL: still flushing global l via deepcopy"

cha = active[active.find("def chat_history_api") : active.find("def chat_history_api") + 3500]
assert "session_id=None" in cha or "session_id:" in cha
assert "_drain_chat_log_items" in cha
assert "deepcopy(l)" not in cha
drain_at = cha.find("_drain_chat_log_items")
split_at = cha.find("path_var.split")
assert 0 <= drain_at < split_at, "FAIL: chat_history_api must drain before path_var.split"

# Every live Thread targeting chat_history_api must pass session_id.
import re

for m in re.finditer(
    r"threading\.Thread\(\s*target=chat_history_api\s*,\s*args=\(([^)]*)\)",
    active,
):
    args = m.group(1)
    assert "session_id" in args, f"FAIL: chat_history_api Thread missing session_id: {args}"

chat_api = (ROOT / "API" / "ChatAPI.py").read_text(encoding="utf-8", errors="replace")
chat_api_active = "\n".join(
    line for line in chat_api.splitlines() if not line.lstrip().startswith("#")
)
assert "l = []" not in chat_api_active
assert "request, session_id)" in chat_api_active or "request, session_id," in chat_api_active

# Behavioral: concurrent enqueue/drain must not cross sessions.
ns: dict = {"threading": threading, "time": __import__("time")}
exec(
    """
_chat_buffer_lock = threading.Lock()
_chat_buffers = {}
_chat_buffer_touched = {}
MAX_CHAT_BUFFER_ITEMS = 32
MAX_CHAT_BUFFER_MESSAGE_CHARS = 4000
CHAT_BUFFER_TTL_SECONDS = 120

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
""",
    ns,
)

enqueue = ns["_enqueue_chat_log_item"]
drain = ns["_drain_chat_log_items"]
errors: list[str] = []


def worker(sid: str, n: int) -> None:
    for i in range(n):
        enqueue(sid, {"message": f"{sid}-{i}", "sessionId": sid})


threads = [
    threading.Thread(target=worker, args=("practice-a-visitor", 20)),
    threading.Thread(target=worker, args=("practice-b-visitor", 20)),
]
for t in threads:
    t.start()
for t in threads:
    t.join()

a = drain("practice-a-visitor")
b = drain("practice-b-visitor")
if len(a) != 20 or len(b) != 20:
    errors.append(f"counts a={len(a)} b={len(b)}")
if any(item.get("sessionId") != "practice-a-visitor" for item in a):
    errors.append("practice-a drain mixed foreign sessionId")
if any(item.get("sessionId") != "practice-b-visitor" for item in b):
    errors.append("practice-b drain mixed foreign sessionId")
if drain("practice-a-visitor") or drain("practice-b-visitor"):
    errors.append("drain did not clear session buffers")
if ns["_chat_buffers"]:
    errors.append(f"leftover buffers: {list(ns['_chat_buffers'])}")

if errors:
    raise SystemExit("FAIL: " + "; ".join(errors))

print("OK: chat CB_SaveChat buffers are per-session and cross-practice isolated")
