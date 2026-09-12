"""Tamper-evident audit log.

Each record stores ``hash = sha256(prev_hash || canonical(record))`` per tenant, so deleting or editing
any historical row breaks the chain and is detected by ``verify_chain``. A transaction-scoped advisory
lock serialises writers per tenant so the chain is always linear.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.models import AuditLog

GENESIS = "0" * 64


def _canonical(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)


def _compute_hash(prev_hash: str, record: dict[str, Any]) -> str:
    return hashlib.sha256((prev_hash + _canonical(record)).encode()).hexdigest()


def _hashable(entry: AuditLog) -> dict[str, Any]:
    return {
        "tenant_id": str(entry.tenant_id) if entry.tenant_id else None,
        "actor_type": entry.actor_type,
        "actor_id": entry.actor_id,
        "actor_label": entry.actor_label,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "details": entry.details,
        "created_at": entry.created_at.astimezone(UTC).isoformat(),
    }


async def write_audit(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID | None,
    actor_type: str,
    actor_id: str | None,
    actor_label: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
) -> AuditLog:
    lock_key = str(tenant_id or "platform")
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": "audit:" + lock_key})
    prev = (
        await session.execute(
            select(AuditLog.hash)
            .where(AuditLog.tenant_id == tenant_id if tenant_id else AuditLog.tenant_id.is_(None))
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_type=actor_type,
        actor_id=actor_id,
        actor_label=actor_label,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=json.loads(json.dumps(details or {}, default=str)),
        ip=ip,
        user_agent=(user_agent or "")[:400] or None,
        request_id=request_id,
        created_at=datetime.now(UTC),
        prev_hash=prev or GENESIS,
        hash="",
    )
    entry.hash = _compute_hash(entry.prev_hash, _hashable(entry))
    session.add(entry)
    await session.flush()
    return entry


async def verify_chain(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, Any]:
    rows = (
        (await session.execute(select(AuditLog).where(AuditLog.tenant_id == tenant_id).order_by(AuditLog.id)))
        .scalars()
        .all()
    )
    prev = GENESIS
    for row in rows:
        if row.prev_hash != prev or _compute_hash(prev, _hashable(row)) != row.hash:
            return {"valid": False, "checked": len(rows), "broken_at_id": row.id}
        prev = row.hash
    return {"valid": True, "checked": len(rows), "head": prev}
