"""Workflow executions: start (idempotent), list/filter, inspect, live Temporal state, cancel, retry."""

import hashlib
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.config import get_settings
from ballast.events import publish
from ballast.logs import get_logger
from ballast.models import (
    ACTIVE_EXECUTION_STATUSES,
    Approval,
    Document,
    Execution,
    ExecutionEvent,
    ExecutionStep,
    IdempotencyRecord,
)
from ballast.permissions import Perm
from ballast.services.executions import (
    InputValidationError,
    create_execution,
    load_template_version,
    start_workflow,
)
from ballast.temporal_client import get_temporal_client

router = APIRouter(prefix="/executions", tags=["executions"])
log = get_logger(__name__)


class StartExecutionIn(BaseModel):
    template_key: str = Field(min_length=1, max_length=80)
    input: dict[str, Any] = Field(default_factory=dict)


async def _get_execution(db: AsyncSession, principal: Principal, execution_id: uuid.UUID) -> Execution:
    execution = (
        await db.execute(
            select(Execution).where(Execution.id == execution_id, Execution.tenant_id == principal.tenant_id)
        )
    ).scalar_one_or_none()
    if execution is None:
        raise not_found("Execution")  # identical response for "other tenant" and "missing"
    return execution


async def _try_start(db: AsyncSession, execution: Execution) -> None:
    try:
        client = await get_temporal_client()
        await start_workflow(client, db, execution)
    except Exception as exc:  # noqa: BLE001 - the reconciler will start it later
        await db.rollback()
        log.warning("execution.start_deferred", execution_id=str(execution.id), error=str(exc))


