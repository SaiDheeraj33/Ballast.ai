"""Shared Temporal client factory with connection retry."""

import asyncio

from temporalio.client import Client

from ballast.config import get_settings
from ballast.logs import get_logger

log = get_logger(__name__)

_client: Client | None = None
_lock = asyncio.Lock()


async def connect_temporal(max_wait_s: float = 120.0) -> Client:
    s = get_settings()
    delay, waited = 1.0, 0.0
    while True:
        try:
            client = await Client.connect(s.temporal_host, namespace=s.temporal_namespace)
            log.info("temporal.connected", host=s.temporal_host, namespace=s.temporal_namespace)
            return client
        except Exception as exc:  # noqa: BLE001
            if waited >= max_wait_s:
                raise
            log.warning("temporal.connect_retry", error=str(exc), retry_in=delay)
            await asyncio.sleep(delay)
            waited += delay
            delay = min(delay * 2, 10)


async def get_temporal_client(max_wait_s: float = 5.0) -> Client:
    global _client
    if _client is not None:
        return _client
    async with _lock:
        if _client is None:
            _client = await connect_temporal(max_wait_s=max_wait_s)
    return _client
