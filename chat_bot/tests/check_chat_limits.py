"""Fails if chat cost/DoS guards regress."""
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[0]))

from chat_bot.Helper.chat_limits import (
    truncate_chat_input,
    trim_history,
    llm_context,
    MAX_CHAT_INPUT_CHARS,
    MAX_HISTORY_MESSAGES,
    MAX_LLM_CONTEXT_MESSAGES,
    chat_rate_limited,
    anonymous_token_rate_limited,
    client_ip_from_request,
)

assert len(truncate_chat_input("x" * (MAX_CHAT_INPUT_CHARS + 50))) == MAX_CHAT_INPUT_CHARS
hist = [{"role": "system", "content": "sys"}] + [
    {"role": "user", "content": str(i)} for i in range(100)
]
trimmed = trim_history(hist)
assert len(trimmed) <= MAX_HISTORY_MESSAGES
assert trimmed[0]["role"] == "system"
assert len(llm_context(hist)) <= MAX_LLM_CONTEXT_MESSAGES

# Minimal django.core.cache stub.
_cache: dict = {}
dj_cache = ModuleType("django.core.cache")


class _Cache:
    def get(self, key, default=None):
        return _cache.get(key, default)

    def set(self, key, value, timeout=None):
        _cache[key] = int(value)

    def add(self, key, value, timeout=None):
        if key in _cache:
            return False
        _cache[key] = int(value)
        return True

    def incr(self, key):
        if key not in _cache:
            raise ValueError("missing")
        _cache[key] = int(_cache[key]) + 1
        return _cache[key]


dj_cache.cache = _Cache()  # type: ignore[attr-defined]
sys.modules["django.core.cache"] = dj_cache
sys.modules.setdefault("django.core", ModuleType("django.core"))
sys.modules.setdefault("django", ModuleType("django"))

# Re-import after cache stub so chat_rate_limited sees it.
import importlib
import chat_bot.Helper.chat_limits as cl

importlib.reload(cl)

# Structural: counter must be atomic (add+incr), not get+set.
src = (ROOT / "Helper" / "chat_limits.py").read_text(encoding="utf-8", errors="replace")
fn = src[src.find("def _rate_limited") : src.find("def chat_rate_limited")]
assert "cache.add(" in fn and "cache.incr(" in fn, "FAIL: _rate_limited must use add+incr"
assert "cache.get(" not in fn, "FAIL: _rate_limited still uses non-atomic cache.get"

_cache.clear()
# Same IP, fresh visitor ids each turn — must still trip the IP budget.
blocked = False
for i in range(cl.MAX_CHAT_TURNS_PER_IP_PER_MINUTE + 1):
    if cl.chat_rate_limited(f"visitor-{i}", client_ip="203.0.113.9"):
        blocked = True
        break
assert blocked, "FAIL: chat_rate_limited must cap by client IP across reminted visitors"

# Concurrent bumps must not lose updates (get+set race).
_cache.clear()
import threading

errors: list[str] = []
limit = 20


def _hammer() -> None:
    for _ in range(5):
        cl._rate_limited("race:key", limit, 60)


