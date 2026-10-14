"""Durable workflows for conversational agents.

CampaignWorkflow   - outbound dialer: bounded concurrency, pause / resume / cancel signals, calling-hours
                     window (e.g. TRAI's 9am-9pm rule), progress query. One child workflow per contact.
CallWorkflow       - one contact: dial, retry no-answer / voicemail after a durable timer, then post-call.
PostCallWorkflow   - analysis (AI queue) -> CRM write-back -> follow-up template workflow.

A worker crash at any point is harmless: completed calls are never re-dialled (results are in the event
history), a call cut off mid-way is redialled from a clean slate, retry timers survive restarts.
"""

import asyncio
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ChildWorkflowError

PROGRESS_RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(seconds=10),
                             maximum_attempts=20)
CALL_RETRY = RetryPolicy(initial_interval=timedelta(seconds=2), maximum_interval=timedelta(seconds=30),
                         maximum_attempts=4)


async def _post_call(conversation_id: str, queues: dict[str, str]) -> dict[str, Any]:
    analysis = await workflow.execute_activity(
        "agents.analyze", {"conversation_id": conversation_id}, task_queue=queues["ai"],
        start_to_close_timeout=timedelta(minutes=5), heartbeat_timeout=timedelta(seconds=30),
        retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2), maximum_attempts=5),
    )
    outcome = await workflow.execute_activity(
        "agents.apply_outcome", {"conversation_id": conversation_id, "analysis": analysis},
        task_queue=queues["main"], start_to_close_timeout=timedelta(seconds=30), retry_policy=PROGRESS_RETRY,
    )
    follow = await workflow.execute_activity(
        "agents.follow_up", {"conversation_id": conversation_id}, task_queue=queues["main"],
        start_to_close_timeout=timedelta(seconds=60), retry_policy=PROGRESS_RETRY,
    )
    return {"disposition": analysis.get("disposition"), "outcome": outcome, "follow_up": follow}


@workflow.defn(name="PostCallWorkflow")
class PostCallWorkflow:
    @workflow.run
    async def run(self, p: dict[str, Any]) -> dict[str, Any]:
        queues = p.get("queues") or {"main": workflow.info().task_queue, "ai": "ballast-ai"}
        return await _post_call(p["conversation_id"], queues)


@workflow.defn(name="CallWorkflow")
class CallWorkflow:
    def __init__(self) -> None:
        self._state: dict[str, Any] = {"status": "queued", "attempt": 0}

    @workflow.query(name="state")
    def state(self) -> dict[str, Any]:
        return self._state

    async def _progress(self, p: dict[str, Any], **values: Any) -> None:
        await workflow.execute_activity(
            "agents.campaign_update",
            {"campaign_id": p["campaign_id"], "contact_ids": [p["contact_id"]], **values},
            task_queue=p["queues"]["main"], start_to_close_timeout=timedelta(seconds=20), retry_policy=PROGRESS_RETRY,
        )

    @workflow.run
    async def run(self, p: dict[str, Any]) -> dict[str, Any]:
        max_attempts = int(p.get("max_attempts", 2))
        retry_delay = timedelta(seconds=int(p.get("retry_delay_s", 30)))
        result: dict[str, Any] = {}
        for attempt in range(1, max_attempts + 1):
            self._state = {"status": "dialing", "attempt": attempt}
            await self._progress(p, contact_status="dialing", attempts=attempt, next_attempt_at=None)
            result = await workflow.execute_activity(
                "agents.run_call",
                {"tenant_id": p["tenant_id"], "agent_id": p["agent_id"], "contact_id": p["contact_id"],
                 "campaign_id": p["campaign_id"], "attempt": attempt, "pace_s": p.get("pace_s", 0.6)},
                task_queue=p["queues"]["main"], start_to_close_timeout=timedelta(minutes=15),
                heartbeat_timeout=timedelta(seconds=20), retry_policy=CALL_RETRY,
            )
            status = result.get("status")
            if status in ("skipped_dnc", "skipped"):
                self._state = {"status": status, "attempt": attempt}
                await self._progress(p, contact_status=status)
                return result
            if status in ("no_answer", "voicemail") and attempt < max_attempts:
                next_at = workflow.now() + retry_delay
                self._state = {"status": "retry_scheduled", "attempt": attempt, "next_attempt_at": next_at.isoformat()}
                await self._progress(p, contact_status="retry_scheduled", disposition=status,
                                     next_attempt_at=next_at.isoformat(), conversation_id=result.get("conversation_id"))
                await asyncio.sleep(retry_delay.total_seconds())  # in a workflow this is a durable Temporal timer
                continue
            break
        self._state = {"status": "analyzing", "attempt": self._state.get("attempt")}
        await self._progress(p, contact_status="in_call", conversation_id=result.get("conversation_id"))
        post = await _post_call(result["conversation_id"], p["queues"])
        final = result.get("status") if result.get("status") in ("no_answer", "voicemail") else "completed"
        self._state = {"status": final, "disposition": post.get("disposition")}
        await self._progress(p, contact_status=final, disposition=post.get("disposition"),
                             conversation_id=result.get("conversation_id"))
        return {**result, **post}


