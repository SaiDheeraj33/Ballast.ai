from functools import lru_cache

from redis.asyncio import Redis

from ballast.config import get_settings


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True, health_check_interval=30)


def tenant_channel(tenant_id: str) -> str:
    return f"ballast:tenant:{tenant_id}"
