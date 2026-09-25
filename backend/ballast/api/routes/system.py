"""Health probes (liveness / readiness), component status, worker fleet, Prometheus metrics."""

import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from temporalio.api.enums.v1 import TaskQueueType
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

from ballast import __version__
from ballast.ai.providers import provider_health
from ballast.api.deps import Principal, require
from ballast.config import get_settings
from ballast.db import get_engine
from ballast.permissions import Perm
from ballast.redis_client import get_redis
from ballast.temporal_client import get_temporal_client

router = APIRouter(tags=["system"])


async def _timed(coro) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        detail = await coro
        return {"ok": True, "latency_ms": round((time.perf_counter() - t0) * 1000, 1), **(detail or {})}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{exc.__class__.__name__}: {str(exc)[:160]}"}


async def _db() -> dict:
    async with get_engine().connect() as conn:
        await conn.execute(text("SELECT 1"))
    return {}


async def _redis() -> dict:
    await get_redis().ping()
    return {}


async def _temporal() -> dict:
    client = await get_temporal_client()
    await client.service_client.check_health()
    return {"namespace": get_settings().temporal_namespace}


async def _mock() -> dict:
    async with httpx.AsyncClient(timeout=3) as c:
        r = await c.get(get_settings().mock_services_url.rstrip("/") + "/health")
        r.raise_for_status()
    return {}


@router.get("/health/live")
async def live():
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(response: Response):
    checks = {"database": await _timed(_db()), "redis": await _timed(_redis())}
    ok = all(c["ok"] for c in checks.values())
    response.status_code = 200 if ok else 503
    return {"status": "ready" if ok else "degraded", "checks": checks}


async def _pollers(queue: str, kind: TaskQueueType.ValueType) -> list[dict[str, Any]]:
    client = await get_temporal_client()
    resp = await client.workflow_service.describe_task_queue(
        DescribeTaskQueueRequest(
            namespace=get_settings().temporal_namespace,
            task_queue=TaskQueue(name=queue),
            task_queue_type=kind,
        )
    )
    return [
        {"identity": p.identity, "last_access": p.last_access_time.ToDatetime().isoformat() + "Z"
         if p.HasField("last_access_time") else None}
        for p in resp.pollers
    ]


@router.get("/system/status")
async def status(principal: Principal = Depends(require(Perm.SYSTEM_READ))):
    s = get_settings()
    components = {
        "api": {"ok": True, "version": __version__, "env": s.env},
        "database": await _timed(_db()),
        "redis": await _timed(_redis()),
        "temporal": await _timed(_temporal()),
        "sandbox_systems": await _timed(_mock()),
        "llm": await provider_health(),
    }
    workers: dict[str, Any] = {}
    for label, queue, kind in (
        ("workflow_workers", s.task_queue_main, TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW),
        ("integration_workers", s.task_queue_main, TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY),
        ("ai_workers", s.task_queue_ai, TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY),
    ):
        try:
            workers[label] = {"queue": queue, "pollers": await _pollers(queue, kind)}
        except Exception as exc:  # noqa: BLE001
            workers[label] = {"queue": queue, "pollers": [], "error": exc.__class__.__name__}
    return {
        "components": components,
        "workers": workers,
        "temporal_ui_url": s.temporal_ui_url,
        "config": {"llm_provider": s.llm_provider, "llm_fallback": s.llm_fallback,
                   "ollama_model": s.ollama_model if s.llm_provider == "ollama" else None,
                   "task_queues": {"main": s.task_queue_main, "ai": s.task_queue_ai}},
    }


@router.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
