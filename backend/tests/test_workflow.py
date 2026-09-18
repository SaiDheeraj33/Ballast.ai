"""Workflow semantics tests on Temporal's time-skipping test server (no Docker stack required)."""

import uuid
from typing import Any

import pytest
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from ballast.worker.workflow import TemplateWorkflow

QUEUE = "test-queue"

DEFINITION: dict[str, Any] = {
    "config": {"threshold": 50},
    "steps": [
        {"id": "crm", "name": "Create CRM", "type": "activity", "action": "crm.upsert_customer",
         "input": {"name": "=input.name"}, "compensate": "crm.archive_customer",
         "compensate_input": {"customer_id": "=steps.crm.output.customer_id"},
         "retry": {"max_attempts": 5, "initial_interval_s": 0.1}},
        {"id": "score", "name": "Score", "type": "activity", "action": "policy.evaluate_onboarding_risk",
         "input": {"score": "=input.score"}},
        {"id": "gate", "name": "Gate", "type": "gate", "condition": "steps.score.output.risk_score < 90",
         "reason": "Too risky"},
        {"id": "review", "name": "Review", "type": "approval", "when": "steps.score.output.risk_score >= config.threshold",
         "approval": {"title": "='Review ' + input.name", "timeout_s": 3600, "on_timeout": "reject"}},
        {"id": "account", "name": "Open account", "type": "activity", "action": "core.open_account",
         "input": {"customer_id": "=steps.crm.output.customer_id"}},
    ],
    "output": {"customer_id": "=steps.crm.output.customer_id", "account_id": "=steps.account.output.account_id"},
}


class Recorder:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.idempotency_keys: list[str] = []
        self.crm_failures_left = 0
        self.account_fail = False

    def activities(self):
        rec = self

        @activity.defn(name="platform.report")
        async def report(payload: dict) -> None:
            return None

        @activity.defn(name="platform.create_approval")
        async def create_approval(payload: dict) -> dict:
            rec.calls.append("create_approval")
            return {"approval_id": str(uuid.uuid4())}

        @activity.defn(name="platform.expire_approval")
        async def expire_approval(payload: dict) -> None:
            rec.calls.append("expire_approval")

        @activity.defn(name="crm.upsert_customer")
        async def crm(call: dict) -> dict:
            rec.idempotency_keys.append(call["idempotency_key"])
            if rec.crm_failures_left > 0:
                rec.crm_failures_left -= 1
                raise ApplicationError("CRM 503", type="IntegrationError")
            rec.calls.append("crm")
            return {"customer_id": "CUS-1"}

        @activity.defn(name="crm.archive_customer")
        async def archive(call: dict) -> dict:
            rec.calls.append(f"archive:{call['input']['customer_id']}")
            return {"status": "archived"}

        @activity.defn(name="policy.evaluate_onboarding_risk")
        async def score(call: dict) -> dict:
            rec.calls.append("score")
            return {"risk_score": call["input"]["score"]}

        @activity.defn(name="core.open_account")
        async def account(call: dict) -> dict:
            if rec.account_fail:
                raise ApplicationError("ledger rejected", type="IntegrationRejected", non_retryable=True)
            rec.calls.append("account")
            return {"account_id": "ACC-1"}

        return [report, create_approval, expire_approval, crm, archive, score, account]


def params(score: int) -> dict:
    return {
        "execution_id": str(uuid.uuid4()),
        "tenant_id": str(uuid.uuid4()),
        "template_key": "test",
        "template_version": 1,
        "definition": DEFINITION,
        "input": {"name": "Acme", "score": score},
        "queues": {"main": QUEUE, "ai": QUEUE},
        "action_queues": {},
        "action_timeouts": {},
        "action_attempts": {},
    }


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as e:
        yield e


async def _run(env, rec: Recorder, p: dict, signal: dict | None = None):
    async with Worker(env.client, task_queue=QUEUE, workflows=[TemplateWorkflow], activities=rec.activities()):
        handle = await env.client.start_workflow(TemplateWorkflow.run, p, id=f"wf-{uuid.uuid4()}", task_queue=QUEUE)
        if signal:
            # wait until the approval is requested, then decide
            for _ in range(200):
                state = await handle.query(TemplateWorkflow.state)
                if state["steps"].get("review") == "waiting":
                    break
                await env.sleep(0.5)
            await handle.signal(TemplateWorkflow.decide, signal)
        return await handle.result()


async def test_happy_path_skips_approval(env):
    rec = Recorder()
    result = await _run(env, rec, params(score=10))
    assert result["status"] == "completed"
    assert result["output"] == {"customer_id": "CUS-1", "account_id": "ACC-1"}
    assert rec.calls == ["crm", "score", "account"]


async def test_transient_failures_are_retried_with_stable_idempotency_key(env):
    rec = Recorder()
    rec.crm_failures_left = 3
    result = await _run(env, rec, params(score=10))
    assert result["status"] == "completed"
    assert len(rec.idempotency_keys) == 4
    assert len(set(rec.idempotency_keys)) == 1  # same key on every attempt -> downstream de-duplication


async def test_human_approval_continues_workflow(env):
    rec = Recorder()
    result = await _run(env, rec, params(score=60),
                        signal={"step_id": "review", "decision": "approved", "decided_by": "reviewer@acme.test"})
    assert result["status"] == "completed"
    assert "create_approval" in rec.calls and "account" in rec.calls


async def test_human_rejection_compensates(env):
    rec = Recorder()
    result = await _run(env, rec, params(score=60),
                        signal={"step_id": "review", "decision": "rejected", "decided_by": "reviewer", "comment": "no"})
    assert result["status"] == "rejected"
    assert "account" not in rec.calls
    assert rec.calls[-1] == "archive:CUS-1"


async def test_gate_rejection_compensates(env):
    rec = Recorder()
    result = await _run(env, rec, params(score=95))
    assert result["status"] == "rejected"
    assert rec.calls == ["crm", "score", "archive:CUS-1"]


async def test_approval_timeout_rejects(env):
    rec = Recorder()
    result = await _run(env, rec, params(score=60))  # nobody signals; time-skipping fast-forwards 1h
    assert result["status"] == "rejected"
    assert "expire_approval" in rec.calls


async def test_non_retryable_failure_fails_and_compensates(env):
    rec = Recorder()
    rec.account_fail = True
    with pytest.raises(WorkflowFailureError):
        await _run(env, rec, params(score=10))
    assert rec.calls[-1] == "archive:CUS-1"
