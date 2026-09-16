"""Platform activities: read-model projection of workflow progress and approval records."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from temporalio import activity

from ballast.db import get_sessionmaker
from ballast.events import apply_execution_update, apply_step_update, publish, record_event
from ballast.models import Approval, ApprovalStatus, ExecutionStatus


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@activity.defn(name="platform.report")
async def report(payload: dict[str, Any]) -> None:
    """Idempotent projection of a workflow event into Postgres (event_uid de-duplicates replays)."""
    tenant_id = uuid.UUID(payload["tenant_id"])
    execution_id = uuid.UUID(payload["execution_id"])
    at = _ts(payload.get("at"))
    async with get_sessionmaker()() as session:
        event = await record_event(
            session,
            tenant_id=tenant_id,
            execution_id=execution_id,
            type=payload["type"],
            message=payload["message"],
            step_id=payload.get("step_id"),
            level=payload.get("level", "info"),
            data=payload.get("data") or {},
            event_uid=payload["event_uid"],
        )
        if event is None:  # already projected (activity retry after a crash) - nothing to do
            await session.rollback()
            return

        exec_values: dict[str, Any] = {}
        ex = payload.get("execution") or {}
        for key in ("status", "output", "error", "current_step"):
            if key in ex:
                exec_values[key] = ex[key]
        if ex.get("set_started_at"):
            exec_values["started_at"] = at
        if ex.get("set_completed_at"):
            exec_values["completed_at"] = at
        await apply_execution_update(session, execution_id=execution_id, values=exec_values)

        step = payload.get("step")
        if step and payload.get("step_id"):
            step_values = {k: step[k] for k in ("status", "input", "output", "error") if k in step}
            if step.get("set_started_at"):
                step_values["started_at"] = at
            if step.get("set_completed_at"):
                step_values["completed_at"] = at
            await apply_step_update(session, execution_id=execution_id, step_id=payload["step_id"], values=step_values)
        await session.commit()

    await publish(tenant_id, event)
    await publish(
        tenant_id,
        {"kind": "execution.updated", "execution_id": str(execution_id), "status": ex.get("status")},
    )


@activity.defn(name="platform.create_approval")
async def create_approval(payload: dict[str, Any]) -> dict[str, Any]:
    tenant_id = uuid.UUID(payload["tenant_id"])
    execution_id = uuid.UUID(payload["execution_id"])
    async with get_sessionmaker()() as session:
        stmt = (
            insert(Approval)
            .values(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                execution_id=execution_id,
                step_id=payload["step_id"],
                status=ApprovalStatus.PENDING,
                required_role=payload.get("required_role", "reviewer"),
                title=payload["title"][:300],
                summary=payload.get("summary") or "",
                context=payload.get("context") or {},
                expires_at=_ts(payload.get("expires_at")),
            )
            .on_conflict_do_nothing(constraint="uq_approval_exec_step")
        )
        await session.execute(stmt)
        approval = (
            await session.execute(
                select(Approval).where(Approval.execution_id == execution_id, Approval.step_id == payload["step_id"])
            )
        ).scalar_one()
        await apply_execution_update(
            session,
            execution_id=execution_id,
            values={"status": ExecutionStatus.WAITING_APPROVAL, "current_step": payload["step_id"]},
        )
        await apply_step_update(
            session, execution_id=execution_id, step_id=payload["step_id"],
            values={"status": "waiting", "input": {"title": approval.title}},
        )
        event = await record_event(
            session,
            tenant_id=tenant_id,
            execution_id=execution_id,
            type="approval.requested",
            message=f"Human approval requested: {approval.title} (role: {approval.required_role})",
            step_id=payload["step_id"],
            level="warning",
            data={"approval_id": str(approval.id), "expires_at": payload.get("expires_at")},
            event_uid=payload["event_uid"],
        )
        await session.commit()
    if event:
        await publish(tenant_id, event)
    await publish(
        tenant_id,
        {"kind": "approval.created", "approval_id": str(approval.id), "execution_id": str(execution_id),
         "title": approval.title},
    )
    await publish(tenant_id, {"kind": "execution.updated", "execution_id": str(execution_id), "status": "waiting_approval"})
    return {"approval_id": str(approval.id)}


@activity.defn(name="platform.expire_approval")
async def expire_approval(payload: dict[str, Any]) -> None:
    async with get_sessionmaker()() as session:
        await session.execute(
            update(Approval)
            .where(
                Approval.id == uuid.UUID(payload["approval_id"]),
                Approval.tenant_id == uuid.UUID(payload["tenant_id"]),
                Approval.status == ApprovalStatus.PENDING,
            )
            .values(status=ApprovalStatus.EXPIRED, decided_by_label="system:timeout", comment="Approval timed out")
        )
        await session.commit()
    await publish(payload["tenant_id"], {"kind": "approval.updated", "approval_id": payload["approval_id"]})


PLATFORM_ACTIVITIES = [report, create_approval, expire_approval]
