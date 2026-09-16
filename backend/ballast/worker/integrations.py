"""Authorised, tenant-scoped HTTP client for external systems (the platform's "tools").

Every call goes through three checks before any network I/O:
  1. the integration exists for *this* tenant and is enabled,
  2. the action is in the integration's allow-list (configured by tenant admins),
  3. credentials are decrypted just-in-time and never logged or returned.
Error classification decides retry behaviour: 5xx / 429 / timeouts are retryable; other 4xx are not.
"""

import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select

from ballast.db import get_sessionmaker
from ballast.models import Integration
from ballast.security import decrypt_json
from ballast.worker.activities.base import fail

_CACHE_TTL = 15.0
_cache: dict[tuple[str, str], tuple[float, "IntegrationConfig | None"]] = {}
_http: httpx.AsyncClient | None = None


@dataclass(frozen=True)
class IntegrationConfig:
    key: str
    base_url: str
    enabled: bool
    allowed_actions: tuple[str, ...]
    credentials: dict[str, Any]
    timeout_s: float


def _client() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(limits=httpx.Limits(max_connections=100, max_keepalive_connections=20))
    return _http


async def load_integration(tenant_id: str, key: str) -> IntegrationConfig | None:
    cache_key = (tenant_id, key)
    hit = _cache.get(cache_key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL:
        return hit[1]
    async with get_sessionmaker()() as session:
        row = (
            await session.execute(
                select(Integration).where(Integration.tenant_id == uuid.UUID(tenant_id), Integration.key == key)
            )
        ).scalar_one_or_none()
    cfg = None
    if row is not None:
        cfg = IntegrationConfig(
            key=row.key,
            base_url=row.base_url.rstrip("/"),
            enabled=row.enabled,
            allowed_actions=tuple(row.allowed_actions or []),
            credentials=decrypt_json(row.credentials_encrypted),
            timeout_s=float((row.config or {}).get("timeout_s", 10)),
        )
    _cache[cache_key] = (time.monotonic(), cfg)
    return cfg


async def call(
    call_ctx: dict[str, Any],
    integration: str,
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    idempotent: bool = False,
    allow_404: bool = False,
) -> dict[str, Any]:
    tenant_id, action = call_ctx["tenant_id"], call_ctx["action"]
    cfg = await load_integration(tenant_id, integration)
    if cfg is None:
        raise fail(f"Integration '{integration}' is not configured for this tenant", "IntegrationDisabled")
    if not cfg.enabled:
        raise fail(f"Integration '{integration}' is disabled", "IntegrationDisabled")
    if action not in cfg.allowed_actions:
        raise fail(
            f"Action '{action}' is not authorised on integration '{integration}'",
            "ActionNotAuthorized",
            details={"allowed": list(cfg.allowed_actions)},
        )

    headers = {
        "Authorization": f"Bearer {cfg.credentials.get('api_key', '')}",
        "X-Tenant-ID": tenant_id,
        "X-Request-ID": f"{call_ctx['workflow_id']}:{call_ctx['step_id']}",
        "User-Agent": "Ballast-Worker/1.0",
    }
    if idempotent:
        headers["Idempotency-Key"] = call_ctx["idempotency_key"]
    try:
        resp = await _client().request(
            method, cfg.base_url + path, json=json, params=params, headers=headers, timeout=cfg.timeout_s
        )
    except httpx.TimeoutException as exc:
        raise fail(f"{integration} timed out after {cfg.timeout_s}s", "IntegrationTimeout", retryable=True) from exc
    except httpx.TransportError as exc:
        raise fail(f"{integration} unreachable: {exc.__class__.__name__}", "IntegrationUnavailable", retryable=True) from exc

    if resp.status_code == 404 and allow_404:
        return {"_not_found": True}
    if resp.status_code >= 500 or resp.status_code == 429:
        raise fail(f"{integration} returned HTTP {resp.status_code}", "IntegrationError", retryable=True)
    if resp.status_code in (401, 403):
        raise fail(f"{integration} rejected credentials (HTTP {resp.status_code})", "IntegrationRejected")
    if resp.status_code >= 400:
        raise fail(
            f"{integration} rejected the request (HTTP {resp.status_code}): {resp.text[:200]}", "IntegrationRejected"
        )
    data = resp.json() if resp.content else {}
    if resp.headers.get("Idempotent-Replayed") == "true":
        data["_idempotent_replay"] = True
    return data


async def health(base_url: str, api_key: str) -> tuple[bool, int | None, str | None]:
    try:
        t0 = time.perf_counter()
        resp = await _client().get(base_url.rstrip("/") + "/health", headers={"Authorization": f"Bearer {api_key}"}, timeout=3)
        return resp.status_code == 200, int((time.perf_counter() - t0) * 1000), None
    except httpx.HTTPError as exc:
        return False, None, exc.__class__.__name__