threads = [threading.Thread(target=_hammer) for _ in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
final = int(_cache.get("race:key") or 0)
if final != 40:
    errors.append(f"atomic counter expected 40 got {final}")
# Over-limit calls must still be denied after the budget is spent.
_cache.clear()
assert not cl._rate_limited("exact:key", 3, 60)
assert not cl._rate_limited("exact:key", 3, 60)
assert not cl._rate_limited("exact:key", 3, 60)
assert cl._rate_limited("exact:key", 3, 60), "FAIL: 4th call under limit=3 should block"

_cache.clear()
# Direct IIS / FastCGI: spoofed XFF must not partition IP budgets.
import os

os.environ.pop("TRUSTED_PROXIES", None)
cl._trusted_proxy_networks.cache_clear()
req = MagicMock()
req.META = {
    "HTTP_X_FORWARDED_FOR": "198.51.100.4, 10.0.0.1",
    "REMOTE_ADDR": "203.0.113.50",
}
assert cl.client_ip_exact_from_request(req) == "203.0.113.50", (
    "FAIL: must ignore client XFF when REMOTE_ADDR is not a trusted proxy"
)
assert cl.client_ip_from_request(req) == "203.0.113.50"
# IPv6 clients share one /64 rate-limit bucket.
assert cl.rate_limit_ip_key("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == "2001:db8:1:2::/64"
assert cl.rate_limit_ip_key(
    "2001:db8:1:2:1111:2222:3333:4444"
) == cl.rate_limit_ip_key("2001:db8:1:2:aaaa:bbbb:cccc:dddd")
blocked = False
for _ in range(cl.MAX_ANON_TOKENS_PER_IP_PER_MINUTE + 1):
    if cl.anonymous_token_rate_limited(request=req):
        blocked = True
        break
assert blocked, "FAIL: anonymous token minting must be IP-throttled"

# Behind a configured trusted proxy: use the rightmost untrusted XFF hop.
os.environ["TRUSTED_PROXIES"] = "10.0.0.1/32"
cl._trusted_proxy_networks.cache_clear()
req2 = MagicMock()
req2.META = {
    "HTTP_X_FORWARDED_FOR": "198.51.100.4, 203.0.113.9, 10.0.0.1",
    "REMOTE_ADDR": "10.0.0.1",
}
assert cl.client_ip_exact_from_request(req2) == "203.0.113.9", (
    "FAIL: trusted proxy path must not take left-most attacker XFF"
)
assert cl.client_ip_from_request(req2) == "203.0.113.9"
os.environ.pop("TRUSTED_PROXIES", None)
cl._trusted_proxy_networks.cache_clear()

views = (ROOT / "views.py").read_text(encoding="utf-8", errors="replace")
chunk = views[views.find("def chatbot_view") : views.find("def chatbot_view") + 1400]
assert "chat_rate_limited" in chunk
assert "truncate_chat_input" in chunk
assert "request=request" in chunk

anon = views[views.find("class AnonymousTokenView") : views.find("class AnonymousTokenView") + 1200]
assert "anonymous_token_rate_limited" in anon
assert "429" in anon

limits_src = (ROOT / "Helper" / "chat_limits.py").read_text(
    encoding="utf-8", errors="replace"
)
assert "booking_rate_limited" in limits_src
assert "booking_contact_rate_key" in limits_src
assert "book_rate_account:" in limits_src
assert "book_rate_practice:" not in limits_src
da = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
book_start = da.find("def book_appointment_api")
book_end = da.find("\ndef ", book_start + 1)
book = da[book_start : book_end if book_end != -1 else book_start + 8000]
assert "booking_rate_limited" in book
assert "booking_contact_rate_key" in book
assert "CB_OnlineScheduling" in book
assert book.find("booking_rate_limited") < book.find("CB_OnlineScheduling")
# Tenant/contact booking budgets must not use path practice or reminted identity_id.
assert "account_id=account_id" in book.replace(" ", "")
assert 'identity.get("identity_id")' not in book
rate_call = book[book.find("booking_rate_limited") : book.find("booking_rate_limited") + 450]
assert "practice=practice" not in rate_call

# Behavioral: same contact+account shares a booking budget across identity remints.
_cache.clear()
contact = cl.booking_contact_rate_key(
    account_id="acct-1", phone="5551112222", email=""
)
assert contact == "acct-1|5551112222|"
for i in range(cl.MAX_BOOKINGS_PER_IDENTITY_PER_HOUR):
    assert not cl.booking_rate_limited(
        f"sess-book-{i}",
        account_id="acct-1",
        identity_id=contact,
        client_ip=f"198.51.100.{i + 1}",
    ), i
assert cl.booking_rate_limited(
    "sess-book-extra",
    account_id="acct-1",
    identity_id=contact,
    client_ip="203.0.113.1",
), "FAIL: OTP remint-stable contact key missing"
# Path label must not partition the tenant booking budget.
_cache.clear()
for i in range(cl.MAX_BOOKINGS_PER_PRACTICE_PER_HOUR):
    assert not cl.booking_rate_limited(
        f"sess-acct-{i}",
        account_id="acct-tenant",
        identity_id=f"contact-{i}",
        client_ip=f"198.51.100.{(i % 200) + 1}",
    ), i
assert cl.booking_rate_limited(
    "sess-acct-extra",
    account_id="acct-tenant",
    practice="fresh-path-label",
    identity_id="contact-extra",
    client_ip="203.0.113.9",
), "FAIL: path practice label bypassed account booking budget"

if errors:
    raise SystemExit("FAIL: " + "; ".join(errors))
print(
    "OK: chatbot + anonymous-token IP rate limits are atomic; "
    "IPv6 /64 + account-keyed booking capped"
)
