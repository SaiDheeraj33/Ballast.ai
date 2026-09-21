"""Execution lifecycle service shared by the API and the background reconciler.

Start protocol (transactional-outbox style):
  1. In ONE DB transaction: persist the execution (status=pending) + its planned steps (+ idempotency record).
  2. After commit, start the Temporal workflow with a deterministic workflow id and REJECT_DUPLICATE.
  3. If step 2 fails (Temporal down, process crash) the reconciler retries it later. Because the
     workflow id is deterministic, a double start is impossible - Temporal rejects the duplicate.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from ballast.config import get_settings
from ballast.expressions import ExpressionError, evaluate
from ballast.logs import get_logger
from ballast.models import (
    Document,
    Execution,
    ExecutionStatus,
    ExecutionStep,
    TemplateVersion,
    WorkflowTemplate,
)
from ballast.templates.catalog import action_attempts_map, action_queue_map, action_timeout_map

log = get_logger(__name__)

WORKFLOW_TYPE = "TemplateWorkflow"


class InputValidationError(Exception):
    def __init__(self, errors: list[dict[str, Any]]):
        super().__init__("Input does not match the template input schema")
        self.errors = errors


def validate_input(schema: dict[str, Any], data: dict[str, Any]) -> None:
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = [
        {"path": "/".join(str(p) for p in e.absolute_path) or "(root)", "message": e.message}
        for e in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    ]
    if errors:
        raise InputValidationError(errors)


async def load_template_version(
    db: AsyncSession, tenant_id: uuid.UUID, template_key: str, version: int | None = None
) -> tuple[WorkflowTemplate, TemplateVersion] | None:
    template = (
        await db.execute(
            select(WorkflowTemplate).where(WorkflowTemplate.tenant_id == tenant_id, WorkflowTemplate.key == template_key)
        )
    ).scalar_one_or_none()
    if template is None:
        return None
    tv = (
        await db.execute(
            select(TemplateVersion).where(
                TemplateVersion.template_id == template.id,
                TemplateVersion.version == (version or template.current_version),
            )
        )
    ).scalar_one_or_none()
    return (template, tv) if tv else None


async def create_execution(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    template: WorkflowTemplate,
    version: TemplateVersion,
    input_data: dict[str, Any],
    started_by_user_id: uuid.UUID | None,
    started_by_api_key_id: uuid.UUID | None,
    started_by_label: str,
    idempotency_key: str | None = None,
    retry_of_id: uuid.UUID | None = None,
) -> Execution:
    """Persist execution + planned steps. Caller owns the transaction (commit)."""
    definition = version.definition
    validate_input(definition.get("input_schema", {"type": "object"}), input_data)

    doc_ids = input_data.get("document_ids") or []
    if doc_ids:
        try:
            parsed = [uuid.UUID(str(d)) for d in doc_ids]
        except ValueError as exc:
            raise InputValidationError([{"path": "document_ids", "message": "Invalid document id"}]) from exc
        owned = (
            await db.execute(select(Document.id).where(Document.tenant_id == tenant_id, Document.id.in_(parsed)))
        ).scalars().all()
        if len(set(owned)) != len(set(parsed)):
            # never reveal whether the document exists in another tenant
            raise InputValidationError([{"path": "document_ids", "message": "One or more documents were not found"}])

    business_key = None
    if definition.get("business_key"):
        try:
            business_key = str(evaluate(definition["business_key"], {"input": input_data}))[:300]
        except ExpressionError:
            business_key = None

    execution_id = uuid.uuid4()
    execution = Execution(
        id=execution_id,
        tenant_id=tenant_id,
        template_id=template.id,
        template_key=template.key,
        template_name=template.name,
        template_version=version.version,
        workflow_id=f"exec-{execution_id}",
        status=ExecutionStatus.PENDING,
        business_key=business_key,
        input=input_data,
        started_by_user_id=started_by_user_id,
        started_by_api_key_id=started_by_api_key_id,
        started_by_label=started_by_label,
        idempotency_key=idempotency_key,
        retry_of_id=retry_of_id,
    )
    db.add(execution)
    await db.flush()
    for position, step in enumerate(definition["steps"]):
        db.add(
            ExecutionStep(
                tenant_id=tenant_id,
                execution_id=execution_id,
                step_id=step["id"],
                name=step["name"],
                type=step["type"],
                action=step.get("action"),
                position=position,
            )
        )
    if doc_ids:
        await db.execute(
            update(Document)
            .where(Document.tenant_id == tenant_id, Document.id.in_([uuid.UUID(str(d)) for d in doc_ids]))
            .values(execution_id=execution_id)
        )
    return execution


def build_workflow_params(execution: Execution, definition: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    return {
        "execution_id": str(execution.id),
        "tenant_id": str(execution.tenant_id),
        "template_key": execution.template_key,
        "template_version": execution.template_version,
        "definition": definition,
        "input": execution.input,
        "queues": {"main": s.task_queue_main, "ai": s.task_queue_ai},
        "action_queues": action_queue_map(),
        "action_timeouts": action_timeout_map(),
        "action_attempts": action_attempts_map(),
    }


async def start_workflow(client: Client, db: AsyncSession, execution: Execution) -> str | None:
    """Start (or adopt) the Temporal workflow for an execution. Idempotent. Commits run_id."""
    version = (
        await db.execute(
            select(TemplateVersion).where(
                TemplateVersion.template_id == execution.template_id,
                TemplateVersion.version == execution.template_version,
            )
        )
    ).scalar_one()
    s = get_settings()
    await db.execute(
        update(Execution).where(Execution.id == execution.id).values(start_attempts=Execution.start_attempts + 1)
    )
    try:
        handle = await client.start_workflow(
            WORKFLOW_TYPE,
            build_workflow_params(execution, version.definition),
            id=execution.workflow_id,
            task_queue=s.task_queue_main,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            memo={"tenant_id": str(execution.tenant_id), "template": execution.template_key},
        )
        run_id = handle.result_run_id or handle.first_execution_run_id
    except WorkflowAlreadyStartedError:
        desc = await client.get_workflow_handle(execution.workflow_id).describe()
        run_id = desc.run_id
        log.info("execution.adopted_existing_workflow", workflow_id=execution.workflow_id)
    await db.execute(
        update(Execution)
        .where(Execution.id == execution.id)
        .values(run_id=run_id, started_at=execution.started_at or datetime.now(UTC))
    )
    await db.commit()
    return run_id
