"""Chaos Lab + read-only view into the sandbox external systems (to prove there are no duplicates)."""

from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ballast import chaos
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError
from ballast.config import get_settings
from ballast.permissions import Perm

router = APIRouter(prefix="/sandbox", tags=["sandbox"])

SYSTEM_PATHS = {
    "crm_customers": "/crm/customers",
    "crm_cases": "/crm/cases",
    "accounts": "/core/accounts",
    "invoices": "/erp/invoices",
    "messages": "/notify/messages",
    "purchase_orders": "/erp/purchase-orders",
}


class ServiceChaosIn(BaseModel):
    failure_rate: float | None = Field(default=None, ge=0, le=1)
    commit_then_fail_rate: float | None = Field(default=None, ge=0, le=1)
    timeout_rate: float | None = Field(default=None, ge=0, le=1)
    latency_ms: int | None = Field(default=None, ge=0, le=20000)
    fail_next: int | None = Field(default=None, ge=0, le=100)


class CrashIn(BaseModel):
    action: str = Field(default="*", max_length=120)


@router.get("/chaos")
async def get_chaos(principal: Principal = Depends(require(Perm.SYSTEM_READ))):
    return {"services": await chaos.get_service_chaos(), "armed_crash": await chaos.get_armed_crash()}


@router.put("/chaos/{service}")
async def set_chaos(
    service: Literal["crm", "kyc", "core", "notify", "erp"], body: ServiceChaosIn, request: Request,
    principal: Principal = Depends(require(Perm.SANDBOX_WRITE)), db=Depends(get_db),
):
    cfg = await chaos.set_service_chaos(service, body.model_dump(exclude_none=True))
    await audit(db, request, principal, "sandbox.chaos_update", "service", service, cfg)
    await db.commit()
    return cfg


@router.post("/chaos/crash-worker")
async def crash_worker(body: CrashIn, request: Request, principal: Principal = Depends(require(Perm.SANDBOX_WRITE)),
                       db=Depends(get_db)):
    await chaos.arm_worker_crash(body.action)
    await audit(db, request, principal, "sandbox.arm_worker_crash", "worker", None, {"action": body.action})
    await db.commit()
    return {"armed": body.action, "message": "The next worker to start a matching activity will hard-crash (exit 137)."}


@router.delete("/chaos")
async def reset(request: Request, principal: Principal = Depends(require(Perm.SANDBOX_WRITE)), db=Depends(get_db)):
    await chaos.reset_chaos()
    await audit(db, request, principal, "sandbox.chaos_reset", "service", None)
    await db.commit()
    return {"reset": True}


@router.get("/systems/{system}")
async def system_records(system: str, principal: Principal = Depends(require(Perm.SYSTEM_READ))) -> dict[str, Any]:
    path = SYSTEM_PATHS.get(system)
    if not path:
        raise AppError(404, "not_found", f"Unknown system. Options: {sorted(SYSTEM_PATHS)}")
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(
                s.mock_services_url.rstrip("/") + path,
                headers={"Authorization": f"Bearer {s.mock_api_key}", "X-Tenant-ID": str(principal.tenant_id)},
            )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise AppError(503, "sandbox_unavailable", f"Sandbox systems unreachable: {exc.__class__.__name__}") from exc
    items = resp.json().get("items", [])
    keys = [i.get("idempotency_key") for i in items if i.get("idempotency_key")]
    return {"items": items, "count": len(items), "duplicate_idempotency_keys": len(keys) - len(set(keys))}