async def _start(
    db: AsyncSession, request: Request, principal: Principal, template_key: str, input_data: dict,
    idempotency_key: str | None, retry_of: uuid.UUID | None = None,
) -> tuple[Execution, bool]:
    if idempotency_key is not None and not (1 <= len(idempotency_key) <= 200):
        raise AppError(400, "invalid_idempotency_key", "Idempotency-Key must be 1-200 characters")
    request_hash = hashlib.sha256(
        json.dumps({"t": template_key, "i": input_data}, sort_keys=True, default=str).encode()
    ).hexdigest()

    if idempotency_key:
        existing = (
            await db.execute(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.tenant_id == principal.tenant_id,
                    IdempotencyRecord.scope == "execution.start",
                    IdempotencyRecord.key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing:
            if existing.request_hash != request_hash:
                raise AppError(409, "idempotency_conflict",
                               "Idempotency-Key was already used with a different request body")
            return await _get_execution(db, principal, uuid.UUID(existing.resource_id)), True

    loaded = await load_template_version(db, principal.tenant_id, template_key)
    if loaded is None:
        raise not_found("Template")
    template, version = loaded
    if not template.is_active:
        raise AppError(409, "template_inactive", "Template is deactivated")

    try:
        execution = await create_execution(
            db,
            tenant_id=principal.tenant_id,
            template=template,
            version=version,
            input_data=input_data,
            started_by_user_id=principal.user_id,
            started_by_api_key_id=principal.api_key_id,
            started_by_label=principal.label,
            idempotency_key=idempotency_key,
            retry_of_id=retry_of,
        )
    except InputValidationError as exc:
        raise AppError(422, "invalid_input", str(exc), exc.errors) from exc

    if idempotency_key:
        db.add(
            IdempotencyRecord(
                tenant_id=principal.tenant_id, scope="execution.start", key=idempotency_key,
                request_hash=request_hash, resource_id=str(execution.id),
            )
        )
    await audit(db, request, principal, "execution.start", "execution", str(execution.id),
                {"template": template_key, "version": version.version, "business_key": execution.business_key,
                 "retry_of": str(retry_of) if retry_of else None})
    try:
        await db.commit()
    except IntegrityError:
        # Concurrent request with the same Idempotency-Key won the race -> return its execution.
        await db.rollback()
        if idempotency_key:
            return await _start(db, request, principal, template_key, input_data, idempotency_key, retry_of)
        raise
    await _try_start(db, execution)
    await db.refresh(execution)
    await publish(principal.tenant_id, {"kind": "execution.created", "execution_id": str(execution.id)})
    return execution, False


@router.post("", status_code=201)
async def start_execution(
    body: StartExecutionIn,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: Principal = Depends(require(Perm.EXEC_START)),
    db: AsyncSession = Depends(get_db),
):
    execution, replayed = await _start(db, request, principal, body.template_key, body.input, idempotency_key)
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return ser.execution_summary(execution)


@router.get("")
async def list_executions(
    status: str | None = None,
    template_key: str | None = None,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require(Perm.EXEC_READ)),
    db: AsyncSession = Depends(get_db),
):
    conditions = [Execution.tenant_id == principal.tenant_id]
    if status:
        statuses = [s for s in status.split(",") if s]
        if "active" in statuses:
            statuses = [*statuses, *[s.value for s in ACTIVE_EXECUTION_STATUSES]]
        conditions.append(Execution.status.in_(statuses))
    if template_key:
        conditions.append(Execution.template_key == template_key)
    if q:
        like = f"%{q}%"
        conditions.append(or_(Execution.business_key.ilike(like), Execution.workflow_id.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(Execution).where(*conditions))).scalar_one()
    rows = (
        await db.execute(
            select(Execution).where(*conditions).order_by(Execution.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()

    # attach progress (completed steps / total) in one query
    ids = [r.id for r in rows]
    progress: dict[uuid.UUID, tuple[int, int]] = {}
    if ids:
        for exec_id, total_steps, done in (
            await db.execute(
                select(
                    ExecutionStep.execution_id,
                    func.count(),
                    func.count().filter(ExecutionStep.status.in_(["completed", "skipped", "compensated"])),
                )
                .where(ExecutionStep.execution_id.in_(ids))
                .group_by(ExecutionStep.execution_id)
            )
        ).all():
            progress[exec_id] = (done, total_steps)
    items = []
    for r in rows:
        item = ser.execution_summary(r)
        done, total_steps = progress.get(r.id, (0, 0))
        item["progress"] = {"done": done, "total": total_steps}
        items.append(item)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/{execution_id}")
async def get_execution(
    execution_id: uuid.UUID,
    principal: Principal = Depends(require(Perm.EXEC_READ)),
    db: AsyncSession = Depends(get_db),
):
    execution = await _get_execution(db, principal, execution_id)
    steps = (
        await db.execute(
            select(ExecutionStep).where(ExecutionStep.execution_id == execution.id).order_by(ExecutionStep.position)
        )
    ).scalars().all()
    approvals = (
        await db.execute(select(Approval).where(Approval.execution_id == execution.id).order_by(Approval.created_at))
    ).scalars().all()
    documents = (
        await db.execute(select(Document).where(Document.execution_id == execution.id, Document.tenant_id == principal.tenant_id))
    ).scalars().all()
    from ballast.models import TemplateVersion

    version = (
        await db.execute(
            select(TemplateVersion).where(
                TemplateVersion.template_id == execution.template_id,
                TemplateVersion.version == execution.template_version,
            )
        )
    ).scalar_one_or_none()
    retries = (
        await db.execute(
            select(Execution.id, Execution.status, Execution.created_at)
            .where(Execution.retry_of_id == execution.id, Execution.tenant_id == principal.tenant_id)
            .order_by(Execution.created_at)
        )
    ).all()
    s = get_settings()
    return {
        **ser.execution_summary(execution),
        "input": execution.input,
        "output": execution.output,
        "idempotency_key": execution.idempotency_key,
        "steps": [ser.step(st) for st in steps],
        "approvals": [ser.approval(a) for a in approvals],
        "documents": [ser.document(d) for d in documents],
        "definition": version.definition if version else None,
        "retries": [{"id": str(r[0]), "status": r[1], "created_at": r[2].isoformat()} for r in retries],
        "temporal_ui_url": f"{s.temporal_ui_url}/namespaces/{s.temporal_namespace}/workflows/{execution.workflow_id}",
    }


@router.get("/{execution_id}/events")
async def list_events(
    execution_id: uuid.UUID,
    after_id: int = 0,
    limit: int = Query(default=500, ge=1, le=2000),
    principal: Principal = Depends(require(Perm.EXEC_READ)),
    db: AsyncSession = Depends(get_db),
):
    await _get_execution(db, principal, execution_id)
    rows = (
        await db.execute(
            select(ExecutionEvent)
            .where(ExecutionEvent.execution_id == execution_id, ExecutionEvent.id > after_id)
            .order_by(ExecutionEvent.id)
            .limit(limit)
        )
    ).scalars().all()
    return {"items": [ser.event(e) for e in rows]}


@router.get("/{execution_id}/temporal")
async def temporal_state(
    execution_id: uuid.UUID,
    principal: Principal = Depends(require(Perm.EXEC_READ)),
    db: AsyncSession = Depends(get_db),
):
    """Ground truth straight from Temporal: describe + live query + event-history summary."""
    execution = await _get_execution(db, principal, execution_id)
    try:
        client = await get_temporal_client()
        handle = client.get_workflow_handle(execution.workflow_id)
        desc = await handle.describe()
        live = None
        try:
            live = await handle.query("state")
        except Exception:  # noqa: BLE001 - closed workflows may not have a worker to answer
            live = None
        counts: dict[str, int] = {}
        history_len = 0
        async for ev in handle.fetch_history_events():
            history_len += 1
            name = ev.WhichOneof("attributes") or "unknown"
            name = name.replace("_event_attributes", "")
            counts[name] = counts.get(name, 0) + 1
        return {
            "available": True,
            "workflow_id": desc.id,
            "run_id": desc.run_id,
            "status": desc.status.name if desc.status else None,
            "task_queue": desc.task_queue,
            "start_time": desc.start_time.isoformat() if desc.start_time else None,
            "close_time": desc.close_time.isoformat() if desc.close_time else None,
            "history_length": history_len,
            "history_event_counts": dict(sorted(counts.items(), key=lambda kv: -kv[1])),
            "live_state": live,
        }
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": exc.__class__.__name__, "message": str(exc)[:300]}


@router.post("/{execution_id}/cancel", status_code=202)
async def cancel_execution(
    execution_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require(Perm.EXEC_CANCEL)),
    db: AsyncSession = Depends(get_db),
):
    execution = await _get_execution(db, principal, execution_id)
    if execution.status not in ACTIVE_EXECUTION_STATUSES:
        raise AppError(409, "not_active", f"Execution is already {execution.status}")
    try:
        client = await get_temporal_client()
        await client.get_workflow_handle(execution.workflow_id).cancel()
    except Exception as exc:  # noqa: BLE001
        raise AppError(503, "temporal_unavailable", "Could not reach the workflow engine, try again") from exc
    await audit(db, request, principal, "execution.cancel", "execution", str(execution.id))
    await db.commit()
    return {"status": "cancellation_requested"}


@router.post("/{execution_id}/retry", status_code=201)
async def retry_execution(
    execution_id: uuid.UUID,
    request: Request,
    principal: Principal = Depends(require(Perm.EXEC_START)),
    db: AsyncSession = Depends(get_db),
):
    """Start a fresh execution with the same input (on the template's current version)."""
    original = await _get_execution(db, principal, execution_id)
    if original.status in ACTIVE_EXECUTION_STATUSES:
        raise AppError(409, "still_active", "Execution is still running")
    input_data = dict(original.input)
    # documents are re-linked to the new execution
    execution, _ = await _start(db, request, principal, original.template_key, input_data, None, retry_of=original.id)
    return ser.execution_summary(execution)
