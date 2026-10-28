import os
import redis
from dotenv import load_dotenv

load_dotenv()

redis_client = redis.StrictRedis(
    host='DMTRedis.redis.cache.windows.net',
    port=6380,
    password=os.getenv("REDIS_PASSWORD", ""),
    ssl=True,
    db=10
)
