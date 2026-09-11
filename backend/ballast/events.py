"""Execution event log + real-time fan-out (Postgres is the source of truth, Redis pub/sub is the bus)."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.logs import get_logger
from ballast.models import Execution, ExecutionEvent, ExecutionStep
from ballast.redis_client import get_redis, tenant_channel

log = get_logger(__name__)


def _json_default(value: Any) -> str:
    if isinstance(value, datetime | uuid.UUID):
        return str(value)
    return repr(value)


async def publish(tenant_id: str | uuid.UUID, payload: dict[str, Any]) -> None:
    """Best-effort publish; consumers re-sync from the DB, so a missed message is never data loss."""
    try:
        await get_redis().publish(tenant_channel(str(tenant_id)), json.dumps(payload, default=_json_default))
    except Exception as exc:  # noqa: BLE001
        log.warning("events.publish_failed", error=str(exc))


async def record_event(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    execution_id: uuid.UUID,
    type: str,
    message: str,
    step_id: str | None = None,
    level: str = "info",
    data: dict[str, Any] | None = None,
    event_uid: str | None = None,
) -> dict[str, Any] | None:
    """Insert an event exactly once (event_uid is the idempotency key). Returns the event payload or None."""
    uid = event_uid or uuid.uuid4().hex
    stmt = (
        insert(ExecutionEvent)
        .values(
            event_uid=uid,
            tenant_id=tenant_id,
            execution_id=execution_id,
            type=type,
            step_id=step_id,
            level=level,
            message=message,
            data=json.loads(json.dumps(data or {}, default=_json_default)),
        )
        .on_conflict_do_nothing(index_elements=["event_uid"])
        .returning(ExecutionEvent.id, ExecutionEvent.created_at)
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        return None
    return {
        "kind": "execution.event",
        "id": row.id,
        "execution_id": str(execution_id),
        "type": type,
        "step_id": step_id,
        "level": level,
        "message": message,
        "data": data or {},
        "created_at": row.created_at.isoformat() if row.created_at else datetime.now(UTC).isoformat(),
    }


async def apply_step_update(
    session: AsyncSession, *, execution_id: uuid.UUID, step_id: str, values: dict[str, Any]
) -> None:
    values = {k: v for k, v in values.items() if v is not None or k in ("error",)}
    if not values:
        return
    await session.execute(
        update(ExecutionStep)
        .where(ExecutionStep.execution_id == execution_id, ExecutionStep.step_id == step_id)
        .values(**values)
    )


async def apply_execution_update(session: AsyncSession, *, execution_id: uuid.UUID, values: dict[str, Any]) -> None:
    if values:
        await session.execute(update(Execution).where(Execution.id == execution_id).values(**values))
