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
