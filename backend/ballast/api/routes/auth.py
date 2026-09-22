"""Authentication: password login, rotating refresh tokens (httpOnly cookie) with reuse detection."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api.deps import Principal, audit, client_ip, get_db, get_principal
from ballast.api.errors import AppError
from ballast.api.middleware import check_login_rate
from ballast.config import get_settings
from ballast.models import Membership, RefreshToken, Tenant, User
from ballast.permissions import ROLE_DESCRIPTIONS, Role, permissions_for
from ballast.security import (
    create_access_token,
    dummy_verify,
    generate_refresh_token,
    sha256_hex,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "ballast_refresh"
MAX_FAILED_LOGINS = 8
LOCKOUT_MINUTES = 10


class LoginIn(BaseModel):
    # plain pattern (not EmailStr): reserved demo domains such as *.test must be accepted
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
    password: str = Field(min_length=1, max_length=200)
    tenant_slug: str | None = None


class SwitchTenantIn(BaseModel):
    tenant_id: uuid.UUID


async def _memberships(db: AsyncSession, user_id: uuid.UUID) -> list[dict]:
    rows = (
        await db.execute(
            select(Tenant.id, Tenant.name, Tenant.slug, Membership.role)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(Membership.user_id == user_id, Tenant.is_active.is_(True))
            .order_by(Tenant.name)
        )
    ).all()
    return [{"tenant_id": str(r[0]), "tenant_name": r[1], "tenant_slug": r[2], "role": r[3]} for r in rows]


def _set_refresh_cookie(response: Response, raw: str) -> None:
    s = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        raw,
        max_age=s.refresh_token_ttl_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/api/v1/auth",
    )


async def _issue_session(
    db: AsyncSession, request: Request, response: Response, user: User, tenant_id: uuid.UUID, role: str,
    family_id: uuid.UUID | None = None,
) -> dict:
    s = get_settings()
    access, ttl = create_access_token(user_id=user.id, tenant_id=tenant_id, role=role, email=user.email)
    raw, digest = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            tenant_id=tenant_id,
            token_hash=digest,
            family_id=family_id or uuid.uuid4(),
            expires_at=datetime.now(UTC) + timedelta(days=s.refresh_token_ttl_days),
            user_agent=(request.headers.get("user-agent") or "")[:400],
            ip=client_ip(request),
        )
    )
    _set_refresh_cookie(response, raw)
    memberships = await _memberships(db, user.id)
    current = next((m for m in memberships if m["tenant_id"] == str(tenant_id)), None)
    return {
        "access_token": access,
        "token_type": "bearer",
        "expires_in": ttl,
        "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name,
                 "is_platform_admin": user.is_platform_admin},
        "tenant": current,
        "role": role,
        "permissions": sorted(p.value for p in permissions_for(role)),
        "memberships": memberships,
    }


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    email = body.email.lower()
    if not await check_login_rate(client_ip(request) or "unknown", email):
        raise AppError(429, "rate_limited", "Too many login attempts, please wait a minute")

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    now = datetime.now(UTC)
    if user is None:
        dummy_verify()
        raise AppError(401, "invalid_credentials", "Invalid email or password")
    if user.locked_until and user.locked_until > now:
        raise AppError(423, "account_locked", "Account temporarily locked after repeated failed logins")
    if not user.is_active or not verify_password(body.password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_count = 0
        await db.commit()
        raise AppError(401, "invalid_credentials", "Invalid email or password")

    memberships = await _memberships(db, user.id)
    if not memberships:
        raise AppError(403, "no_membership", "User does not belong to any active organisation")
    chosen = next((m for m in memberships if m["tenant_slug"] == body.tenant_slug), memberships[0])

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    result = await _issue_session(db, request, response, user, uuid.UUID(chosen["tenant_id"]), chosen["role"])
    await audit(db, request, None, "auth.login", "user", str(user.id), {"tenant": chosen["tenant_slug"]},
                tenant_id=uuid.UUID(chosen["tenant_id"]), actor_label=user.email)
    await db.commit()
    return result


@router.post("/refresh")
async def refresh(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise AppError(401, "no_refresh_token", "No refresh token")
    token = (await db.execute(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw)))).scalar_one_or_none()
    now = datetime.now(UTC)
    if token is None or token.expires_at < now:
        raise AppError(401, "invalid_refresh_token", "Session expired, please sign in again")
    if token.revoked_at is not None:
        # Reuse of a rotated token => likely theft. Revoke the whole family.
        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await db.commit()
        response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
        raise AppError(401, "refresh_token_reused", "Session invalidated for security reasons")

    user = await db.get(User, token.user_id)
    membership = (
        await db.execute(
            select(Membership).where(Membership.user_id == token.user_id, Membership.tenant_id == token.tenant_id)
        )
    ).scalar_one_or_none()
    if user is None or not user.is_active or membership is None:
        raise AppError(401, "invalid_refresh_token", "Session no longer valid")
    token.revoked_at = now
    result = await _issue_session(db, request, response, user, token.tenant_id, membership.role, token.family_id)
    await db.commit()
    return result


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        token = (
            await db.execute(select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw)))
        ).scalar_one_or_none()
        if token:
            await db.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == token.family_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
            )
            await db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    response.status_code = 204
    return response


@router.post("/switch-tenant")
async def switch_tenant(
    body: SwitchTenantIn, request: Request, response: Response,
    principal: Principal = Depends(get_principal), db: AsyncSession = Depends(get_db),
):
    if principal.user_id is None:
        raise AppError(400, "not_supported", "API keys are bound to a single tenant")
    membership = (
        await db.execute(
            select(Membership).where(Membership.user_id == principal.user_id, Membership.tenant_id == body.tenant_id)
        )
    ).scalar_one_or_none()
    if membership is None:
        raise AppError(403, "forbidden", "You are not a member of that organisation")
    user = await db.get(User, principal.user_id)
    result = await _issue_session(db, request, response, user, body.tenant_id, membership.role)
    await audit(db, request, None, "auth.switch_tenant", "tenant", str(body.tenant_id),
                tenant_id=body.tenant_id, actor_label=user.email)
    await db.commit()
    return result


@router.get("/me")
async def me(principal: Principal = Depends(get_principal), db: AsyncSession = Depends(get_db)):
    memberships = await _memberships(db, principal.user_id) if principal.user_id else []
    return {
        "user": {"id": principal.actor_id, "email": principal.email, "label": principal.label},
        "tenant": {"tenant_id": str(principal.tenant_id), "tenant_slug": principal.tenant_slug},
        "role": principal.role,
        "permissions": sorted(p.value for p in principal.permissions),
        "memberships": memberships,
        "roles": {r.value: ROLE_DESCRIPTIONS[r] for r in Role},
    }
