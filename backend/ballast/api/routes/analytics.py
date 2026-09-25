"""Operational analytics for the dashboard (computed with SQL aggregates on the read model)."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Float, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api.deps import Principal, get_db, require
from ballast.models import Approval, Execution, ExecutionEvent, ExecutionStep
from ballast.permissions import Perm

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview")
async def overview(
    days: int = Query(default=7, ge=1, le=90),
    principal: Principal = Depends(require(Perm.EXEC_READ)),
    db: AsyncSession = Depends(get_db),
):
    tid = principal.tenant_id
    since = datetime.now(UTC) - timedelta(days=days)
    base = [Execution.tenant_id == tid, Execution.created_at >= since]

    by_status = dict((await db.execute(select(Execution.status, func.count()).where(*base).group_by(Execution.status))).all())
    total = sum(by_status.values())
    finished = sum(by_status.get(s, 0) for s in ("completed", "rejected", "failed", "cancelled"))
    success_rate = round(by_status.get("completed", 0) / finished, 4) if finished else None

    duration = func.extract("epoch", Execution.completed_at - func.coalesce(Execution.started_at, Execution.created_at))
    p = (
        await db.execute(
            select(
                func.percentile_cont(0.5).within_group(duration),
                func.percentile_cont(0.95).within_group(duration),
                func.avg(duration),
            ).where(*base, Execution.status == "completed", Execution.completed_at.is_not(None))
        )
    ).first()

    day = func.date_trunc("day", Execution.created_at)
    series_rows = (await db.execute(select(day, Execution.status, func.count()).where(*base).group_by(day, Execution.status))).all()
    series: dict[str, dict[str, int]] = {}
    for d, status, count in series_rows:
        series.setdefault(d.date().isoformat(), {})[status] = count
    timeline = []
    for i in range(days - 1, -1, -1):
        key = (datetime.now(UTC) - timedelta(days=i)).date().isoformat()
        timeline.append({"date": key, **series.get(key, {})})

    templates = [
        {"template_key": k, "template_name": n, "count": c}
        for k, n, c in (
            await db.execute(
                select(Execution.template_key, Execution.template_name, func.count())
                .where(*base).group_by(Execution.template_key, Execution.template_name).order_by(func.count().desc())
            )
        ).all()
    ]

    ev_base = [ExecutionEvent.tenant_id == tid, ExecutionEvent.created_at >= since]
    retries = (await db.execute(
        select(func.count()).select_from(ExecutionEvent).where(*ev_base, ExecutionEvent.type == "activity.attempt_failed")
    )).scalar_one()
    crashes = (await db.execute(
        select(func.count()).select_from(ExecutionEvent).where(*ev_base, ExecutionEvent.type == "worker.crashed")
    )).scalar_one()
    compensations = (await db.execute(
        select(func.count()).select_from(ExecutionEvent).where(*ev_base, ExecutionEvent.type == "compensation.step_completed")
    )).scalar_one()
    hotspots = [
        {"step_id": s, "failures": c}
        for s, c in (
            await db.execute(
                select(ExecutionEvent.step_id, func.count())
                .where(*ev_base, ExecutionEvent.type == "activity.attempt_failed")
                .group_by(ExecutionEvent.step_id).order_by(func.count().desc()).limit(6)
            )
        ).all()
    ]

    pending_approvals = (await db.execute(
        select(func.count()).select_from(Approval).where(Approval.tenant_id == tid, Approval.status == "pending")
    )).scalar_one()
    decision_time = (await db.execute(
        select(func.avg(func.extract("epoch", Approval.decided_at - Approval.created_at)))
        .where(Approval.tenant_id == tid, Approval.decided_at.is_not(None), Approval.created_at >= since)
    )).scalar_one()

    ai_steps = [ExecutionStep.tenant_id == tid, ExecutionStep.action.like("ai.%"), ExecutionStep.status == "completed",
                ExecutionStep.completed_at >= since]
    ai = (
        await db.execute(
            select(
                func.count(),
                func.avg(cast(ExecutionStep.output["confidence"].astext, Float)),
                func.count().filter(ExecutionStep.output["_meta"]["degraded"].astext == "true"),
                func.count().filter(ExecutionStep.output["_meta"]["injection_suspected"].astext == "true"),
                func.avg(cast(ExecutionStep.output["_meta"]["latency_ms"].astext, Float)),
            ).where(*ai_steps)
        )
    ).first()
    providers = dict(
        (await db.execute(
            select(ExecutionStep.output["_meta"]["provider"].astext, func.count()).where(*ai_steps)
            .group_by(text("1"))  # positional: bound JSON paths render as different params in GROUP BY
        )).all()
    )

    return {
        "window_days": days,
        "totals": {
            "executions": total,
            "active": sum(by_status.get(s, 0) for s in ("pending", "running", "waiting_approval", "compensating")),
            "success_rate": success_rate,
            "pending_approvals": pending_approvals,
            "retries": retries,
            "worker_crashes_recovered": crashes,
            "compensations": compensations,
        },
        "by_status": by_status,
        "duration_seconds": {
            "p50": round(p[0], 2) if p and p[0] is not None else None,
            "p95": round(p[1], 2) if p and p[1] is not None else None,
            "avg": round(float(p[2]), 2) if p and p[2] is not None else None,
        },
        "timeline": timeline,
        "templates": templates,
        "failure_hotspots": hotspots,
        "approvals": {"pending": pending_approvals,
                      "avg_decision_seconds": round(float(decision_time), 1) if decision_time else None},
        "ai": {
            "calls": ai[0] if ai else 0,
            "avg_confidence": round(float(ai[1]), 3) if ai and ai[1] is not None else None,
            "degraded_calls": ai[2] if ai else 0,
            "injection_flags": ai[3] if ai else 0,
            "avg_latency_ms": round(float(ai[4])) if ai and ai[4] is not None else None,
            "providers": providers,
        },
    }
