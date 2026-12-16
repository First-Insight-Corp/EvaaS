import os
import ssl

import redis
from dotenv import load_dotenv

load_dotenv()

# redis-py 5.x defaults ssl_check_hostname to False — pin hostname + cert
# verification so a MITM with any publicly trusted cert cannot speak Redis.
REDIS_HOST = os.getenv("REDIS_HOST", "DMTRedis.redis.cache.windows.net")

redis_client = redis.StrictRedis(
    host=REDIS_HOST,
    port=int(os.getenv("REDIS_PORT", "6380")),
    password=os.getenv("REDIS_PASSWORD", ""),
    ssl=True,
    ssl_cert_reqs=ssl.CERT_REQUIRED,
    ssl_check_hostname=True,
    db=int(os.getenv("REDIS_DB", "10")),
)
