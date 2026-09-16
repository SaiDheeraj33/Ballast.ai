"""Activity decorator: attempt tracking, chaos crash hook, metrics and consistent error typing."""

import asyncio
import functools
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from prometheus_client import Counter, Histogram
from temporalio import activity
from temporalio.exceptions import ApplicationError

from ballast import chaos
from ballast.db import get_sessionmaker
from ballast.events import apply_step_update, publish, record_event
from ballast.logs import get_logger

log = get_logger(__name__)

ACTIVITY_ATTEMPTS = Counter(
    "ballast_activity_attempts_total", "Activity attempts", ["action", "outcome"]
)
ACTIVITY_DURATION = Histogram(
    "ballast_activity_duration_seconds",
    "Activity attempt duration",
    ["action"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
)

ActivityFn = Callable[[dict[str, Any]], Awaitable[Any]]

REGISTRY: dict[str, Any] = {}


def fail(message: str, error_type: str, *, retryable: bool = False, details: dict | None = None) -> ApplicationError:
    return ApplicationError(message, details or {}, type=error_type, non_retryable=not retryable)


async def _track(call: dict[str, Any], event_type: str, message: str, level: str, step_values: dict, data: dict) -> None:
    try:
        tenant_id = uuid.UUID(call["tenant_id"])
        execution_id = uuid.UUID(call["execution_id"])
        async with get_sessionmaker()() as session:
            if step_values and not call.get("compensation"):
                await apply_step_update(session, execution_id=execution_id, step_id=call["step_id"], values=step_values)
            event = await record_event(
                session,
                tenant_id=tenant_id,
                execution_id=execution_id,
                type=event_type,
                message=message,
                step_id=call["step_id"],
                level=level,
                data=data,
                event_uid=f"{activity.info().activity_id}:{activity.info().attempt}:{event_type}:{activity.info().workflow_run_id}",
            )
            await session.commit()
        if event:
            await publish(tenant_id, event)
            await publish(tenant_id, {"kind": "execution.updated", "execution_id": call["execution_id"]})
    except Exception as exc:  # noqa: BLE001 - tracking must never break the business activity
        log.warning("activity.track_failed", error=str(exc))


def tracked(name: str, *, heartbeat: bool = False) -> Callable[[ActivityFn], Any]:
    def decorator(fn: ActivityFn) -> Any:
        @activity.defn(name=name)
        @functools.wraps(fn)
        async def wrapper(call: dict[str, Any]) -> Any:
            info = activity.info()
            attempt = info.attempt
            label = call.get("step_name") or call.get("step_id")
            comp = " (compensation)" if call.get("compensation") else ""

            if await chaos.consume_crash_if_matches(name):
                await _track(
                    call,
                    "worker.crashed",
                    f"Simulated worker crash while executing {name}{comp} - Temporal will reschedule it",
                    "error",
                    {},
                    {"worker": info.task_queue, "pid": os.getpid(), "attempt": attempt},
                )
                log.error("chaos.worker_crash", action=name, pid=os.getpid())
                os._exit(137)  # hard kill: no cleanup, no graceful shutdown - like an OOM kill

            if attempt > 1:
                await _track(
                    call,
                    "activity.retrying",
                    f"{label}{comp}: attempt {attempt}/{call.get('max_attempts', '?')}",
                    "warning",
                    {"status": "retrying", "attempts": attempt},
                    {"attempt": attempt, "action": name},
                )
            elif not call.get("compensation"):
                await _track_attempts_only(call, attempt)

            t0 = time.perf_counter()
            hb_task = asyncio.create_task(_heartbeat_loop()) if heartbeat else None
            try:
                result = await fn(call)
            except Exception as exc:
                elapsed = time.perf_counter() - t0
                ACTIVITY_DURATION.labels(name).observe(elapsed)
                retryable = not (isinstance(exc, ApplicationError) and exc.non_retryable)
                will_retry = retryable and attempt < int(call.get("max_attempts") or 1)
                ACTIVITY_ATTEMPTS.labels(name, "retry" if will_retry else "failed").inc()
                err_type = exc.type if isinstance(exc, ApplicationError) and exc.type else exc.__class__.__name__
                await _track(
                    call,
                    "activity.attempt_failed",
                    f"{label}{comp}: attempt {attempt} failed ({err_type}: {exc})"
                    + (" - retrying with backoff" if will_retry else " - giving up"),
                    "warning" if will_retry else "error",
                    {"status": "retrying" if will_retry else None, "attempts": attempt},
                    {"attempt": attempt, "error_type": err_type, "error": str(exc)[:500], "will_retry": will_retry,
                     "duration_ms": int(elapsed * 1000), "action": name},
                )
                if isinstance(exc, ApplicationError):
                    raise
                raise ApplicationError(str(exc) or exc.__class__.__name__, type=exc.__class__.__name__) from exc
            finally:
                if hb_task:
                    hb_task.cancel()
            ACTIVITY_DURATION.labels(name).observe(time.perf_counter() - t0)
            ACTIVITY_ATTEMPTS.labels(name, "success").inc()
            return result

        REGISTRY[name] = wrapper
        return wrapper

    return decorator


async def _track_attempts_only(call: dict[str, Any], attempt: int) -> None:
    try:
        async with get_sessionmaker()() as session:
            await apply_step_update(
                session,
                execution_id=uuid.UUID(call["execution_id"]),
                step_id=call["step_id"],
                values={"attempts": attempt},
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        log.warning("activity.track_failed", error=str(exc))


async def _heartbeat_loop() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(10)
