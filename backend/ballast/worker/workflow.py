"""TemplateWorkflow - a durable, deterministic interpreter for versioned workflow templates.

Temporal persists every decision this code makes in an event history. If a worker crashes at any
point, another worker replays the history and continues exactly where it stopped - completed
activities are never re-executed, timers and pending approvals survive restarts.

Determinism rules respected here: no I/O, no wall-clock, no randomness except ``workflow.now()`` and
``workflow.uuid4()``; all side effects happen inside activities.

Failure semantics (saga pattern):
  * gate failure / human rejection / approval timeout -> REJECTED  (business outcome, compensate)
  * activity exhausted its retries / non-retryable    -> FAILED    (technical outcome, compensate)
  * cancellation requested by an operator             -> CANCELLED (compensate, then re-raise)
"""

import asyncio
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, is_cancelled_exception

with workflow.unsafe.imports_passed_through():
    from ballast.expressions import ExpressionError, evaluate, resolve

REPORT_TIMEOUT = timedelta(seconds=15)
REPORT_RETRY = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_interval=timedelta(seconds=10), maximum_attempts=20)


class StepRejected(Exception):
    def __init__(self, reason: str, step_id: str, details: dict[str, Any] | None = None):
        super().__init__(reason)
        self.reason = reason
        self.step_id = step_id
        self.details = details or {}


def _error_info(err: BaseException) -> dict[str, Any]:
    """Unwrap ActivityError -> ApplicationError cause into a compact, UI-friendly structure."""
    cause = err.cause if isinstance(err, ActivityError) and err.cause else err
    info: dict[str, Any] = {"message": str(cause) or cause.__class__.__name__, "type": cause.__class__.__name__}
    if isinstance(cause, ApplicationError):
        info["type"] = cause.type or "ApplicationError"
        info["non_retryable"] = cause.non_retryable
    if isinstance(err, ActivityError):
        info["retry_state"] = str(err.retry_state.name) if err.retry_state is not None else None
    return info