@workflow.defn(name="CampaignWorkflow")
class CampaignWorkflow:
    def __init__(self) -> None:
        self.paused = False
        self.cancelled = False
        self.in_flight = 0
        self.completed = 0
        self.queue: list[str] = []
        self.waiting_for_window = False

    @workflow.signal(name="pause")
    def pause(self) -> None:
        self.paused = True

    @workflow.signal(name="resume")
    def resume(self) -> None:
        self.paused = False

    @workflow.signal(name="cancel")
    def cancel(self) -> None:
        self.cancelled = True

    @workflow.query(name="progress")
    def progress(self) -> dict[str, Any]:
        return {"paused": self.paused, "cancelled": self.cancelled, "in_flight": self.in_flight,
                "completed": self.completed, "queued": len(self.queue), "waiting_for_window": self.waiting_for_window}

    async def _update(self, p: dict[str, Any], **values: Any) -> None:
        await workflow.execute_activity(
            "agents.campaign_update", {"campaign_id": p["campaign_id"], **values}, task_queue=p["queues"]["main"],
            start_to_close_timeout=timedelta(seconds=20), retry_policy=PROGRESS_RETRY,
        )

    def _seconds_until_window(self, s: dict[str, Any]) -> float:
        if not s.get("respect_calling_hours"):
            return 0
        offset = timedelta(minutes=int(s.get("utc_offset_minutes", 330)))
        start_h, end_h = int(s.get("window_start_hour", 9)), int(s.get("window_end_hour", 21))
        local = workflow.now() + offset
        if start_h <= local.hour < end_h:
            return 0
        opens = local.replace(hour=start_h, minute=0, second=0, microsecond=0)
        if local.hour >= end_h:
            opens += timedelta(days=1)
        return max(1.0, (opens - local).total_seconds())

    @workflow.run
    async def run(self, p: dict[str, Any]) -> dict[str, Any]:
        s = p.get("settings") or {}
        self.queue = list(p["contact_ids"])
        await self._update(p, campaign_status="running")

        async def dialer() -> None:
            while self.queue and not self.cancelled:
                await workflow.wait_condition(lambda: not self.paused or self.cancelled)
                if self.cancelled:
                    return
                wait_s = self._seconds_until_window(s)
                if wait_s:
                    self.waiting_for_window = True
                    opens = workflow.now() + timedelta(seconds=wait_s)
                    await self._update(p, waiting_for_window=True, window_opens_at=opens.isoformat())
                    try:
                        await workflow.wait_condition(lambda: self.cancelled, timeout=timedelta(seconds=wait_s))
                    except TimeoutError:
                        pass
                    self.waiting_for_window = False
                    continue
                if not self.queue:
                    return
                contact_id = self.queue.pop(0)
                self.in_flight += 1
                try:
                    await workflow.execute_child_workflow(
                        "CallWorkflow",
                        {"tenant_id": p["tenant_id"], "campaign_id": p["campaign_id"], "agent_id": p["agent_id"],
                         "contact_id": contact_id, "queues": p["queues"],
                         "max_attempts": int(s.get("max_attempts", 2)), "retry_delay_s": int(s.get("retry_delay_s", 30)),
                         "pace_s": float(s.get("pace_s", 0.6))},
                        id=f"call-{p['campaign_id']}-{contact_id}", task_queue=p["queues"]["main"],
                    )
                except ChildWorkflowError:
                    await self._update(p, contact_ids=[contact_id], contact_status="failed")
                finally:
                    self.in_flight -= 1
                    self.completed += 1

        concurrency = max(1, min(int(s.get("concurrency", 3)), 10))
        await asyncio.gather(*(dialer() for _ in range(concurrency)))
        if self.cancelled and self.queue:
            await self._update(p, contact_ids=list(self.queue), contact_status="cancelled",
                               only_if_status=["queued"])
        final = "cancelled" if self.cancelled else "completed"
        await self._update(p, campaign_status=final, waiting_for_window=False)
        return {"status": final, "completed": self.completed}


AGENT_WORKFLOWS = [PostCallWorkflow, CallWorkflow, CampaignWorkflow]
