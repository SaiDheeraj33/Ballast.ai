"""Server-Sent Events: tenant-scoped live feed (optionally filtered to one execution)."""

import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, Request
from sse_starlette.sse import EventSourceResponse

from ballast.api.deps import Principal, require
from ballast.permissions import Perm
from ballast.redis_client import get_redis, tenant_channel

router = APIRouter(tags=["events"])


@router.get("/events/stream")
async def stream(
    request: Request,
    execution_id: uuid.UUID | None = None,
    principal: Principal = Depends(require(Perm.EXEC_READ)),
):
    channel = tenant_channel(str(principal.tenant_id))  # tenant isolation: you only ever subscribe to your own channel
    wanted = str(execution_id) if execution_id else None

    async def gen():
        pubsub = get_redis().pubsub()
        await pubsub.subscribe(channel)
        try:
            yield {"event": "ready", "data": json.dumps({"channel": "tenant", "execution_id": wanted})}
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg is None:
                    await asyncio.sleep(0.05)
                    continue
                try:
                    payload = json.loads(msg["data"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if wanted and payload.get("execution_id") != wanted:
                    continue
                yield {"event": payload.get("kind", "message"), "data": msg["data"]}
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()

    return EventSourceResponse(gen(), ping=15, headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})
