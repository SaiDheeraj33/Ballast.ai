"""Conversations (call logs, live turns, hang-up) and conversational analytics."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.agents import service as conv_service
from ballast.agents.service import ConversationError
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.models import Agent, Campaign, Contact, Conversation, ConversationTurn
from ballast.permissions import Perm

router = APIRouter(tags=["conversations"])


def _err(exc: ConversationError) -> AppError:
    return AppError(exc.status, exc.code, exc.message)


@router.get("/conversations")
async def list_conversations(
    agent_id: uuid.UUID | None = None, campaign_id: uuid.UUID | None = None, contact_id: uuid.UUID | None = None,
    status: str | None = None, disposition: str | None = None, sentiment: str | None = None,
    channel: str | None = None, limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require(Perm.AGENT_READ)), db: AsyncSession = Depends(get_db),
):
    cond = [Conversation.tenant_id == principal.tenant_id]
    for col, val in ((Conversation.agent_id, agent_id), (Conversation.campaign_id, campaign_id),
                     (Conversation.contact_id, contact_id), (Conversation.status, status),
                     (Conversation.disposition, disposition), (Conversation.sentiment, sentiment),
                     (Conversation.channel, channel)):
        if val is not None:
            cond.append(col == val)
    total = (await db.execute(select(func.count()).select_from(Conversation).where(*cond))).scalar()
    rows = (await db.execute(
        select(Conversation, Agent, Contact).join(Agent, Agent.id == Conversation.agent_id)
        .outerjoin(Contact, Contact.id == Conversation.contact_id).where(*cond)
        .order_by(Conversation.created_at.desc()).limit(limit).offset(offset))).all()
    items = []
    for conv, agent, contact in rows:
        out = conv_service.conversation_out(conv, agent, contact)
        out.pop("live", None)
        out["qa_score"] = ((conv.analysis or {}).get("qa") or {}).get("score")
        items.append(out)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


async def _conv(db: AsyncSession, principal: Principal, conversation_id: uuid.UUID) -> Conversation:
    conv = (await db.execute(select(Conversation).where(
        Conversation.id == conversation_id, Conversation.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if conv is None:
        raise not_found("Conversation")
    return conv


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: uuid.UUID, principal: Principal = Depends(require(Perm.AGENT_READ)),
                           db: AsyncSession = Depends(get_db)):
    conv = await _conv(db, principal, conversation_id)
    agent = await db.get(Agent, conv.agent_id)
    contact = await db.get(Contact, conv.contact_id) if conv.contact_id else None
    turns = (await db.execute(select(ConversationTurn).where(ConversationTurn.conversation_id == conv.id)
                              .order_by(ConversationTurn.seq))).scalars().all()
    out = conv_service.conversation_out(conv, agent, contact)
    out["turns"] = [conv_service.turn_out(t) for t in turns]
    out["agent_config"] = {"voice": (agent.config or {}).get("voice"), "fields": (agent.config or {}).get("fields")}
    return out


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/conversations/{conversation_id}/turns")
async def post_turn(conversation_id: uuid.UUID, body: TurnIn,
                    principal: Principal = Depends(require(Perm.CONVERSATION_START)), db: AsyncSession = Depends(get_db)):
    try:
        return await conv_service.handle_user_turn(db, principal.tenant_id, conversation_id, body.text)
    except ConversationError as exc:
        raise _err(exc) from exc


@router.post("/conversations/{conversation_id}/end")
async def end(conversation_id: uuid.UUID, request: Request,
              principal: Principal = Depends(require(Perm.CONVERSATION_START)), db: AsyncSession = Depends(get_db)):
    try:
        conv = await conv_service.end_conversation(db, principal.tenant_id, conversation_id)
    except ConversationError as exc:
        raise _err(exc) from exc
    await audit(db, request, principal, "conversation.end", "conversation", str(conv.id), {"status": conv.status})
    await db.commit()
    return conv_service.conversation_out(conv)


# ------------------------------------------------------------------ analytics
@router.get("/insights")
async def insights(days: int = Query(default=14, ge=1, le=90), agent_id: uuid.UUID | None = None,
                   principal: Principal = Depends(require(Perm.AGENT_READ)), db: AsyncSession = Depends(get_db)):
    since = datetime.now(UTC) - timedelta(days=days)
    cond = [Conversation.tenant_id == principal.tenant_id, Conversation.created_at >= since]
    if agent_id:
        cond.append(Conversation.agent_id == agent_id)

    def _count(*extra):
        return select(func.count()).select_from(Conversation).where(*cond, *extra)

    total = (await db.execute(_count())).scalar() or 0
    connected = (await db.execute(_count(Conversation.status.in_(["completed", "transferred", "abandoned"])))).scalar() or 0
    agg = (await db.execute(select(
        func.avg(Conversation.metrics["duration_s"].as_float()),
        func.avg(Conversation.metrics["avg_agent_latency_ms"].as_float()),
        func.percentile_cont(0.95).within_group(Conversation.metrics["p95_agent_latency_ms"].as_float()),
        func.avg(Conversation.analysis["qa"]["score"].as_float()),
        func.sum(Conversation.metrics["degraded_turns"].as_float()),
        func.sum(Conversation.metrics["user_turns"].as_float()),
    ).where(*cond))).first()
    by_disp = dict((await db.execute(select(Conversation.disposition, func.count()).where(
        *cond, Conversation.disposition.is_not(None)).group_by(Conversation.disposition))).all())
    by_sent = dict((await db.execute(select(Conversation.sentiment, func.count()).where(
        *cond, Conversation.sentiment.is_not(None)).group_by(Conversation.sentiment))).all())
    by_channel = dict((await db.execute(select(Conversation.channel, func.count()).where(*cond)
                                        .group_by(Conversation.channel))).all())
    day = cast(Conversation.created_at, Date)
    daily_rows = (await db.execute(select(day, func.count(), func.count().filter(
        Conversation.disposition.in_(["appointment_booked", "promise_to_pay", "qualified"]))).where(*cond)
        .group_by(day).order_by(day))).all()
    per_agent = (await db.execute(select(Agent.id, Agent.name, Agent.persona, func.count(Conversation.id),
                                         func.count().filter(Conversation.disposition.in_(
                                             ["appointment_booked", "promise_to_pay", "qualified"])),
                                         func.avg(Conversation.analysis["qa"]["score"].as_float()),
                                         func.avg(Conversation.metrics["avg_agent_latency_ms"].as_float()))
                                  .join(Conversation, Conversation.agent_id == Agent.id).where(*cond)
                                  .group_by(Agent.id, Agent.name, Agent.persona))).all()
    contacts_total = (await db.execute(select(func.count()).select_from(Contact).where(
        Contact.tenant_id == principal.tenant_id))).scalar() or 0
    stages = dict((await db.execute(select(Contact.stage, func.count()).where(
        Contact.tenant_id == principal.tenant_id).group_by(Contact.stage))).all())
    success = sum(by_disp.get(d, 0) for d in ("appointment_booked", "promise_to_pay", "qualified"))
    campaigns_running = (await db.execute(select(func.count()).select_from(Campaign).where(
        Campaign.tenant_id == principal.tenant_id, Campaign.status == "running"))).scalar() or 0
    # failure modes worth surfacing to an ops team
    flagged = dict((await db.execute(select(Conversation.disposition, func.count()).where(
        *cond, Conversation.analysis["flags"]["injection"].as_string() != "[]").group_by(Conversation.disposition))).all())
    return {
        "window_days": days,
        "totals": {
            "conversations": total, "connected": connected,
            "connect_rate": round(connected / total, 3) if total else None,
            "success": success, "success_rate": round(success / connected, 3) if connected else None,
            "avg_duration_s": round(agg[0], 1) if agg[0] else None,
            "avg_latency_ms": int(agg[1]) if agg[1] else None,
            "p95_latency_ms": int(agg[2]) if agg[2] else None,
            "avg_qa_score": round(agg[3], 1) if agg[3] else None,
            "degraded_turn_rate": round(float(agg[4] or 0) / float(agg[5]), 3) if agg[5] else None,
            "injection_attempts": sum(flagged.values()),
            "campaigns_running": campaigns_running,
        },
        "by_disposition": by_disp, "by_sentiment": by_sent, "by_channel": by_channel,
        "daily": [{"date": d.isoformat(), "conversations": n, "success": s} for d, n, s in daily_rows],
        "agents": [{"id": str(r[0]), "name": r[1], "persona": r[2], "conversations": r[3], "success": r[4],
                    "success_rate": round(r[4] / r[3], 3) if r[3] else None,
                    "avg_qa_score": round(r[5], 1) if r[5] else None, "avg_latency_ms": int(r[6]) if r[6] else None}
                   for r in per_agent],
        "funnel": {"contacts": contacts_total, "reached": connected, "success": success, "stages": stages},
    }