@workflow.defn(name="TemplateWorkflow")
class TemplateWorkflow:
    def __init__(self) -> None:
        self._decisions: dict[str, dict[str, Any]] = {}
        self._state: dict[str, Any] = {"status": "pending", "current_step": None, "steps": {}}
        self._params: dict[str, Any] = {}

    # ------------------------------------------------------------------ signals / queries
    @workflow.signal(name="decide")
    def decide(self, payload: dict[str, Any]) -> None:
        step_id = payload.get("step_id")
        if step_id and step_id not in self._decisions:  # first decision wins
            self._decisions[step_id] = payload

    @workflow.query(name="state")
    def state(self) -> dict[str, Any]:
        return self._state

    # ------------------------------------------------------------------ main
    @workflow.run
    async def run(self, params: dict[str, Any]) -> dict[str, Any]:
        self._params = params
        definition = params["definition"]
        ctx: dict[str, Any] = {
            "input": params["input"],
            "config": definition.get("config", {}),
            "steps": {},
            "execution": {"id": params["execution_id"], "tenant_id": params["tenant_id"]},
        }
        compensations: list[dict[str, Any]] = []

        await self._report(
            "workflow.started",
            f"Workflow started (template {params['template_key']} v{params['template_version']})",
            execution={"status": "running", "set_started_at": True},
            data={"run_id": workflow.info().run_id, "attempt": workflow.info().attempt},
        )
        try:
            for step in definition["steps"]:
                await self._run_step(step, ctx, compensations)
            try:
                output = resolve(definition.get("output", {}), ctx)
            except ExpressionError as exc:
                output = {"_output_error": str(exc)}
            self._state["status"] = "completed"
            await self._report(
                "workflow.completed",
                "Workflow completed successfully",
                level="success",
                execution={"status": "completed", "output": output, "current_step": None, "set_completed_at": True},
            )
            return {"status": "completed", "output": output}

        except StepRejected as rej:
            await self._compensate(compensations, ctx, f"Rejected at '{rej.step_id}': {rej.reason}")
            self._state["status"] = "rejected"
            error = {"type": "Rejected", "message": rej.reason, "step_id": rej.step_id, "details": rej.details}
            await self._report(
                "workflow.rejected",
                f"Workflow rejected: {rej.reason}",
                level="warning",
                step_id=rej.step_id,
                execution={"status": "rejected", "error": error, "current_step": None, "set_completed_at": True},
            )
            return {"status": "rejected", "reason": rej.reason, "step_id": rej.step_id}

        except BaseException as err:  # noqa: BLE001 - we always re-raise
            if is_cancelled_exception(err) or isinstance(err, asyncio.CancelledError):
                await self._compensate(compensations, ctx, "Execution cancelled by operator")
                self._state["status"] = "cancelled"
                await self._report(
                    "workflow.cancelled",
                    "Workflow cancelled",
                    level="warning",
                    execution={"status": "cancelled", "current_step": None, "set_completed_at": True},
                )
                raise
            failed_step = self._state.get("current_step")
            info = _error_info(err)
            info["step_id"] = failed_step
            await self._compensate(compensations, ctx, f"Step '{failed_step}' failed: {info['message']}")
            self._state["status"] = "failed"
            await self._report(
                "workflow.failed",
                f"Workflow failed at step '{failed_step}': {info['message']}",
                level="error",
                step_id=failed_step,
                execution={"status": "failed", "error": info, "current_step": None, "set_completed_at": True},
            )
            raise ApplicationError(
                f"Step '{failed_step}' failed: {info['message']}", info, type="StepFailed", non_retryable=True
            ) from err

    # ------------------------------------------------------------------ steps
    async def _run_step(self, step: dict[str, Any], ctx: dict[str, Any], compensations: list[dict[str, Any]]) -> None:
        step_id, step_type = step["id"], step["type"]
        self._state["current_step"] = step_id

        if step.get("when"):
            try:
                should_run = bool(evaluate(step["when"], ctx))
            except ExpressionError as exc:
                raise ApplicationError(f"Invalid 'when' on step {step_id}: {exc}", non_retryable=True) from exc
            if not should_run:
                ctx["steps"][step_id] = {"status": "skipped", "output": None}
                self._state["steps"][step_id] = "skipped"
                await self._report(
                    "step.skipped",
                    f"{step['name']} skipped (condition not met)",
                    step_id=step_id,
                    step={"status": "skipped", "set_completed_at": True},
                    data={"when": step["when"]},
                )
                return

        if step_type == "activity":
            output = await self._activity_step(step, ctx)
            if step.get("compensate"):
                compensations.append(step)
        elif step_type == "gate":
            output = await self._gate_step(step, ctx)
        elif step_type == "approval":
            output = await self._approval_step(step, ctx)
        else:
            raise ApplicationError(f"Unknown step type {step_type}", non_retryable=True)

        ctx["steps"][step_id] = {"status": "completed", "output": output}
        self._state["steps"][step_id] = "completed"

    async def _activity_step(self, step: dict[str, Any], ctx: dict[str, Any]) -> Any:
        step_id = step["id"]
        try:
            payload = resolve(step.get("input", {}), ctx)
        except ExpressionError as exc:
            raise ApplicationError(f"Cannot resolve input of step {step_id}: {exc}", non_retryable=True) from exc

        self._state["steps"][step_id] = "running"
        await self._report(
            "step.started",
            f"{step['name']} started",
            step_id=step_id,
            execution={"current_step": step_id},
            step={"status": "running", "input": payload, "set_started_at": True},
            data={"action": step["action"]},
        )
        started = workflow.now()
        try:
            output = await self._execute_action(step, step["action"], payload, compensation=False)
        except ActivityError as err:
            info = _error_info(err)
            self._state["steps"][step_id] = "failed"
            await self._report(
                "step.failed",
                f"{step['name']} failed: {info['message']}",
                level="error",
                step_id=step_id,
                step={"status": "failed", "error": info, "set_completed_at": True},
                data=info,
            )
            raise
        duration_ms = int((workflow.now() - started).total_seconds() * 1000)
        await self._report(
            "step.completed",
            f"{step['name']} completed",
            level="success",
            step_id=step_id,
            step={"status": "completed", "output": output, "error": None, "set_completed_at": True},
            data={"duration_ms": duration_ms},
        )
        return output

    async def _gate_step(self, step: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        step_id = step["id"]
        try:
            passed = bool(evaluate(step["condition"], ctx))
        except ExpressionError as exc:
            raise ApplicationError(f"Invalid gate condition on {step_id}: {exc}", non_retryable=True) from exc
        result = {"passed": passed, "condition": step["condition"]}
        if passed:
            await self._report(
                "gate.passed",
                f"{step['name']}: passed",
                level="success",
                step_id=step_id,
                step={"status": "completed", "output": result, "set_started_at": True, "set_completed_at": True},
            )
            return result
        reason = step.get("reason") or "Gate condition not met"
        details = self._rejection_details(ctx)
        await self._report(
            "gate.failed",
            f"{step['name']}: {reason}",
            level="warning",
            step_id=step_id,
            step={"status": "failed", "output": result, "error": {"message": reason, "details": details},
                  "set_started_at": True, "set_completed_at": True},
            data=details,
        )
        if step.get("on_fail", "reject") == "reject":
            raise StepRejected(reason, step_id, details)
        raise ApplicationError(reason, details, type="GateFailed", non_retryable=True)

    @staticmethod
    def _rejection_details(ctx: dict[str, Any]) -> dict[str, Any]:
        """Collect human-readable reasons from previous steps that commonly explain a rejection."""
        details: dict[str, Any] = {}
        for sid, entry in ctx["steps"].items():
            out = entry.get("output")
            if isinstance(out, dict):
                if out.get("errors"):
                    details[f"{sid}.errors"] = out["errors"]
                if out.get("reasons"):
                    details[f"{sid}.reasons"] = out["reasons"]
        return details

    async def _approval_step(self, step: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        step_id = step["id"]
        spec = step["approval"]
        try:
            title = str(resolve(spec["title"], ctx))
            summary = str(resolve(spec.get("summary", ""), ctx) or "")
            context = resolve(spec.get("context", {}), ctx)
            timeout_s = int(resolve(spec.get("timeout_s", 86400), ctx) or 86400)
        except (ExpressionError, TypeError, ValueError) as exc:
            raise ApplicationError(f"Cannot build approval request {step_id}: {exc}", non_retryable=True) from exc

        approval = await workflow.execute_activity(
            "platform.create_approval",
            {
                "tenant_id": self._params["tenant_id"],
                "execution_id": self._params["execution_id"],
                "step_id": step_id,
                "step_name": step["name"],
                "title": title,
                "summary": summary,
                "context": context,
                "required_role": spec.get("required_role", "reviewer"),
                "expires_at": (workflow.now() + timedelta(seconds=timeout_s)).isoformat(),
                "event_uid": str(workflow.uuid4()),
            },
            task_queue=self._params["queues"]["main"],
            start_to_close_timeout=REPORT_TIMEOUT,
            retry_policy=REPORT_RETRY,
        )
        self._state["steps"][step_id] = "waiting"
        self._state["status"] = "waiting_approval"

        try:
            await workflow.wait_condition(lambda: step_id in self._decisions, timeout=timedelta(seconds=timeout_s))
            decision = self._decisions[step_id]
            timed_out = False
        except TimeoutError:
            outcome = "approved" if spec.get("on_timeout") == "approve" else "rejected"
            decision = {
                "step_id": step_id,
                "decision": outcome,
                "comment": f"No decision within {timeout_s}s - automatically {outcome}",
                "decided_by": "system:timeout",
            }
            timed_out = True
            await workflow.execute_activity(
                "platform.expire_approval",
                {"approval_id": approval["approval_id"], "tenant_id": self._params["tenant_id"], "outcome": outcome},
                task_queue=self._params["queues"]["main"],
                start_to_close_timeout=REPORT_TIMEOUT,
                retry_policy=REPORT_RETRY,
            )

        self._state["status"] = "running"
        output = {
            "decision": decision["decision"],
            "decided_by": decision.get("decided_by"),
            "comment": decision.get("comment"),
            "timed_out": timed_out,
            "approval_id": approval["approval_id"],
        }
        approved = decision["decision"] == "approved"
        self._state["steps"][step_id] = "completed" if approved else "failed"
        await self._report(
            "approval.decided",
            f"{step['name']}: {decision['decision']} by {decision.get('decided_by')}"
            + (f" - {decision.get('comment')}" if decision.get("comment") else ""),
            level="success" if approved else "warning",
            step_id=step_id,
            execution={"status": "running" if approved else None},
            step={"status": "completed" if approved else "failed", "output": output, "set_completed_at": True},
            data=output,
        )
        if not approved:
            raise StepRejected(f"{step['name']} rejected by {decision.get('decided_by')}", step_id, output)
        return output

    # ------------------------------------------------------------------ compensation (saga)
    async def _compensate(self, compensations: list[dict[str, Any]], ctx: dict[str, Any], reason: str) -> None:
        if not compensations:
            return
        self._state["status"] = "compensating"
        await self._report(
            "compensation.started",
            f"Rolling back {len(compensations)} completed step(s): {reason}",
            level="warning",
            execution={"status": "compensating"},
        )
        for step in reversed(compensations):
            step_id = step["id"]
            try:
                payload = resolve(step.get("compensate_input") or {}, ctx)
            except ExpressionError as exc:
                payload = {"_resolve_error": str(exc)}
            await self._report(
                "compensation.step_started",
                f"Compensating {step['name']} via {step['compensate']}",
                step_id=step_id,
                step={"status": "compensating"},
            )
            try:
                result = await self._execute_action(step, step["compensate"], payload, compensation=True)
                await self._report(
                    "compensation.step_completed",
                    f"{step['name']} compensated",
                    level="success",
                    step_id=step_id,
                    step={"status": "compensated"},
                    data={"result": result},
                )
            except ActivityError as err:
                info = _error_info(err)
                # Keep going: a failed compensation must not block the remaining ones; flag for humans.
                await self._report(
                    "compensation.step_failed",
                    f"Compensation of {step['name']} FAILED - manual intervention required: {info['message']}",
                    level="error",
                    step_id=step_id,
                    data=info,
                )

    # ------------------------------------------------------------------ helpers
    async def _execute_action(self, step: dict[str, Any], action: str, payload: Any, *, compensation: bool) -> Any:
        p = self._params
        queue_name = p["queues"].get(p["action_queues"].get(action, "main"), p["queues"]["main"])
        is_ai = p["action_queues"].get(action) == "ai"
        retry = step.get("retry") or {}
        default_attempts = p["action_attempts"].get(action, 6)
        max_attempts = int(retry.get("max_attempts", default_attempts if not compensation else max(default_attempts, 10)))
        policy = RetryPolicy(
            initial_interval=timedelta(seconds=float(retry.get("initial_interval_s", 1.0))),
            backoff_coefficient=float(retry.get("backoff", 2.0)),
            maximum_interval=timedelta(seconds=float(retry.get("max_interval_s", 30.0))),
            maximum_attempts=max_attempts,
            non_retryable_error_types=list(retry.get("non_retryable_errors", []))
            + ["ValidationFailed", "ActionNotAuthorized", "IntegrationDisabled", "IntegrationRejected", "TenantMismatch"],
        )
        timeout_s = int(step.get("timeout_s") or p["action_timeouts"].get(action, 30))
        call = {
            "tenant_id": p["tenant_id"],
            "execution_id": p["execution_id"],
            "workflow_id": workflow.info().workflow_id,
            "step_id": step["id"],
            "step_name": step["name"],
            "action": action,
            "input": payload,
            "compensation": compensation,
            "max_attempts": max_attempts,
            # Stable across retries AND worker crashes -> downstream systems can de-duplicate.
            "idempotency_key": f"{workflow.info().workflow_id}:{step['id']}{':compensate' if compensation else ''}",
        }
        return await workflow.execute_activity(
            action,
            call,
            task_queue=queue_name,
            start_to_close_timeout=timedelta(seconds=timeout_s),
            heartbeat_timeout=timedelta(seconds=45) if is_ai else None,
            retry_policy=policy,
        )

    async def _report(
        self,
        event_type: str,
        message: str,
        *,
        level: str = "info",
        step_id: str | None = None,
        execution: dict[str, Any] | None = None,
        step: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        """Persist progress to the read model. Never allowed to fail the business process."""
        payload = {
            "tenant_id": self._params["tenant_id"],
            "execution_id": self._params["execution_id"],
            "event_uid": str(workflow.uuid4()),
            "type": event_type,
            "message": message,
            "level": level,
            "step_id": step_id,
            "data": data or {},
            "execution": {k: v for k, v in (execution or {}).items() if v is not None},
            "step": step,
            "at": workflow.now().isoformat(),
        }
        try:
            await workflow.execute_local_activity(
                "platform.report", payload, start_to_close_timeout=REPORT_TIMEOUT, retry_policy=REPORT_RETRY
            )
        except ActivityError:
            workflow.logger.warning("Progress report failed permanently for %s", event_type)
