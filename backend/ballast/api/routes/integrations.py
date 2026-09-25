"""Integrations ("tools"): per-tenant endpoint, encrypted credentials, action allow-list, health test."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.models import Integration
from ballast.permissions import Perm
from ballast.security import decrypt_json, encrypt_json
from ballast.templates.catalog import INTEGRATION_ACTIONS
from ballast.worker.integrations import health

router = APIRouter(prefix="/integrations", tags=["integrations"])


class IntegrationPatchIn(BaseModel):
    enabled: bool | None = None
    base_url: HttpUrl | None = None
    allowed_actions: list[str] | None = Field(default=None, max_length=50)
    api_key: str | None = Field(default=None, min_length=8, max_length=500)  # write-only
    timeout_s: float | None = Field(default=None, ge=1, le=60)


async def _get(db: AsyncSession, principal: Principal, integration_id: uuid.UUID) -> Integration:
    row = (
        await db.execute(
            select(Integration).where(Integration.id == integration_id, Integration.tenant_id == principal.tenant_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Integration")
    return row


@router.get("")
async def list_integrations(principal: Principal = Depends(require(Perm.INTEGRATION_READ)), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(Integration).where(Integration.tenant_id == principal.tenant_id).order_by(Integration.name))
    ).scalars().all()
    return {
        "items": [
            {**ser.integration(r, bool(r.credentials_encrypted)), "available_actions": INTEGRATION_ACTIONS.get(r.key, [])}
            for r in rows
        ]
    }


@router.patch("/{integration_id}")
async def update_integration(
    integration_id: uuid.UUID, body: IntegrationPatchIn, request: Request,
    principal: Principal = Depends(require(Perm.INTEGRATION_WRITE)), db: AsyncSession = Depends(get_db),
):
    row = await _get(db, principal, integration_id)
    changes: dict = {}
    if body.enabled is not None:
        row.enabled = body.enabled
        changes["enabled"] = body.enabled
    if body.base_url is not None:
        row.base_url = str(body.base_url).rstrip("/")
        changes["base_url"] = row.base_url
    if body.allowed_actions is not None:
        valid = set(INTEGRATION_ACTIONS.get(row.key, []))
        unknown = [a for a in body.allowed_actions if a not in valid]
        if unknown:
            raise AppError(422, "unknown_actions", f"Actions not provided by this integration: {unknown}")
        row.allowed_actions = sorted(set(body.allowed_actions))
        changes["allowed_actions"] = row.allowed_actions
    if body.api_key is not None:
        creds = decrypt_json(row.credentials_encrypted)
        creds["api_key"] = body.api_key
        row.credentials_encrypted = encrypt_json(creds)
        changes["credentials"] = "rotated"  # never log secret material
    if body.timeout_s is not None:
        row.config = {**(row.config or {}), "timeout_s": body.timeout_s}
        changes["timeout_s"] = body.timeout_s
    await audit(db, request, principal, "integration.update", "integration", str(row.id), {"key": row.key, **changes})
    await db.commit()
    return {**ser.integration(row, bool(row.credentials_encrypted)), "available_actions": INTEGRATION_ACTIONS.get(row.key, [])}


@router.post("/{integration_id}/test")
async def test_integration(
    integration_id: uuid.UUID,
    principal: Principal = Depends(require(Perm.INTEGRATION_READ)), db: AsyncSession = Depends(get_db),
):
    row = await _get(db, principal, integration_id)
    ok, latency_ms, error = await health(row.base_url, decrypt_json(row.credentials_encrypted).get("api_key", ""))
    row.last_health_ok = ok
    row.last_health_at = datetime.now(UTC)
    await db.commit()
    return {"ok": ok, "latency_ms": latency_ms, "error": error}
