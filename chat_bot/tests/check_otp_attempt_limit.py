"""Fails if OTP lockouts race, refill forever, or allow contact-only DoS lockout."""
from pathlib import Path
import sys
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


def _redis_hset_cas_identity(  # type: ignore[no-untyped-def]
    session_id, key, expected_identity_id, new_value, expire_seconds=3600
):
    cur = _redis_get(session_id, key)
    if not isinstance(cur, dict):
        return False
    if str(cur.get("identity_id") or "") != str(expected_identity_id):
        return False
    _redis_set(session_id, key, new_value)
    return True


stub = ModuleType("chat_bot.redis_session")
stub.redis_set = _redis_set  # type: ignore[attr-defined]
stub.redis_get = _redis_get  # type: ignore[attr-defined]
stub.redis_delete = _redis_delete  # type: ignore[attr-defined]
stub.redis_hset_cas_identity = _redis_hset_cas_identity  # type: ignore[attr-defined]
sys.modules["chat_bot.redis_session"] = stub
sys.modules.setdefault("chat_bot.redis_client", ModuleType("chat_bot.redis_client"))

dj_cache = ModuleType("django.core.cache")
_cache_data: dict = {}


class _Cache:
    def add(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        if key in _cache_data:
            return False
        _cache_data[key] = int(value)
        return True

    def incr(self, key):  # type: ignore[no-untyped-def]
        if key not in _cache_data:
            raise ValueError("missing")
        _cache_data[key] = int(_cache_data[key]) + 1
        return _cache_data[key]

    def decr(self, key):  # type: ignore[no-untyped-def]
        if key not in _cache_data:
            raise ValueError("missing")
        _cache_data[key] = int(_cache_data[key]) - 1
        return _cache_data[key]

    def get(self, key, default=None):  # type: ignore[no-untyped-def]
        return _cache_data.get(key, default)

    def set(self, key, value, timeout=None):  # type: ignore[no-untyped-def]
        _cache_data[key] = int(value)

    def delete(self, key):  # type: ignore[no-untyped-def]
        _cache_data.pop(key, None)


dj_cache.cache = _Cache()  # type: ignore[attr-defined]
sys.modules["django.core.cache"] = dj_cache
sys.modules.setdefault("django.core", ModuleType("django.core"))
sys.modules.setdefault("django", ModuleType("django"))

from chat_bot.Helper.verified_patient import (  # noqa: E402
    MAX_OTP_ATTEMPTS,
    MAX_OTP_EMAIL_PER_HOUR_GLOBAL,
    MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR,
    MAX_OTP_RECIPIENT_FAILURES,
    MAX_OTP_RECIPIENT_FAILURES_LIFETIME,
    MAX_OTP_RECIPIENT_GUESSES_HOURLY,
    MAX_OTP_SENDS,
    MAX_OTP_SENDS_PER_IP,
    MAX_OTP_SENDS_PER_SESSION,
    MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR,
    MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR,
    MAX_OTP_SMS_PER_HOUR_GLOBAL,
    MAX_OTP_SMS_PER_PRACTICE_PER_HOUR,
    OTP_CODE_DIGITS,
    OTP_RECIPIENT_FAILURE_TTL_SECONDS,
    OTP_RECIPIENT_GUESSES_HOURLY_SECONDS,
    OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS,
    OTP_RECIPIENT_LIFETIME_TTL_SECONDS,
    _otp_attempt_keys,
    _otp_recipient_guesses_hourly_key,
    _otp_recipient_ip_daily_key,
    _otp_recipient_ip_lifetime_key,
    _otp_send_global_sms_key,
    _otp_send_account_key,
    _otp_send_practice_key,
    _otp_send_shared_sms_ip_key,
    clear_otp_failures,
    generate_otp_code,
    get_otp_challenge,
    otp_code_is_well_formed,
    _norm_email,
    _email_mailbox_key,
    require_single_mailbox_email,
    otp_recipient_key,
    otp_send_blocked,
    release_otp_send_shared,
    remember_otp_challenge,
    reserve_otp_attempt,
    reserve_otp_send,
    sms_destination_allowed,
)

challenge = {
    "is_sms": False,
    "is_email": True,
    "phone": "",
    "email": "victim@example.com",
    "challenge_id": "cid-test",
    "fail_count": 0,
}
a = _otp_attempt_keys(
    "sess-1", "practice_a", challenge=challenge, client_ip="203.0.113.1"
)
assert "otp_fail_recipient_ip_daily:email:victim@example.com:203.0.113.1" in a
assert "otp_fail_code:sess-1:cid-test" in a
assert all("lifetime" not in k for k in a)
assert otp_recipient_key(challenge) == "email:victim@example.com"
# Identity form keeps plus-tags / Gmail dots; mailbox key collapses for budgets.
assert _norm_email("Victim+otp@Example.com") == "victim+otp@example.com"
assert _norm_email("u.s.er+tag@gmail.com") == "u.s.er+tag@gmail.com"
assert _email_mailbox_key("Victim+otp@Example.com") == "victim@example.com"
assert _email_mailbox_key("victim+billing@example.com") == "victim@example.com"
assert _email_mailbox_key("u.s.er+tag@gmail.com") == "user@gmail.com"
assert _email_mailbox_key("user@googlemail.com") == "user@gmail.com"
assert otp_recipient_key(
    {"is_email": True, "is_sms": False, "email": "victim+a@example.com"}
) == otp_recipient_key(
    {"is_email": True, "is_sms": False, "email": "victim@example.com"}
)
try:
    require_single_mailbox_email("victim+otp@example.com")
    raise SystemExit("FAIL: plus-alias must be rejected for OTP delivery")
except ValueError:
    pass
assert require_single_mailbox_email("Victim@Example.com") == "victim@example.com"
# Address lists / display-name forms must never become a proved OTP mailbox.
for bad in (
    "a@x.com,b@y.com",
    "a@x.com; b@y.com",
    "a@x.com b@y.com",
    "Name <a@x.com>",
    "<a@x.com>",
    "a@b@c.com",
    "a@x.com\nb@y.com",
):
    assert _norm_email(bad) == "", bad
    try:
        require_single_mailbox_email(bad)
        raise SystemExit(f"FAIL: multi/display email accepted for OTP: {bad!r}")
    except ValueError:
        pass

try:
    _otp_attempt_keys("sess-1", "p", data={"email_id": "attacker@x.com"})
    raise SystemExit("FAIL: attempt keys must require challenge")
except ValueError:
    pass

# Per-code parallel reserve still capped.
sid = "visitor-otp-1"
_store.clear()
_cache_data.clear()
remember_otp_challenge(
    sid, phone="", email="victim@example.com", is_sms=False, is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch = get_otp_challenge(sid)
assert ch is not None and ch.get("challenge_id")
allowed = 0
for _ in range(MAX_OTP_ATTEMPTS + 5):
    ok, live = reserve_otp_attempt(
        sid, "practice", challenge=ch, client_ip="198.51.100.1"
    )
    if ok:
        allowed += 1
        ch = live or ch
    else:
        break
assert allowed == MAX_OTP_ATTEMPTS
assert get_otp_challenge(sid) is None

assert MAX_OTP_RECIPIENT_FAILURES_LIFETIME < 100
assert OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS <= 30 * 24 * 60 * 60
assert OTP_RECIPIENT_LIFETIME_TTL_SECONDS == OTP_RECIPIENT_IP_LIFETIME_TTL_SECONDS
assert OTP_RECIPIENT_FAILURE_TTL_SECONDS >= 24 * 60 * 60
assert MAX_OTP_RECIPIENT_FAILURES > MAX_OTP_ATTEMPTS
assert MAX_OTP_RECIPIENT_FAILURES_LIFETIME > MAX_OTP_RECIPIENT_FAILURES
assert MAX_OTP_SMS_PER_PRACTICE_PER_HOUR >= MAX_OTP_SENDS
assert MAX_OTP_SMS_PER_HOUR_GLOBAL >= MAX_OTP_SMS_PER_PRACTICE_PER_HOUR
assert MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR >= MAX_OTP_SENDS
assert MAX_OTP_EMAIL_PER_HOUR_GLOBAL >= MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR
assert MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR < MAX_OTP_SMS_PER_PRACTICE_PER_HOUR
assert MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR < MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR
assert MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR * 3 < MAX_OTP_SMS_PER_HOUR_GLOBAL
assert MAX_OTP_RECIPIENT_GUESSES_HOURLY >= MAX_OTP_ATTEMPTS
assert OTP_RECIPIENT_GUESSES_HOURLY_SECONDS <= 60 * 60
assert OTP_CODE_DIGITS >= 6
# Guess budget must stay far below 6-digit keyspace.
assert MAX_OTP_RECIPIENT_GUESSES_HOURLY * 24 < 10 ** OTP_CODE_DIGITS // 100
assert sms_destination_allowed("+12125551212"), "FAIL: US geographic NPA must be allowed"
assert sms_destination_allowed("+14165551212"), "FAIL: Canada geographic NPA must be allowed"
assert not sms_destination_allowed("+15551234567"), "FAIL: 555 must stay blocked"
assert not sms_destination_allowed("+18005551212"), "FAIL: toll-free SMS must be blocked"
assert not sms_destination_allowed("+18095551212"), "FAIL: high-cost NANP SMS must be blocked"
# Allowlist must fail closed for Caribbean / territory overlays omitted from old denylist.
for npa in ("658", "242", "246", "670", "671", "684", "876", "787", "939"):
    assert not sms_destination_allowed(f"+1{npa}5551212"), (
        f"FAIL: non-US/CA NANP {npa} must be blocked"
    )
assert not sms_destination_allowed("+19995551212"), (
    "FAIL: unknown NPA must be fail-closed (allowlist)"
)
assert otp_code_is_well_formed(generate_otp_code())
assert not otp_code_is_well_formed("1234")
assert not otp_code_is_well_formed("1234567")

# Multi-day / decade recipient-global lockouts must stay gone.
import chat_bot.Helper.verified_patient as _vp

assert not hasattr(_vp, "MAX_OTP_RECIPIENT_FAILURES_GLOBAL")
assert not hasattr(_vp, "MAX_OTP_RECIPIENT_FAILURES_GLOBAL_ROLLING")
assert not hasattr(_vp, "MAX_OTP_RECIPIENT_FAILURES_GLOBAL_LIFETIME")
assert not hasattr(_vp, "MAX_OTP_RECIPIENT_FAILURES_CUMULATIVE")
assert not hasattr(_vp, "_otp_recipient_global_daily_key")
assert not hasattr(_vp, "_otp_recipient_global_rolling_key")
assert not hasattr(_vp, "_otp_recipient_global_lifetime_key")
assert not hasattr(_vp, "_otp_recipient_cumulative_key")
assert hasattr(_vp, "MAX_OTP_RECIPIENT_GUESSES_HOURLY")
# Recipient-wide send caps must stay gone (guest DoS against the patient).
assert not hasattr(_vp, "MAX_OTP_SENDS_PER_RECIPIENT")
assert not hasattr(_vp, "MAX_OTP_SENDS_PER_RECIPIENT_HOURLY")
assert not hasattr(_vp, "_otp_send_recipient_global_key")
assert not hasattr(_vp, "_otp_send_recipient_hourly_key")

# Attacker IP exhaustion must not alone block the owner on another IP.
_store.clear()
_cache_data.clear()
attacker = "visitor-attacker"
owner = "visitor-owner"
remember_otp_challenge(
    attacker, phone="", email="victim3@example.com", is_sms=False, is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ach = get_otp_challenge(attacker)
assert ach is not None
for _ in range(MAX_OTP_RECIPIENT_FAILURES_LIFETIME + 2):
    remember_otp_challenge(
        attacker, phone="", email="victim3@example.com", is_sms=False, is_email=True,
        bot_id="bot-1",
        account_id="acct-1",
    )
    ach = get_otp_challenge(attacker)
    reserve_otp_attempt(
        attacker, "practice", challenge=ach, client_ip="203.0.113.9"
    )

life_attacker = _otp_recipient_ip_lifetime_key(ach, "203.0.113.9")
assert int(_cache_data.get(life_attacker) or 0) >= MAX_OTP_RECIPIENT_FAILURES_LIFETIME

remember_otp_challenge(
    owner, phone="", email="victim3@example.com", is_sms=False, is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
och = get_otp_challenge(owner)
ok, _ = reserve_otp_attempt(
    owner, "practice", challenge=och, client_ip="198.51.100.50"
)
assert ok, "FAIL: owner IP locked out by single-attacker IP budget alone"
assert not otp_send_blocked(
    owner, och, client_ip="198.51.100.50"
), "FAIL: owner OTP send blocked by single-attacker IP budget"
assert otp_send_blocked(
    attacker, och, client_ip="203.0.113.9"
), "FAIL: attacker IP should remain send-blocked after burning budget"

# Rotating IPs must hit the short recipient-hourly guess budget (enumeration bound).
_store.clear()
_cache_data.clear()
sid_rot = "visitor-rot"
email = "enumerate@example.com"
allowed_rot = 0
for i in range(MAX_OTP_RECIPIENT_GUESSES_HOURLY + 20):
    remember_otp_challenge(
        sid_rot, phone="", email=email, is_sms=False, is_email=True,
        bot_id="bot-1",
        account_id="acct-1",
    )
    ch_rot = get_otp_challenge(sid_rot)
    assert ch_rot is not None
    ok, live = reserve_otp_attempt(
        sid_rot,
        "practice",
        challenge=ch_rot,
        client_ip=f"203.0.113.{(i % 250) + 1}",
    )
    if ok:
        allowed_rot += 1
        continue
    break
assert (
    allowed_rot == MAX_OTP_RECIPIENT_GUESSES_HOURLY
), (
    f"FAIL: expected {MAX_OTP_RECIPIENT_GUESSES_HOURLY} hourly recipient guesses, "
    f"got {allowed_rot}"
)
# Owner can still request a new code (send not gated by guess hourly).
remember_otp_challenge(
    "visitor-owner-rot",
    phone="",
    email=email,
    is_sms=False,
    is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
och_rot = get_otp_challenge("visitor-owner-rot")
assert not otp_send_blocked(
    "visitor-owner-rot", och_rot, client_ip="198.51.100.200"
), "FAIL: owner send blocked after third-party rotating-IP guesses"
# Validate remains capped for the short hourly window (enumeration bound).
ok, _ = reserve_otp_attempt(
    "visitor-owner-rot",
    "practice",
    challenge=och_rot,
    client_ip="198.51.100.200",
)
assert not ok, "FAIL: recipient-hourly guess cap missing across IPs"

# Denied caller-scoped guesses must not burn recipient-wide hourly budget.
_store.clear()
_cache_data.clear()
sid_burn = "visitor-burn"
email_burn = "noburn@example.com"
remember_otp_challenge(
    sid_burn,
    phone="",
    email=email_burn,
    is_sms=False,
    is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch_burn = get_otp_challenge(sid_burn)
assert ch_burn is not None
# One allowed guess establishes the hourly key, then seed caller-scoped daily
# at cap so the next reserve is refused before touching recipient-wide.
ok, live = reserve_otp_attempt(
    sid_burn, "practice", challenge=ch_burn, client_ip="203.0.113.40"
)
assert ok
ch_burn = live or ch_burn
hourly_key_burn = _otp_recipient_guesses_hourly_key(ch_burn)
assert int(_cache_data.get(hourly_key_burn) or 0) == 1
_cache_data[_otp_recipient_ip_daily_key(ch_burn, "203.0.113.40")] = (
    MAX_OTP_RECIPIENT_FAILURES
)
remember_otp_challenge(
    sid_burn,
    phone="",
    email=email_burn,
    is_sms=False,
    is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch_next = get_otp_challenge(sid_burn)
assert ch_next is not None
ok, _ = reserve_otp_attempt(
    sid_burn, "practice", challenge=ch_next, client_ip="203.0.113.40"
)
assert not ok, "FAIL: expected caller-scoped deny after seeding daily cap"
assert int(_cache_data.get(hourly_key_burn) or 0) == 1, (
    "FAIL: denied caller-scoped guess burned recipient-hourly budget"
)
# Refund path: at-cap recipient hourly must restore the counter.
_store.clear()
_cache_data.clear()
sid_ref = "visitor-href"
remember_otp_challenge(
    sid_ref,
    phone="",
    email="href@example.com",
    is_sms=False,
    is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch_ref = get_otp_challenge(sid_ref)
assert ch_ref is not None
href_key = _otp_recipient_guesses_hourly_key(ch_ref)
_cache_data[href_key] = MAX_OTP_RECIPIENT_GUESSES_HOURLY
ok, _ = reserve_otp_attempt(
    sid_ref, "practice", challenge=ch_ref, client_ip="198.51.100.77"
)
assert not ok, "FAIL: at-cap recipient hourly should deny"
assert int(_cache_data.get(href_key) or 0) == MAX_OTP_RECIPIENT_GUESSES_HOURLY, (
    "FAIL: recipient-hourly counter not refunded after deny"
)

# clear_otp_failures keeps per-IP rolling; clears daily IP + per-code + hourly recipient.
_store.clear()
_cache_data.clear()
remember_otp_challenge(
    sid, phone="", email="victim2@example.com", is_sms=False, is_email=True,
    bot_id="bot-1",
    account_id="acct-1",
)
ch = get_otp_challenge(sid)
for _ in range(3):
    ok, live = reserve_otp_attempt(
        sid, "practice", challenge=ch, client_ip="198.51.100.4"
    )
    assert ok
    ch = live or ch
life_key = _otp_recipient_ip_lifetime_key(ch, "198.51.100.4")
g_hour = _otp_recipient_guesses_hourly_key(ch)
assert int(_cache_data.get(life_key) or 0) == 3
assert int(_cache_data.get(g_hour) or 0) == 3
clear_otp_failures(sid, "practice", challenge=ch, client_ip="198.51.100.4")
assert int(_cache_data.get(life_key) or 0) == 3, "FAIL: IP rolling budget wiped on success"
assert g_hour not in _cache_data or int(_cache_data.get(g_hour) or 0) == 0, (
    "FAIL: recipient-hourly guesses not cleared on success"
)

# reserve_otp_send must consume budget before CB_SendOTP (no check-then-record race).
_store.clear()
_cache_data.clear()
send_ch = {
    "is_sms": True,
    "is_email": False,
    "phone": "2121112222",
    "email": "",
}
for _ in range(MAX_OTP_SENDS):
    assert reserve_otp_send("sess-send", send_ch, client_ip="203.0.113.77")
assert not reserve_otp_send(
    "sess-send", send_ch, client_ip="203.0.113.77"
), "FAIL: concurrent-style sends exceeded MAX_OTP_SENDS after reservation"

# Guests who know a contact must not exhaust a recipient-wide send budget that
# blocks the patient on another IP. Caller-scoped recipient+IP still bounds one source.
_store.clear()
_cache_data.clear()
send_victim = {
    "is_sms": True,
    "is_email": False,
    "phone": "2123334444",
    "email": "",
}
for i in range(MAX_OTP_SENDS):
    assert reserve_otp_send(
        f"sess-r-{i}",
        send_victim,
        client_ip="198.51.100.1",
        account_id="account-a",
    ), i
assert not reserve_otp_send(
    "sess-r-extra",
    send_victim,
    client_ip="198.51.100.1",
    account_id="account-a",
), "FAIL: recipient+IP OTP send cap missing"
# Owner (or any other IP) can still request a code for the same contact.
assert reserve_otp_send(
    "sess-owner",
    send_victim,
    client_ip="203.0.113.55",
    account_id="account-a",
), "FAIL: other IP blocked after attacker burned recipient+IP (recipient-wide DoS)"

# Email tenant/global counters are soft — multi-IP traffic past the old hard
# watermark must not 429 every patient of the practice.
_store.clear()
_cache_data.clear()
email_ips = (
    MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR // MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR
) + 2
email_n = 0
for ip_i in range(email_ips):
    for j in range(MAX_OTP_SHARED_EMAIL_PER_IP_PER_HOUR):
        assert reserve_otp_send(
            f"sess-e-{ip_i}-{j}",
            {
                "is_sms": False,
                "is_email": True,
                "phone": "",
                "email": f"user{email_n}@example.com",
            },
            client_ip=f"198.51.100.{(ip_i % 200) + 1}",
            account_id="account-email",
        ), (ip_i, j)
        email_n += 1
assert reserve_otp_send(
    "sess-e-extra",
    {
        "is_sms": False,
        "is_email": True,
        "phone": "",
        "email": "extra@example.com",
    },
    client_ip="203.0.113.44",
    account_id="account-email",
), "FAIL: soft tenant email counter still fail-closes multi-IP traffic"

# Plus-tag aliases of one mailbox must share the recipient+IP send budget
# (otp_recipient_key uses _email_mailbox_key even when identity forbids + at send).
_store.clear()
_cache_data.clear()
victim_mailbox = "floodtarget@example.com"
alias_ip = "198.51.100.10"
for i in range(MAX_OTP_SENDS):
    tagged = f"floodtarget+tag{i}@example.com"
    assert _email_mailbox_key(tagged) == victim_mailbox, tagged
    assert reserve_otp_send(
        f"sess-alias-{i}",
        {
            "is_sms": False,
            "is_email": True,
            "phone": "",
            "email": tagged,
        },
        client_ip=alias_ip,
        account_id="account-alias",
    ), i
assert not reserve_otp_send(
    "sess-alias-extra",
    {
        "is_sms": False,
        "is_email": True,
        "phone": "",
        "email": "floodtarget+other@example.com",
    },
    client_ip=alias_ip,
    account_id="account-alias",
), "FAIL: plus-tag aliases got separate recipient+IP OTP send budgets"
# Different IP must not be locked out by alias exhaustion on another IP.
assert reserve_otp_send(
    "sess-alias-other-ip",
    {
        "is_sms": False,
        "is_email": True,
        "phone": "",
        "email": "floodtarget@example.com",
    },
    client_ip="203.0.113.55",
    account_id="account-alias",
), "FAIL: other IP blocked after alias recipient+IP exhaustion"

# Rotating recipients on one IP hits the per-IP shared SMS cap (cannot drain tenant).
_store.clear()
_cache_data.clear()
for i in range(MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR):
    ch_i = {
        "is_sms": True,
        "is_email": False,
        "phone": f"212000{i:04d}"[-10:],
        "email": "",
    }
    assert reserve_otp_send(
        f"sess-{i}", ch_i, client_ip="203.0.113.88", account_id="account-b"
    ), i
assert not reserve_otp_send(
    "sess-extra",
    {"is_sms": True, "is_email": False, "phone": "2129998888", "email": ""},
    client_ip="203.0.113.88",
    account_id="account-b",
), "FAIL: per-IP shared SMS cap missing for rotating recipients"
# Short-window IP cap still exists alongside the hourly shared contribution cap.
assert MAX_OTP_SENDS_PER_IP >= MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR

# Blocked / high-cost SMS destinations must not consume a send slot.
_store.clear()
_cache_data.clear()
assert not reserve_otp_send(
    "sess-premium",
    {"is_sms": True, "is_email": False, "phone": "+18005551212", "email": ""},
    client_ip="203.0.113.10",
    account_id="account-c",
), "FAIL: premium/toll-free SMS destination accepted"

# Tenant/global SMS counters must not fail-close: a handful of IPs each at the
# per-IP shared cap would otherwise lock every patient of the practice (429).
_store.clear()
_cache_data.clear()
ips_needed = (
    MAX_OTP_SMS_PER_PRACTICE_PER_HOUR // MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR
) + 2
send_n = 0
for ip_i in range(ips_needed):
    for j in range(MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR):
        assert reserve_otp_send(
            f"sess-multi-{ip_i}-{j}",
            {
                "is_sms": True,
                "is_email": False,
                "phone": f"2121{send_n:06d}"[-10:],
                "email": "",
            },
            client_ip=f"198.51.100.{(ip_i % 200) + 1}",
            account_id="account-budget",
        ), (ip_i, j)
        send_n += 1
assert (
    int(_cache_data.get(_otp_send_account_key("account-budget")) or 0)
    > MAX_OTP_SMS_PER_PRACTICE_PER_HOUR
), "FAIL: expected soft tenant counter to exceed old hard watermark"
# A fresh IP must still send — tenant/global are not deny gates.
assert reserve_otp_send(
    "sess-p-extra",
    {"is_sms": True, "is_email": False, "phone": "2128887777", "email": ""},
    client_ip="203.0.113.99",
    account_id="account-budget",
), "FAIL: tenant SMS soft counter still fail-closes multi-IP traffic"
# Soft metrics stay keyed on accountId (path label alone must not fork counters).
assert reserve_otp_send(
    "sess-p-relabel",
    {"is_sms": True, "is_email": False, "phone": "2128886666", "email": ""},
    client_ip="203.0.113.98",
    account_id="account-budget",
    practice="brand-new-path-label",
), "FAIL: path practice label blocked a fresh IP after soft tenant bump"

# One IP must not be able to exhaust the tenant/global shared SMS budget alone.
_store.clear()
_cache_data.clear()
for i in range(MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR):
    assert reserve_otp_send(
        f"sess-ipshare-{i}",
        {
            "is_sms": True,
            "is_email": False,
            "phone": f"212300{i:04d}"[-10:],
            "email": "",
        },
        client_ip="203.0.113.66",
        account_id="account-ipshare",
    ), i
assert not reserve_otp_send(
    "sess-ipshare-extra",
    {"is_sms": True, "is_email": False, "phone": "2123009999", "email": ""},
    client_ip="203.0.113.66",
    account_id="account-ipshare",
), "FAIL: one IP drained shared SMS beyond per-IP shared cap"
assert (
    int(_cache_data.get(_otp_send_account_key("account-ipshare")) or 0)
    == MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR
), "FAIL: per-IP shared deny still burned tenant SMS budget"
# A different IP can still use the remaining tenant budget.
assert reserve_otp_send(
    "sess-ipshare-other",
    {"is_sms": True, "is_email": False, "phone": "2123010001", "email": ""},
    client_ip="198.51.100.66",
    account_id="account-ipshare",
), "FAIL: other IP blocked after one source hit shared IP cap"

# Failed CB_SendOTP must release tenant/global shared budgets.
_store.clear()
_cache_data.clear()
fail_ch = {
    "is_sms": True,
    "is_email": False,
    "phone": "2123020002",
    "email": "",
}
assert reserve_otp_send(
    "sess-fail-release",
    fail_ch,
    client_ip="203.0.113.77",
    account_id="account-fail",
)
assert int(_cache_data.get(_otp_send_account_key("account-fail")) or 0) == 1
assert int(_cache_data.get(_otp_send_global_sms_key()) or 0) == 1
release_otp_send_shared(
    fail_ch, account_id="account-fail", client_ip="203.0.113.77"
)
assert int(_cache_data.get(_otp_send_account_key("account-fail")) or 0) == 0, (
    "FAIL: release_otp_send_shared did not refund tenant SMS budget"
)
assert int(_cache_data.get(_otp_send_global_sms_key()) or 0) == 0, (
    "FAIL: release_otp_send_shared did not refund global SMS budget"
)
assert int(_cache_data.get(_otp_send_shared_sms_ip_key("203.0.113.77")) or 0) == 0, (
    "FAIL: release_otp_send_shared did not refund per-IP shared contribution"
)

# Denied caller-scoped requests must not burn shared account/global budgets.
_store.clear()
_cache_data.clear()
shared_phone = {
    "is_sms": True,
    "is_email": False,
    "phone": "2124443333",
    "email": "",
}
# Exhaust this session's send budget (caller-scoped).
for i in range(MAX_OTP_SENDS_PER_SESSION):
    # Rotate recipient so recipient+IP caps do not trip first.
    ch_sess = {
        "is_sms": True,
        "is_email": False,
        "phone": f"212200{i:04d}"[-10:],
        "email": "",
    }
    assert reserve_otp_send(
        "sess-drain", ch_sess, client_ip="203.0.113.11", account_id="account-shared"
    ), i
account_before = int(_cache_data.get(_otp_send_account_key("account-shared")) or 0)
global_before = int(_cache_data.get(_otp_send_global_sms_key()) or 0)
# Further attempts from the same exhausted session must be denied without
# consuming shared counters (different recipient so recipient+IP is fresh).
assert not reserve_otp_send(
    "sess-drain",
    shared_phone,
    client_ip="203.0.113.11",
    account_id="account-shared",
), "FAIL: exhausted session should be denied"
assert int(_cache_data.get(_otp_send_account_key("account-shared")) or 0) == account_before, (
    "FAIL: denied session request burned account SMS budget"
)
assert int(_cache_data.get(_otp_send_global_sms_key()) or 0) == global_before, (
    "FAIL: denied session request burned global SMS budget"
)
# Refund path: per-IP shared over-cap must restore shared contribution + soft metrics.
_store.clear()
_cache_data.clear()
pre = {"is_sms": True, "is_email": False, "phone": "2127776666", "email": ""}
_cache_data[_otp_send_shared_sms_ip_key("198.51.100.9")] = (
    MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR
)
assert not reserve_otp_send(
    "sess-refund", pre, client_ip="198.51.100.9", account_id="account-refund"
), "FAIL: at-cap per-IP shared SMS should deny"
assert int(_cache_data.get(_otp_send_shared_sms_ip_key("198.51.100.9")) or 0) == (
    MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR
), "FAIL: per-IP shared counter not refunded after deny"
assert int(_cache_data.get(_otp_send_account_key("account-refund")) or 0) == 0, (
    "FAIL: soft tenant counter left elevated after per-IP shared deny refund"
)
assert int(_cache_data.get(_otp_send_global_sms_key()) or 0) == 0, (
    "FAIL: soft global counter left elevated after per-IP shared deny refund"
)
# Soft tenant watermark alone must not deny a fresh IP.
_cache_data[_otp_send_account_key("account-refund")] = MAX_OTP_SMS_PER_PRACTICE_PER_HOUR
assert reserve_otp_send(
    "sess-refund-soft",
    {"is_sms": True, "is_email": False, "phone": "2127776555", "email": ""},
    client_ip="198.51.100.10",
    account_id="account-refund",
), "FAIL: soft tenant watermark still fail-closes OTP sends"

src = (ROOT / "DataAccess" / "AppointmentDA.py").read_text(encoding="utf-8", errors="replace")
send = src[src.find("def send_otp_api") : src.find("def validate_otp_api")]
assert "reserve_otp_send" in send
assert "release_otp_send_shared" in send
assert "record_otp_send" not in send
assert "request=request" in send
assert send.find("reserve_otp_send(") < send.find('f"{base_url}CB_SendOTP"')
assert "generate_otp_code()" in send
assert '"userOTP": ""' not in send and "'userOTP': ''" not in send
# Tenant OTP budgets must use vendor accountId, not path.split practice label.
assert "account_id=account_id" in send.replace(" ", "")
assert send.find("accountId") < send.find("reserve_otp_send(")
assert "practice=practice" not in send[send.find("reserve_otp_send") : send.find("reserve_otp_send") + 200]
# Failed sends must refund shared tenant/global budgets.
assert send.find("CB_SendOTP") < send.find("release_otp_send_shared")

val_start = src.find("def validate_otp_api")
val_end = src.find("\ndef ", val_start + 1)
val = src[val_start : val_end if val_end != -1 else val_start + 5000]
assert "reserve_otp_attempt" in val
assert "request=request" in val
assert "otp_code_is_well_formed" in val
assert val.find("otp_code_is_well_formed") < val.find("reserve_otp_attempt(")
assert val.find("reserve_otp_attempt(") < val.find('f"{base_url}CB_ValidateOTP"')

vp = (ROOT / "Helper" / "verified_patient.py").read_text(encoding="utf-8", errors="replace")
code = "\n".join(line for line in vp.splitlines() if not line.lstrip().startswith("#"))
assert "otp_fail_recipient_ip_lifetime:" in code
assert "otp_fail_recipient_hourly:" in code
assert "otp_fail_recipient_daily:" not in code
assert "otp_fail_recipient_rolling:" not in code
assert "otp_fail_recipient_cumulative:" not in code
assert "otp_fail_recipient_lifetime:" not in code
assert "MAX_OTP_RECIPIENT_FAILURES_GLOBAL" not in code
assert "MAX_OTP_RECIPIENT_FAILURES_CUMULATIVE" not in code
assert "10 * 365" not in code and "10*365" not in code
assert "otp_send_recipient:" not in code
assert "otp_send_recipient_hourly:" not in code
assert "otp_send_account:" in code
assert "otp_send_practice:" not in code
assert "otp_send_sms_global" in code
assert "otp_send_email_account:" in code
assert "otp_send_email_practice:" not in code
assert "otp_send_email_global" in code
assert "otp_send_shared_sms_ip:" in code
assert "otp_send_shared_email_ip:" in code
assert "MAX_OTP_SENDS_PER_RECIPIENT" not in code
assert "MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR" in code
assert "MAX_OTP_RECIPIENT_GUESSES_HOURLY" in code
assert "OTP_CODE_DIGITS" in code
assert "def reserve_otp_send" in code
assert "def release_otp_send_shared" in code
assert "def _decr_counter" in code
assert "def generate_otp_code" in code
assert "def sms_destination_allowed" in code
assert "_ALLOWED_US_CA_NANP_NPA" in code
assert "_BLOCKED_NANP_NPA" not in code
assert "in_ALLOWED_US_CA_NANP_NPA" in code.replace(" ", "")
assert "_BLOCKED_NANP_NPA" not in code
assert "otp_send_ip:" in code
assert "clear_otp_challenge(session_id)" in code
# Rate-limit mailbox key strips +tags / Gmail dots; identity _norm_email must not.
norm_fn = code[code.find("def _norm_email") : code.find("def _email_mailbox_key")]
norm_compact = norm_fn.replace(" ", "")
assert 'split("+",1)' not in norm_compact and "split('+',1)" not in norm_compact
assert "replace(\".\",\"\")" not in norm_compact and "replace('.', '')" not in norm_fn.replace(
    " ", ""
)
mbox_fn = code[
    code.find("def _email_mailbox_key") : code.find("def require_single_mailbox_email")
]
mbox_compact = mbox_fn.replace(" ", "")
assert 'split("+",1)' in mbox_compact or "split('+',1)" in mbox_compact
assert "gmail.com" in mbox_fn
assert "def require_single_mailbox_email" in code
assert "require_single_mailbox_email" in code[
    code.find("def select_single_otp_channel") : code.find("def remember_otp_challenge")
]
assert "require_single_mailbox_email" in code[
    code.find("def remember_otp_challenge") : code.find("def get_otp_challenge")
]
# Shared budgets must not be bumped before caller-scoped checks.
fn = code[code.find("def reserve_otp_send") : code.find("def record_otp_send")]
assert fn.find("_otp_send_session_key") < fn.find("_otp_send_account_key")
assert fn.find("_otp_send_ip_global_key") < fn.find("_otp_send_account_key")
assert fn.find("_otp_send_shared_sms_ip_key") < fn.find("_otp_send_account_key")
assert "_otp_send_recipient_global_key" not in fn
assert "_otp_send_recipient_hourly_key" not in fn
assert "_decr_counter" in fn
att = code[code.find("def reserve_otp_attempt") : code.find("def record_otp_failure")]
assert att.find("_otp_recipient_ip_daily_key") < att.find(
    "_otp_recipient_guesses_hourly_key"
)
assert att.find("_otp_code_failure_key") < att.find(
    "_otp_recipient_guesses_hourly_key"
)
assert "_decr_counter" in att
# Tenant/global must not appear as deny comparisons in reserve_otp_send.
fn_deny = fn[
    fn.find("shared_denied") : fn.find("return True", fn.find("shared_denied"))
]
assert "MAX_OTP_SMS_PER_PRACTICE_PER_HOUR" not in fn_deny
assert "MAX_OTP_SMS_PER_HOUR_GLOBAL" not in fn_deny
assert "MAX_OTP_EMAIL_PER_PRACTICE_PER_HOUR" not in fn_deny
assert "MAX_OTP_EMAIL_PER_HOUR_GLOBAL" not in fn_deny
assert "MAX_OTP_SHARED_SMS_PER_IP_PER_HOUR" in fn_deny
print(
    "OK: OTP uses 6-digit keyspace + caller-scoped send/guess caps + "
    "per-IP shared caps; tenant/global are soft metrics only; "
    "no recipient-wide send DoS; release on send fail"
)
