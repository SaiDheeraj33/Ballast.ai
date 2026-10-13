"""Activities for conversational agents: simulated outbound calls, post-call analysis, CRM write-back,
follow-up workflows and campaign progress projection. All idempotent (see ballast.agents.service)."""

import asyncio
import os
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from temporalio import activity
from temporalio.exceptions import ApplicationError

from ballast import chaos
from ballast.agents import service
from ballast.db import get_sessionmaker
from ballast.events import publish
from ballast.logs import get_logger
from ballast.models import Campaign, CampaignContact, Conversation

log = get_logger(__name__)


async def _maybe_crash(name: str) -> None:
    if await chaos.consume_crash_if_matches(name):
        log.error("chaos.worker_crash", action=name, pid=os.getpid())
        os._exit(137)


async def _hb() -> None:
    activity.heartbeat()


async def _heartbeat_loop() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(5)


def _compact(exc: Exception) -> ApplicationError:
    """Keep failures small: a raw SQL error with bound parameters can exceed Temporal's failure size limit."""
    if isinstance(exc, ApplicationError):
        return exc
    return ApplicationError(f"{exc.__class__.__name__}: {str(exc).splitlines()[0][:300]}", type=exc.__class__.__name__)


@activity.defn(name="agents.run_call")
async def run_call(p: dict[str, Any]) -> dict[str, Any]:
    # Heartbeat immediately and continuously: a crashed worker is detected within the heartbeat timeout
    # (seconds), not the start-to-close timeout (minutes).
    activity.heartbeat()
    await _maybe_crash("agents.run_call")
    hb = asyncio.create_task(_heartbeat_loop())
    try:
        async with get_sessionmaker()() as db:
            return await service.run_simulated_call(
                db, tenant_id=uuid.UUID(p["tenant_id"]), agent_id=uuid.UUID(p["agent_id"]),
                contact_id=uuid.UUID(p["contact_id"]),
                campaign_id=uuid.UUID(p["campaign_id"]) if p.get("campaign_id") else None,
                attempt=int(p.get("attempt", 1)), pace_s=float(p.get("pace_s", 0.6)), heartbeat=_hb,
            )
    except Exception as exc:  # noqa: BLE001
        raise _compact(exc) from exc
    finally:
        hb.cancel()


@activity.defn(name="agents.analyze")
async def analyze(p: dict[str, Any]) -> dict[str, Any]:
    activity.heartbeat()
    await _maybe_crash("agents.analyze")
    hb = asyncio.create_task(_heartbeat_loop())
    try:
        async with get_sessionmaker()() as db:
            return await service.analyze_conversation(db, uuid.UUID(p["conversation_id"]), heartbeat=_hb)
    except Exception as exc:  # noqa: BLE001
        raise _compact(exc) from exc
    finally:
        hb.cancel()


@activity.defn(name="agents.apply_outcome")
async def apply_outcome(p: dict[str, Any]) -> dict[str, Any]:
    async with get_sessionmaker()() as db:
        return await service.apply_outcome(db, uuid.UUID(p["conversation_id"]), p["analysis"])


@activity.defn(name="agents.follow_up")
async def follow_up(p: dict[str, Any]) -> dict[str, Any]:
    async with get_sessionmaker()() as db:
        return await service.trigger_follow_up(db, uuid.UUID(p["conversation_id"]))


async def campaign_stats(db, campaign_id: uuid.UUID) -> dict[str, Any]:
    by_status = dict((await db.execute(
        select(CampaignContact.status, func.count()).where(CampaignContact.campaign_id == campaign_id)
        .group_by(CampaignContact.status))).all())
    by_disp = dict((await db.execute(
        select(CampaignContact.disposition, func.count()).where(
            CampaignContact.campaign_id == campaign_id, CampaignContact.disposition.is_not(None))
        .group_by(CampaignContact.disposition))).all())
    calls = (await db.execute(select(func.count(), func.avg(Conversation.metrics["duration_s"].as_float())).where(
        Conversation.campaign_id == campaign_id))).first()
    connected = (await db.execute(select(func.count()).where(
        Conversation.campaign_id == campaign_id,
        Conversation.status.in_(["completed", "transferred"])))).scalar() or 0
    total = sum(by_status.values())
    done = sum(v for k, v in by_status.items() if k in ("completed", "no_answer", "voicemail", "skipped_dnc",
                                                         "failed", "cancelled", "skipped"))
    return {
        "total": total, "done": done, "by_status": by_status, "by_disposition": by_disp,
        "calls_placed": calls[0] or 0, "connected": connected,
        "avg_duration_s": round(float(calls[1]), 1) if calls[1] else None,
        "in_progress": by_status.get("dialing", 0) + by_status.get("in_call", 0),
        "success": sum(by_disp.get(d, 0) for d in ("appointment_booked", "promise_to_pay", "qualified")),
    }


@activity.defn(name="agents.campaign_update")
async def campaign_update(p: dict[str, Any]) -> dict[str, Any]:
    """Project campaign / per-contact progress into Postgres and fan out to the UI. Idempotent (pure upserts)."""
    campaign_id = uuid.UUID(p["campaign_id"])
    async with get_sessionmaker()() as db:
        if p.get("contact_ids") and p.get("contact_status"):
            values: dict[str, Any] = {"status": p["contact_status"]}
            for key in ("attempts", "disposition"):
                if p.get(key) is not None:
                    values[key] = p[key]
            if "next_attempt_at" in p:
                values["next_attempt_at"] = datetime.fromisoformat(p["next_attempt_at"]) if p["next_attempt_at"] else None
            if p.get("conversation_id"):
                values["last_conversation_id"] = uuid.UUID(p["conversation_id"])
            q = update(CampaignContact).where(
                CampaignContact.campaign_id == campaign_id,
                CampaignContact.contact_id.in_([uuid.UUID(c) for c in p["contact_ids"]]),
            )
            if p.get("only_if_status"):
                q = q.where(CampaignContact.status.in_(p["only_if_status"]))
            await db.execute(q.values(**values))
        campaign = await db.get(Campaign, campaign_id)
        if campaign is None:
            return {}
        if p.get("campaign_status"):
            campaign.status = p["campaign_status"]
            if p["campaign_status"] == "running" and campaign.started_at is None:
                campaign.started_at = datetime.now(UTC)
            if p["campaign_status"] in ("completed", "cancelled", "failed"):
                campaign.completed_at = datetime.now(UTC)
        stats = await campaign_stats(db, campaign_id)
        if p.get("waiting_for_window") is not None:
            stats["waiting_for_window"] = p["waiting_for_window"]
            stats["window_opens_at"] = p.get("window_opens_at")
        campaign.stats = stats
        await db.commit()
        tenant_id = campaign.tenant_id
        status = campaign.status
    await publish(tenant_id, {"kind": "campaign.updated", "campaign_id": str(campaign_id), "status": status,
                              "stats": stats})
    return stats


AGENT_MAIN_ACTIVITIES = [run_call, apply_outcome, follow_up, campaign_update]
AGENT_AI_ACTIVITIES = [analyze]
