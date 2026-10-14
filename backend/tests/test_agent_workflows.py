"""Campaign / call workflow semantics on Temporal's time-skipping test server."""

import asyncio
from collections import Counter
from typing import Any

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from ballast.worker.agent_workflows import CallWorkflow, CampaignWorkflow, PostCallWorkflow

QUEUE = "agents-test"
QUEUES = {"main": QUEUE, "ai": QUEUE}


class Fakes:
    def __init__(self, no_answer_first: set[str] | None = None):
        self.dials: Counter[str] = Counter()
        self.analyzed: list[str] = []
        self.updates: list[dict[str, Any]] = []
        self.no_answer_first = no_answer_first or set()
        self.concurrent = 0
        self.max_concurrent = 0

    def activities(self):
        f = self

        @activity.defn(name="agents.run_call")
        async def run_call(p: dict) -> dict:
            f.dials[p["contact_id"]] += 1
            f.concurrent += 1
            f.max_concurrent = max(f.max_concurrent, f.concurrent)
            await asyncio.sleep(0.05)
            f.concurrent -= 1
            status = "no_answer" if p["contact_id"] in f.no_answer_first and p["attempt"] == 1 else "completed"
            return {"conversation_id": f"conv-{p['contact_id']}-{p['attempt']}", "status": status}

        @activity.defn(name="agents.analyze")
        async def analyze(p: dict) -> dict:
            f.analyzed.append(p["conversation_id"])
            return {"disposition": "appointment_booked"}

        @activity.defn(name="agents.apply_outcome")
        async def apply_outcome(p: dict) -> dict:
            return {"disposition": p["analysis"]["disposition"]}

        @activity.defn(name="agents.follow_up")
        async def follow_up(p: dict) -> dict:
            return {"started": False}

        @activity.defn(name="agents.campaign_update")
        async def campaign_update(p: dict) -> dict:
            f.updates.append(p)
            return {}

        return [run_call, analyze, apply_outcome, follow_up, campaign_update]


async def _run(workflow: str, params: dict, fakes: Fakes, wf_id: str):
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(env.client, task_queue=QUEUE, workflows=[CallWorkflow, CampaignWorkflow, PostCallWorkflow],
                          activities=fakes.activities()):
            return await env.client.execute_workflow(workflow, params, id=wf_id, task_queue=QUEUE)


async def test_no_answer_is_retried_after_durable_timer_then_analyzed_once():
    fakes = Fakes(no_answer_first={"c1"})
    result = await _run("CallWorkflow", {"tenant_id": "t", "campaign_id": "k", "agent_id": "a", "contact_id": "c1",
                                         "queues": QUEUES, "max_attempts": 3, "retry_delay_s": 3600}, fakes, "call-1")
    assert fakes.dials["c1"] == 2  # retried after a one-hour timer (skipped by the test server)
    assert fakes.analyzed == ["conv-c1-2"]  # only the connected call is analysed
    assert result["disposition"] == "appointment_booked"
    statuses = [u.get("contact_status") for u in fakes.updates]
    assert "retry_scheduled" in statuses and statuses[-1] == "completed"


async def test_campaign_dials_each_contact_once_with_bounded_concurrency():
    fakes = Fakes()
    contacts = [f"c{i}" for i in range(7)]
    result = await _run("CampaignWorkflow", {"tenant_id": "t", "campaign_id": "k", "agent_id": "a",
                                             "contact_ids": contacts, "queues": QUEUES,
                                             "settings": {"concurrency": 3, "max_attempts": 1}}, fakes, "campaign-1")
    assert result == {"status": "completed", "completed": 7}
    assert all(fakes.dials[c] == 1 for c in contacts)
    assert fakes.max_concurrent <= 3
    assert fakes.updates[0].get("campaign_status") == "running"
    assert fakes.updates[-1].get("campaign_status") == "completed"


async def test_campaign_waits_for_calling_window():
    fakes = Fakes()
    # window 00:00-00:00+1h never matches "now" for most of the day: force a closed window by using an
    # offset that puts local time outside [start, end)
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(env.client, task_queue=QUEUE, workflows=[CallWorkflow, CampaignWorkflow, PostCallWorkflow],
                          activities=fakes.activities()):
            now = await env.get_current_time()
            local_hour = now.hour  # UTC test clock, offset 0
            start = (local_hour + 2) % 24
            end = start + 1
            settings = {"concurrency": 1, "max_attempts": 1, "respect_calling_hours": True,
                        "utc_offset_minutes": 0, "window_start_hour": start, "window_end_hour": end}
            result = await env.client.execute_workflow(
                "CampaignWorkflow", {"tenant_id": "t", "campaign_id": "k", "agent_id": "a", "contact_ids": ["c1"],
                                     "queues": QUEUES, "settings": settings}, id="campaign-window", task_queue=QUEUE)
            after = await env.get_current_time()
    assert result["status"] == "completed"
    assert any(u.get("waiting_for_window") for u in fakes.updates)
    assert (after - now).total_seconds() >= 3600  # it really waited (time-skipped) for the window to open
