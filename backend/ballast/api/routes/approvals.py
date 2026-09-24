"""Human-in-the-loop approvals with segregation of duties and optimistic concurrency."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, forbidden, not_found
from ballast.config import get_settings
from ballast.events import publish
from ballast.models import Approval, ApprovalStatus, Execution, Tenant
from ballast.permissions import Perm, can_decide_for_role
from ballast.temporal_client import get_temporal_client

router = APIRouter(prefix="/approvals", tags=["approvals"])


class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field(default="", max_length=2000)


@router.get("")
async def list_approvals(
    status: str = "pending",
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require(Perm.APPROVAL_READ)),
    db: AsyncSession = Depends(get_db),
):
    cond = [Approval.tenant_id == principal.tenant_id]
    if status != "all":
        cond.append(Approval.status.in_(status.split(",")))
    rows = (
        await db.execute(
            select(Approval, Execution)
            .join(Execution, Execution.id == Approval.execution_id)
            .where(*cond)
            .order_by(Approval.created_at.desc())
            .limit(limit)
        )
    ).all()
    counts = dict(
        (await db.execute(
            select(Approval.status, func.count()).where(Approval.tenant_id == principal.tenant_id).group_by(Approval.status)
        )).all()
    )
    return {"items": [ser.approval(a, e) for a, e in rows], "counts": counts}


@router.get("/{approval_id}")
async def get_approval(
    approval_id: uuid.UUID,
    principal: Principal = Depends(require(Perm.APPROVAL_READ)),
    db: AsyncSession = Depends(get_db),
):
    row = (
        await db.execute(
            select(Approval, Execution)
            .join(Execution, Execution.id == Approval.execution_id)
            .where(Approval.id == approval_id, Approval.tenant_id == principal.tenant_id)
        )
    ).first()
    if row is None:
        raise not_found("Approval")
    return ser.approval(row[0], row[1])


@router.post("/{approval_id}/decision")
async def decide(
    approval_id: uuid.UUID,
    body: DecisionIn,
    request: Request,
    principal: Principal = Depends(require(Perm.APPROVAL_DECIDE)),
    db: AsyncSession = Depends(get_db),
):
    row = (
        await db.execute(
            select(Approval, Execution)
            .join(Execution, Execution.id == Approval.execution_id)
            .where(Approval.id == approval_id, Approval.tenant_id == principal.tenant_id)
        )
    ).first()
    if row is None:
        raise not_found("Approval")
    approval, execution = row
    if approval.status != ApprovalStatus.PENDING:
        raise AppError(409, "already_decided", f"Approval is already {approval.status}")
    if not can_decide_for_role(principal.role, approval.required_role):
        raise forbidden(f"This approval requires the '{approval.required_role}' role")
    if body.decision == "rejected" and not body.comment.strip():
        raise AppError(422, "comment_required", "A comment is required when rejecting")

    tenant = await db.get(Tenant, principal.tenant_id)
    sod = (tenant.settings or {}).get("enforce_segregation_of_duties", get_settings().enforce_segregation_of_duties)
    if sod and principal.user_id and execution.started_by_user_id == principal.user_id:
        raise forbidden("Segregation of duties: you cannot approve an execution you started")

    now = datetime.now(UTC)
    # Optimistic concurrency: only one reviewer can move it out of 'pending'.
    result = await db.execute(
        update(Approval)
        .where(Approval.id == approval.id, Approval.status == ApprovalStatus.PENDING)
        .values(
            status=ApprovalStatus.APPROVED if body.decision == "approved" else ApprovalStatus.REJECTED,
            decided_by_user_id=principal.user_id,
            decided_by_label=principal.label,
            comment=body.comment or None,
            decided_at=now,
        )
    )
    if result.rowcount != 1:
        await db.rollback()
        raise AppError(409, "already_decided", "Someone else decided this approval first")

    try:
        client = await get_temporal_client()
        await client.get_workflow_handle(execution.workflow_id).signal(
            "decide",
            {
                "step_id": approval.step_id,
                "decision": body.decision,
                "comment": body.comment,
                "decided_by": principal.label,
                "approval_id": str(approval.id),
            },
        )
    except Exception as exc:  # noqa: BLE001 - keep DB and workflow consistent: undo the decision
        await db.rollback()
        raise AppError(503, "temporal_unavailable", "Workflow engine unreachable; decision not recorded") from exc

    await audit(db, request, principal, f"approval.{body.decision}", "approval", str(approval.id),
                {"execution_id": str(execution.id), "step_id": approval.step_id, "comment": body.comment})
    await db.commit()
    await publish(principal.tenant_id, {"kind": "approval.updated", "approval_id": str(approval.id),
                                        "execution_id": str(execution.id)})
    await db.refresh(approval)
    return ser.approval(approval, execution)
