# chatBot/utils/redis_session.py

import json
from .redis_client import redis_client  # import your existing client

def redis_set(session_id: str, key: str, value, expire_seconds: int = 3600):
    """Set a session value in Redis."""
    redis_key = f"session:{session_id}"
    redis_client.hset(redis_key, key, json.dumps(value))
    redis_client.expire(redis_key, expire_seconds)

def redis_get(session_id: str, key: str, default=None):
    """Get a session value from Redis."""
    redis_key = f"session:{session_id}"
    raw = redis_client.hget(redis_key, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw

def redis_delete(session_id: str, key: str):
    """Delete a specific key in the Redis session."""
    redis_key = f"session:{session_id}"
    redis_client.hdel(redis_key, key)

def redis_clear_session(session_id: str):
    """Delete the entire session."""
    redis_key = f"session:{session_id}"
    redis_client.delete(redis_key)


def redis_hset_cas_identity(
    session_id: str,
    key: str,
    expected_identity_id: str,
    new_value: dict,
    expire_seconds: int = 3600,
) -> bool:
    """
    Atomically replace a JSON hash field only if its identity_id still matches.

    Prevents bind_verified_patient from writing patient_id onto a newer identity
    that replaced the one used for lookup (WATCH/MULTI CAS).
    """
    from redis.exceptions import WatchError

    redis_key = f"session:{session_id}"
    expected = str(expected_identity_id or "")
    if not expected:
        return False
    payload = json.dumps(new_value)
    while True:
        try:
            with redis_client.pipeline() as pipe:
                pipe.watch(redis_key)
                raw = pipe.hget(redis_key, key)
                if raw is None:
                    pipe.unwatch()
                    return False
                try:
                    current = json.loads(raw)
                except (TypeError, ValueError, json.JSONDecodeError):
                    pipe.unwatch()
                    return False
                if not isinstance(current, dict):
                    pipe.unwatch()
                    return False
                if str(current.get("identity_id") or "") != expected:
                    pipe.unwatch()
                    return False
                pipe.multi()
                pipe.hset(redis_key, key, payload)
                pipe.expire(redis_key, expire_seconds)
                pipe.execute()
                return True
        except WatchError:
            continue
