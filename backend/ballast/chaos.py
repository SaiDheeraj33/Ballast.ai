"""Chaos engineering controls shared by the API, workers and mock services (state lives in Redis)."""

import json
from typing import Any

from ballast.redis_client import get_redis

SERVICES = ("crm", "kyc", "core", "notify", "erp", "payer")
CHAOS_KEY = "chaos:services"
CRASH_KEY = "chaos:crash_worker"

DEFAULT_SERVICE_CHAOS: dict[str, Any] = {
    "failure_rate": 0.0,  # probability of an HTTP 503 before doing any work
    "commit_then_fail_rate": 0.0,  # do the work, then return 503 -> the client retries (idempotency test)
    "latency_ms": 0,
    "fail_next": 0,  # deterministic: fail the next N calls
    "timeout_rate": 0.0,  # hang longer than the client timeout
}


async def get_service_chaos() -> dict[str, dict[str, Any]]:
    raw = await get_redis().hgetall(CHAOS_KEY)
    result = {}
    for svc in SERVICES:
        cfg = dict(DEFAULT_SERVICE_CHAOS)
        if svc in raw:
            try:
                cfg.update(json.loads(raw[svc]))
            except json.JSONDecodeError:
                pass
        result[svc] = cfg
    return result


async def set_service_chaos(service: str, values: dict[str, Any]) -> dict[str, Any]:
    if service not in SERVICES:
        raise ValueError(f"Unknown service '{service}'")
    current = (await get_service_chaos())[service]
    current.update({k: v for k, v in values.items() if k in DEFAULT_SERVICE_CHAOS})
    await get_redis().hset(CHAOS_KEY, service, json.dumps(current))
    return current


async def decrement_fail_next(service: str) -> bool:
    """Atomically consume one 'fail_next' token. Returns True if this call should fail."""
    script = """
    local raw = redis.call('HGET', KEYS[1], ARGV[1])
    if not raw then return 0 end
    local cfg = cjson.decode(raw)
    local n = tonumber(cfg['fail_next'] or 0)
    if n > 0 then
      cfg['fail_next'] = n - 1
      redis.call('HSET', KEYS[1], ARGV[1], cjson.encode(cfg))
      return 1
    end
    return 0
    """
    return bool(await get_redis().eval(script, 1, CHAOS_KEY, service))


async def reset_chaos() -> None:
    await get_redis().delete(CHAOS_KEY, CRASH_KEY)


async def arm_worker_crash(action: str) -> None:
    """The next worker that starts an activity matching ``action`` ('*' = any) will hard-crash."""
    await get_redis().set(CRASH_KEY, action, ex=600)


async def get_armed_crash() -> str | None:
    return await get_redis().get(CRASH_KEY)


async def consume_crash_if_matches(action: str) -> bool:
    target = await get_redis().get(CRASH_KEY)
    if target and (target == "*" or target == action or action.startswith(target.rstrip("*"))):
        # GETDEL-style compare-and-delete so exactly one worker crashes
        deleted = await get_redis().delete(CRASH_KEY)
        return bool(deleted)
    return False
