"""Outbox reconciler: guarantees every persisted execution eventually gets a workflow.

Covers the gap between "row committed" and "workflow started" (API crash, Temporal outage). Runs in
main-queue workers; multiple replicas are safe thanks to ``FOR UPDATE SKIP LOCKED`` + deterministic
workflow ids.
"""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from temporalio.client import Client

from ballast.db import get_sessionmaker
from ballast.logs import get_logger
from ballast.models import Execution, ExecutionStatus
from ballast.services.executions import start_workflow

log = get_logger(__name__)

INTERVAL_S = 10
GRACE_S = 8
MAX_START_ATTEMPTS = 50
ABANDON_AFTER_MIN = 10


async def reconcile_once(client: Client) -> int:
    started = 0
    cutoff = datetime.now(UTC) - timedelta(seconds=GRACE_S)
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(Execution)
                .where(
                    Execution.status == ExecutionStatus.PENDING,
                    Execution.run_id.is_(None),
                    Execution.created_at < cutoff,
                    Execution.start_attempts < MAX_START_ATTEMPTS,
                )
                .order_by(Execution.created_at)
                .limit(20)
                .with_for_update(skip_locked=True)
            )
        ).scalars().all()
        for execution in rows:
            try:
                await start_workflow(client, session, execution)
                started += 1
                log.info("reconciler.started_workflow", execution_id=str(execution.id))
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                log.warning("reconciler.start_failed", execution_id=str(execution.id), error=str(exc))
                break
    return started


async def reconcile_conversations() -> int:
    """Close web conversations the browser abandoned and make sure every ended live conversation gets its
    durable post-call workflow (covers API crashes / Temporal outages between hang-up and workflow start)."""
    from ballast.agents.service import start_post_call
    from ballast.models import Conversation, ConversationStatus

    fixed = 0
    now = datetime.now(UTC)
    async with get_sessionmaker()() as session:
        stale = (
            await session.execute(
                select(Conversation).where(
                    Conversation.status == ConversationStatus.ACTIVE,
                    Conversation.campaign_id.is_(None),
                    Conversation.last_activity_at < now - timedelta(minutes=ABANDON_AFTER_MIN),
                ).limit(20).with_for_update(skip_locked=True)
            )
        ).scalars().all()
        for conv in stale:
            conv.status = ConversationStatus.ABANDONED
            conv.ended_at = now
        await session.commit()
        pending = (
            await session.execute(
                select(Conversation).where(
                    Conversation.status != ConversationStatus.ACTIVE,
                    Conversation.campaign_id.is_(None),
                    Conversation.post_call_workflow_id.is_(None),
                    Conversation.ended_at < now - timedelta(seconds=GRACE_S),
                ).limit(20)
            )
        ).scalars().all()
        for conv in pending:
            await start_post_call(session, conv)
            fixed += 1
    return fixed


async def run_reconciler(client: Client, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await reconcile_conversations()
        except Exception as exc:  # noqa: BLE001
            log.warning("reconciler.conversations_failed", error=str(exc))
        try:
            await reconcile_once(client)
        except Exception as exc:  # noqa: BLE001
            log.warning("reconciler.cycle_failed", error=str(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=INTERVAL_S)
        except TimeoutError:
            pass
