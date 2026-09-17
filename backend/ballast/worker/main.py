"""Worker process entrypoint.

    python -m ballast.worker.main --queues main      # workflows + integration activities
    python -m ballast.worker.main --queues ai        # LLM activities (isolated, concurrency-limited)

Separating the AI queue is a deliberate production choice: slow, resource-hungry model calls can
never starve the orchestration or integration workers, and each pool scales independently.
"""

import argparse
import asyncio
import os
import signal
import socket
from datetime import timedelta

from prometheus_client import start_http_server
from temporalio.worker import Worker

from ballast.config import get_settings
from ballast.logs import configure_logging, get_logger
from ballast.temporal_client import connect_temporal
from ballast.worker.activities.agents import AGENT_AI_ACTIVITIES, AGENT_MAIN_ACTIVITIES
from ballast.worker.activities.business import ai_queue_activities, main_queue_activities
from ballast.worker.activities.platform import PLATFORM_ACTIVITIES
from ballast.worker.agent_workflows import AGENT_WORKFLOWS
from ballast.worker.reconciler import run_reconciler
from ballast.worker.workflow import TemplateWorkflow


async def run(queues: list[str]) -> None:
    settings = get_settings()
    configure_logging("worker-" + "-".join(queues))
    log = get_logger("worker")
    settings.assert_safe_for_production()

    try:
        start_http_server(settings.worker_metrics_port)
    except OSError:
        log.warning("worker.metrics_port_in_use", port=settings.worker_metrics_port)

    client = await connect_temporal(max_wait_s=300)
    identity = f"{'+'.join(queues)}@{socket.gethostname()}:{os.getpid()}"
    workers: list[Worker] = []
    if "main" in queues:
        workers.append(
            Worker(
                client,
                task_queue=settings.task_queue_main,
                workflows=[TemplateWorkflow, *AGENT_WORKFLOWS],
                activities=[*PLATFORM_ACTIVITIES, *main_queue_activities(), *AGENT_MAIN_ACTIVITIES],
                max_concurrent_activities=settings.worker_max_concurrent_activities,
                identity=identity,
                graceful_shutdown_timeout=timedelta(seconds=20),
            )
        )
    if "ai" in queues:
        workers.append(
            Worker(
                client,
                task_queue=settings.task_queue_ai,
                activities=[*ai_queue_activities(), *AGENT_AI_ACTIVITIES],
                max_concurrent_activities=settings.worker_ai_max_concurrent_activities,
                identity=identity,
            )
        )
    if not workers:
        raise SystemExit("No queues selected")

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows dev
            pass

    tasks = [asyncio.create_task(w.run()) for w in workers]
    if "main" in queues:
        tasks.append(asyncio.create_task(run_reconciler(client, stop)))
    log.info("worker.started", queues=queues, identity=identity, llm_provider=settings.llm_provider)

    await stop.wait()
    log.info("worker.shutting_down")
    await asyncio.gather(*(w.shutdown() for w in workers), return_exceptions=True)
    for t in tasks:
        t.cancel()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queues", default="main,ai", help="comma separated: main,ai")
    args = parser.parse_args()
    asyncio.run(run([q.strip() for q in args.queues.split(",") if q.strip()]))


if __name__ == "__main__":
    main()
