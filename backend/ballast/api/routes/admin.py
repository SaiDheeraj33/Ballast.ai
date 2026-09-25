"""Audit trail, members & roles, API keys."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.audit import verify_chain
from ballast.models import ApiKey, AuditLog, Membership, User
from ballast.permissions import ROLE_DESCRIPTIONS, Perm, Role
from ballast.security import generate_api_key, hash_password

router = APIRouter(tags=["admin"])


# ------------------------------------------------------------------ audit
@router.get("/audit")
async def list_audit(
    action: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    before_id: int | None = None,
    principal: Principal = Depends(require(Perm.AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    cond = [AuditLog.tenant_id == principal.tenant_id]
    if action:
        cond.append(AuditLog.action.ilike(f"{action}%"))
    if before_id:
        cond.append(AuditLog.id < before_id)
    rows = (await db.execute(select(AuditLog).where(*cond).order_by(AuditLog.id.desc()).limit(limit))).scalars().all()
    total = (await db.execute(select(func.count()).select_from(AuditLog).where(AuditLog.tenant_id == principal.tenant_id))).scalar_one()
    return {"items": [ser.audit_entry(r) for r in rows], "total": total}


@router.get("/audit/verify")
async def verify_audit(principal: Principal = Depends(require(Perm.AUDIT_READ)), db: AsyncSession = Depends(get_db)):
    return await verify_chain(db, principal.tenant_id)


# ------------------------------------------------------------------ members
class MemberInviteIn(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
    full_name: str = Field(min_length=2, max_length=200)
    role: Role
    temporary_password: str = Field(min_length=10, max_length=200)


class MemberPatchIn(BaseModel):
    role: Role


@router.get("/members")
async def list_members(principal: Principal = Depends(require(Perm.MEMBER_READ)), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(Membership, User).join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == principal.tenant_id).order_by(User.full_name)
        )
    ).all()
    return {
        "items": [
            {"membership_id": str(m.id), "user_id": str(u.id), "email": u.email, "full_name": u.full_name,
             "role": m.role, "is_active": u.is_active, "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
             "joined_at": m.created_at.isoformat()}
            for m, u in rows
        ],
        "roles": {r.value: ROLE_DESCRIPTIONS[r] for r in Role},
    }


@router.post("/members", status_code=201)
async def invite_member(body: MemberInviteIn, request: Request, principal: Principal = Depends(require(Perm.MEMBER_WRITE)),
                        db: AsyncSession = Depends(get_db)):
    email = body.email.lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        user = User(email=email, full_name=body.full_name, password_hash=hash_password(body.temporary_password))
        db.add(user)
        await db.flush()
    existing = (
        await db.execute(select(Membership).where(Membership.tenant_id == principal.tenant_id, Membership.user_id == user.id))
    ).scalar_one_or_none()
    if existing:
        raise AppError(409, "already_member", "User is already a member of this organisation")
    m = Membership(tenant_id=principal.tenant_id, user_id=user.id, role=body.role.value)
    db.add(m)
    await audit(db, request, principal, "member.invite", "user", str(user.id), {"email": email, "role": body.role.value})
    await db.commit()
    return {"membership_id": str(m.id), "user_id": str(user.id), "email": email, "role": m.role}


async def _admin_count(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    return (await db.execute(
        select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant_id, Membership.role == Role.ADMIN)
    )).scalar_one()


@router.patch("/members/{membership_id}")
async def change_role(membership_id: uuid.UUID, body: MemberPatchIn, request: Request,
                      principal: Principal = Depends(require(Perm.MEMBER_WRITE)), db: AsyncSession = Depends(get_db)):
    m = (await db.execute(select(Membership).where(Membership.id == membership_id, Membership.tenant_id == principal.tenant_id))
         ).scalar_one_or_none()
    if m is None:
        raise not_found("Member")
    if m.role == Role.ADMIN and body.role != Role.ADMIN and await _admin_count(db, principal.tenant_id) <= 1:
        raise AppError(409, "last_admin", "An organisation must keep at least one admin")
    old = m.role
    m.role = body.role.value
    await audit(db, request, principal, "member.role_change", "membership", str(m.id), {"from": old, "to": m.role})
    await db.commit()
    return {"membership_id": str(m.id), "role": m.role}


@router.delete("/members/{membership_id}", status_code=204)
async def remove_member(membership_id: uuid.UUID, request: Request,
                        principal: Principal = Depends(require(Perm.MEMBER_WRITE)), db: AsyncSession = Depends(get_db)):
    m = (await db.execute(select(Membership).where(Membership.id == membership_id, Membership.tenant_id == principal.tenant_id))
         ).scalar_one_or_none()
    if m is None:
        raise not_found("Member")
    if m.user_id == principal.user_id:
        raise AppError(409, "cannot_remove_self", "You cannot remove yourself")
    if m.role == Role.ADMIN and await _admin_count(db, principal.tenant_id) <= 1:
        raise AppError(409, "last_admin", "An organisation must keep at least one admin")
    await db.delete(m)
    await audit(db, request, principal, "member.remove", "membership", str(membership_id))
    await db.commit()


# ------------------------------------------------------------------ API keys
class ApiKeyIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    role: Role = Role.OPERATOR
    expires_in_days: int | None = Field(default=90, ge=1, le=730)


@router.get("/api-keys")
async def list_keys(principal: Principal = Depends(require(Perm.APIKEY_WRITE)), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(ApiKey).where(ApiKey.tenant_id == principal.tenant_id).order_by(ApiKey.created_at.desc()))
            ).scalars().all()
    return {"items": [ser.api_key(k) for k in rows]}


@router.post("/api-keys", status_code=201)
async def create_key(body: ApiKeyIn, request: Request, principal: Principal = Depends(require(Perm.APIKEY_WRITE)),
                     db: AsyncSession = Depends(get_db)):
    if body.role == Role.ADMIN:
        raise AppError(422, "role_not_allowed", "API keys cannot have the admin role")
    raw, prefix, digest = generate_api_key()
    key = ApiKey(
        tenant_id=principal.tenant_id, name=body.name, prefix=prefix, key_hash=digest, role=body.role.value,
        created_by_user_id=principal.user_id,
        expires_at=datetime.now(UTC) + timedelta(days=body.expires_in_days) if body.expires_in_days else None,
    )
    db.add(key)
    await db.flush()
    await audit(db, request, principal, "apikey.create", "api_key", str(key.id), {"name": body.name, "role": body.role.value})
    await db.commit()
    return {**ser.api_key(key), "key": raw, "warning": "Store this key now - it will never be shown again."}


@router.delete("/api-keys/{key_id}", status_code=204)
async def revoke_key(key_id: uuid.UUID, request: Request, principal: Principal = Depends(require(Perm.APIKEY_WRITE)),
                     db: AsyncSession = Depends(get_db)):
    key = (await db.execute(select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if key is None:
        raise not_found("API key")
    key.revoked_at = datetime.now(UTC)
    await audit(db, request, principal, "apikey.revoke", "api_key", str(key.id), {"name": key.name})
    await db.commit()
