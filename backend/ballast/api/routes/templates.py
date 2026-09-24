"""Workflow templates: immutable versions, static validation, action catalog."""

import re
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.api import serializers as ser
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.models import Execution, TemplateVersion, WorkflowTemplate
from ballast.permissions import Perm
from ballast.templates.catalog import ACTIONS
from ballast.templates.definition import TemplateValidationError, validate_definition

router = APIRouter(tags=["templates"])


class TemplateCreateIn(BaseModel):
    key: str = Field(min_length=3, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]+$")
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=2000)
    category: str = Field(default="general", max_length=64)
    definition: dict[str, Any]


class VersionCreateIn(BaseModel):
    definition: dict[str, Any]
    changelog: str = Field(default="", max_length=2000)


class TemplatePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class ValidateIn(BaseModel):
    definition: dict[str, Any]


def _validate(definition: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_definition(definition).model_dump(exclude_none=True)
    except TemplateValidationError as exc:
        raise AppError(422, "invalid_template", "Template definition is invalid", exc.errors) from exc


async def _get_template(db: AsyncSession, principal: Principal, key: str) -> WorkflowTemplate:
    t = (
        await db.execute(
            select(WorkflowTemplate).where(WorkflowTemplate.tenant_id == principal.tenant_id, WorkflowTemplate.key == key)
        )
    ).scalar_one_or_none()
    if t is None:
        raise not_found("Template")
    return t


@router.get("/actions")
async def list_actions(principal: Principal = Depends(require(Perm.TEMPLATE_READ))):
    return {"items": [a.to_dict() for a in ACTIONS.values()]}


@router.get("/templates")
async def list_templates(principal: Principal = Depends(require(Perm.TEMPLATE_READ)), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(WorkflowTemplate, TemplateVersion)
            .join(
                TemplateVersion,
                (TemplateVersion.template_id == WorkflowTemplate.id)
                & (TemplateVersion.version == WorkflowTemplate.current_version),
            )
            .where(WorkflowTemplate.tenant_id == principal.tenant_id)
            .order_by(WorkflowTemplate.name)
        )
    ).all()
    stats_rows = (
        await db.execute(
            select(Execution.template_key, Execution.status, func.count())
            .where(Execution.tenant_id == principal.tenant_id)
            .group_by(Execution.template_key, Execution.status)
        )
    ).all()
    stats: dict[str, dict[str, int]] = {}
    for key, status, count in stats_rows:
        stats.setdefault(key, {})[status] = count
    return {"items": [ser.template(t, v, stats.get(t.key, {})) for t, v in rows]}


@router.get("/templates/{key}")
async def get_template(key: str, principal: Principal = Depends(require(Perm.TEMPLATE_READ)), db: AsyncSession = Depends(get_db)):
    t = await _get_template(db, principal, key)
    versions = (
        await db.execute(select(TemplateVersion).where(TemplateVersion.template_id == t.id).order_by(TemplateVersion.version.desc()))
    ).scalars().all()
    current = next(v for v in versions if v.version == t.current_version)
    return {**ser.template(t, current), "versions": [ser.template_version(v) for v in versions]}


@router.get("/templates/{key}/versions/{version}")
async def get_template_version(
    key: str, version: int, principal: Principal = Depends(require(Perm.TEMPLATE_READ)), db: AsyncSession = Depends(get_db)
):
    t = await _get_template(db, principal, key)
    v = (
        await db.execute(select(TemplateVersion).where(TemplateVersion.template_id == t.id, TemplateVersion.version == version))
    ).scalar_one_or_none()
    if v is None:
        raise not_found("Template version")
    return {**ser.template_version(v), "definition": v.definition}


@router.post("/templates/validate")
async def validate_template(body: ValidateIn, principal: Principal = Depends(require(Perm.TEMPLATE_READ))):
    try:
        normalized = validate_definition(body.definition)
        return {"valid": True, "errors": [], "step_count": len(normalized.steps)}
    except TemplateValidationError as exc:
        return {"valid": False, "errors": exc.errors}


@router.post("/templates", status_code=201)
async def create_template(
    body: TemplateCreateIn, request: Request,
    principal: Principal = Depends(require(Perm.TEMPLATE_WRITE)), db: AsyncSession = Depends(get_db),
):
    definition = _validate(body.definition)
    exists = (
        await db.execute(
            select(WorkflowTemplate.id).where(WorkflowTemplate.tenant_id == principal.tenant_id, WorkflowTemplate.key == body.key)
        )
    ).scalar_one_or_none()
    if exists:
        raise AppError(409, "template_exists", f"A template with key '{body.key}' already exists")
    t = WorkflowTemplate(tenant_id=principal.tenant_id, key=body.key, name=body.name, description=body.description,
                         category=body.category, current_version=1)
    db.add(t)
    await db.flush()
    v = TemplateVersion(tenant_id=principal.tenant_id, template_id=t.id, version=1, definition=definition,
                        changelog="Initial version", created_by_user_id=principal.user_id)
    db.add(v)
    await audit(db, request, principal, "template.create", "template", str(t.id), {"key": body.key})
    await db.commit()
    return ser.template(t, v)


@router.post("/templates/{key}/versions", status_code=201)
async def create_version(
    key: str, body: VersionCreateIn, request: Request,
    principal: Principal = Depends(require(Perm.TEMPLATE_WRITE)), db: AsyncSession = Depends(get_db),
):
    definition = _validate(body.definition)
    t = await _get_template(db, principal, key)
    # Lock the template row so concurrent publishes get sequential version numbers.
    t = (await db.execute(select(WorkflowTemplate).where(WorkflowTemplate.id == t.id).with_for_update())).scalar_one()
    new_version = t.current_version + 1
    v = TemplateVersion(tenant_id=principal.tenant_id, template_id=t.id, version=new_version, definition=definition,
                        changelog=body.changelog or f"Version {new_version}", created_by_user_id=principal.user_id)
    db.add(v)
    t.current_version = new_version
    await audit(db, request, principal, "template.publish_version", "template", str(t.id),
                {"key": key, "version": new_version, "changelog": body.changelog})
    await db.commit()
    return ser.template(t, v)


@router.patch("/templates/{key}")
async def patch_template(
    key: str, body: TemplatePatchIn, request: Request,
    principal: Principal = Depends(require(Perm.TEMPLATE_WRITE)), db: AsyncSession = Depends(get_db),
):
    t = await _get_template(db, principal, key)
    changes = body.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(t, field, value)
    await audit(db, request, principal, "template.update", "template", str(t.id), changes)
    await db.commit()
    return ser.template(t)


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
