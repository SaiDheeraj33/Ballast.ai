"""Request dependencies: DB session, authenticated principal (user JWT or API key), RBAC."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api.errors import AppError, forbidden
from ballast.audit import write_audit
from ballast.db import get_sessionmaker
from ballast.models import ApiKey, Membership, Tenant, User
from ballast.permissions import Perm, permissions_for
from ballast.security import constant_time_equals, decode_access_token, parse_api_key_prefix, sha256_hex


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


@dataclass
class Principal:
    tenant_id: uuid.UUID
    tenant_slug: str
    role: str
    label: str
    user_id: uuid.UUID | None = None
    api_key_id: uuid.UUID | None = None
    email: str | None = None
    permissions: frozenset[Perm] = field(default_factory=frozenset)

    @property
    def actor_type(self) -> str:
        return "user" if self.user_id else "api_key"

    @property
    def actor_id(self) -> str:
        return str(self.user_id or self.api_key_id)

    def has(self, perm: Perm) -> bool:
        return perm in self.permissions


def _unauthorized(message: str = "Authentication required") -> AppError:
    return AppError(401, "unauthorized", message, headers={"WWW-Authenticate": "Bearer"})


async def get_principal(request: Request, db: AsyncSession = Depends(get_db)) -> Principal:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise _unauthorized()
    token = header[7:].strip()

    prefix = parse_api_key_prefix(token)
    if prefix:
        key = (await db.execute(select(ApiKey).where(ApiKey.prefix == prefix))).scalar_one_or_none()
        now = datetime.now(UTC)
        if (
            key is None
            or key.revoked_at is not None
            or (key.expires_at and key.expires_at < now)
            or not constant_time_equals(key.key_hash, sha256_hex(token))
        ):
            raise _unauthorized("Invalid API key")
        tenant = await db.get(Tenant, key.tenant_id)
        if tenant is None or not tenant.is_active:
            raise _unauthorized("Tenant inactive")
        if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=1):
            await db.execute(update(ApiKey).where(ApiKey.id == key.id).values(last_used_at=now))
            await db.commit()
        principal = Principal(
            tenant_id=key.tenant_id, tenant_slug=tenant.slug, role=key.role, label=f"api-key:{key.name}",
            api_key_id=key.id, permissions=permissions_for(key.role),
        )
    else:
        try:
            claims = decode_access_token(token)
        except jwt.ExpiredSignatureError as exc:
            raise _unauthorized("Access token expired") from exc
        except jwt.InvalidTokenError as exc:
            raise _unauthorized("Invalid access token") from exc
        user_id, tenant_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["tid"])
        # Re-check membership on every request: role changes / removals take effect immediately.
        row = (
            await db.execute(
                select(Membership.role, User.email, User.is_active, Tenant.slug, Tenant.is_active)
                .join(User, User.id == Membership.user_id)
                .join(Tenant, Tenant.id == Membership.tenant_id)
                .where(Membership.user_id == user_id, Membership.tenant_id == tenant_id)
            )
        ).first()
        if row is None or not row[2] or not row[4]:
            raise _unauthorized("Membership no longer valid")
        principal = Principal(
            tenant_id=tenant_id, tenant_slug=row[3], role=row[0], label=row[1], user_id=user_id, email=row[1],
            permissions=permissions_for(row[0]),
        )
    request.state.principal = principal
    from structlog.contextvars import bind_contextvars

    bind_contextvars(tenant_id=str(principal.tenant_id), actor=principal.label)
    return principal


def require(perm: Perm):
    async def _dep(principal: Principal = Depends(get_principal)) -> Principal:
        if not principal.has(perm):
            raise forbidden(f"Missing permission '{perm.value}' (role: {principal.role})")
        return principal

    return _dep


async def audit(
    db: AsyncSession,
    request: Request,
    principal: Principal | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict | None = None,
    *,
    tenant_id: uuid.UUID | None = None,
    actor_label: str | None = None,
) -> None:
    await write_audit(
        db,
        tenant_id=principal.tenant_id if principal else tenant_id,
        actor_type=principal.actor_type if principal else "user",
        actor_id=principal.actor_id if principal else None,
        actor_label=principal.label if principal else (actor_label or "anonymous"),
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        request_id=getattr(request.state, "request_id", None),
    )


def client_ip(request: Request) -> str | None:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None
