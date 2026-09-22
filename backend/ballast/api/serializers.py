"""Model -> JSON shapes returned by the API (explicit, so internal columns never leak)."""

from datetime import datetime
from typing import Any

from ballast.models import (
    ApiKey,
    Approval,
    AuditLog,
    Document,
    Execution,
    ExecutionEvent,
    ExecutionStep,
    Integration,
    TemplateVersion,
    WorkflowTemplate,
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _duration_ms(start: datetime | None, end: datetime | None) -> int | None:
    if start and end:
        return int((end - start).total_seconds() * 1000)
    return None


def execution_summary(e: Execution) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "workflow_id": e.workflow_id,
        "run_id": e.run_id,
        "template_key": e.template_key,
        "template_name": e.template_name,
        "template_version": e.template_version,
        "status": e.status,
        "business_key": e.business_key,
        "current_step": e.current_step,
        "started_by": e.started_by_label,
        "retry_of_id": str(e.retry_of_id) if e.retry_of_id else None,
        "error": e.error,
        "created_at": _iso(e.created_at),
        "started_at": _iso(e.started_at),
        "completed_at": _iso(e.completed_at),
        "duration_ms": _duration_ms(e.started_at or e.created_at, e.completed_at),
    }


def step(s: ExecutionStep) -> dict[str, Any]:
    return {
        "step_id": s.step_id,
        "name": s.name,
        "type": s.type,
        "action": s.action,
        "position": s.position,
        "status": s.status,
        "attempts": s.attempts,
        "input": s.input,
        "output": s.output,
        "error": s.error,
        "started_at": _iso(s.started_at),
        "completed_at": _iso(s.completed_at),
        "duration_ms": _duration_ms(s.started_at, s.completed_at),
    }


def event(ev: ExecutionEvent) -> dict[str, Any]:
    return {
        "id": ev.id,
        "execution_id": str(ev.execution_id),
        "type": ev.type,
        "step_id": ev.step_id,
        "level": ev.level,
        "message": ev.message,
        "data": ev.data,
        "created_at": _iso(ev.created_at),
    }


def approval(a: Approval, execution: Execution | None = None) -> dict[str, Any]:
    out = {
        "id": str(a.id),
        "execution_id": str(a.execution_id),
        "step_id": a.step_id,
        "status": a.status,
        "required_role": a.required_role,
        "title": a.title,
        "summary": a.summary,
        "context": a.context,
        "decided_by": a.decided_by_label,
        "comment": a.comment,
        "decided_at": _iso(a.decided_at),
        "expires_at": _iso(a.expires_at),
        "created_at": _iso(a.created_at),
    }
    if execution is not None:
        out["execution"] = {
            "template_name": execution.template_name,
            "business_key": execution.business_key,
            "status": execution.status,
            "started_by": execution.started_by_label,
        }
    return out


def template(t: WorkflowTemplate, version: TemplateVersion | None = None, stats: dict | None = None) -> dict[str, Any]:
    out = {
        "id": str(t.id),
        "key": t.key,
        "name": t.name,
        "description": t.description,
        "category": t.category,
        "current_version": t.current_version,
        "is_active": t.is_active,
        "created_at": _iso(t.created_at),
        "updated_at": _iso(t.updated_at),
    }
    if version is not None:
        out["definition"] = version.definition
        out["step_count"] = len(version.definition.get("steps", []))
    if stats is not None:
        out["stats"] = stats
    return out


def template_version(v: TemplateVersion) -> dict[str, Any]:
    return {
        "version": v.version,
        "changelog": v.changelog,
        "created_at": _iso(v.created_at),
        "step_count": len(v.definition.get("steps", [])),
    }


def document(d: Document) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "filename": d.filename,
        "content_type": d.content_type,
        "size_bytes": d.size_bytes,
        "sha256": d.sha256,
        "execution_id": str(d.execution_id) if d.execution_id else None,
        "created_at": _iso(d.created_at),
    }


def integration(i: Integration, has_credentials: bool) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "key": i.key,
        "name": i.name,
        "kind": i.kind,
        "base_url": i.base_url,
        "enabled": i.enabled,
        "allowed_actions": i.allowed_actions,
        "has_credentials": has_credentials,
        "config": i.config,
        "last_health_ok": i.last_health_ok,
        "last_health_at": _iso(i.last_health_at),
        "updated_at": _iso(i.updated_at),
    }


def audit_entry(a: AuditLog) -> dict[str, Any]:
    return {
        "id": a.id,
        "actor_type": a.actor_type,
        "actor": a.actor_label,
        "action": a.action,
        "resource_type": a.resource_type,
        "resource_id": a.resource_id,
        "details": a.details,
        "ip": a.ip,
        "request_id": a.request_id,
        "hash": a.hash,
        "prev_hash": a.prev_hash,
        "created_at": _iso(a.created_at),
    }


def api_key(k: ApiKey) -> dict[str, Any]:
    return {
        "id": str(k.id),
        "name": k.name,
        "prefix": f"bk_{k.prefix}_…",
        "role": k.role,
        "last_used_at": _iso(k.last_used_at),
        "expires_at": _iso(k.expires_at),
        "revoked_at": _iso(k.revoked_at),
        "created_at": _iso(k.created_at),
    }
