"""CRM: contacts / leads, pipeline, activity timeline, CSV import, appointments calendar, campaigns."""

import csv
import io
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.common import WorkflowIDReusePolicy

from ballast.agents.service import temporal_link
from ballast.agents.tools import add_activity
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.api.routes.agents import get_agent
from ballast.config import get_settings
from ballast.events import publish
from ballast.logs import get_logger
from ballast.models import (
    CONTACT_STAGES,
    Activity,
    Agent,
    Appointment,
    Campaign,
    CampaignContact,
    Contact,
    Conversation,
)
from ballast.permissions import Perm
from ballast.temporal_client import get_temporal_client

router = APIRouter(tags=["crm"])
log = get_logger(__name__)

PHONE_RE = re.compile(r"^\+?\d{8,15}$")


def contact_out(c: Contact) -> dict[str, Any]:
    attrs = dict(c.attributes or {})
    return {
        "id": str(c.id), "name": c.name, "phone": c.phone, "email": c.email, "company": c.company,
        "stage": c.stage, "score": c.score, "source": c.source, "segment": c.segment, "tags": c.tags or [],
        "dnc": c.dnc, "next_action": c.next_action, "persona": attrs.get("persona"),
        "collected": attrs.get("collected", {}), "attributes": {k: v for k, v in attrs.items() if k != "profile"},
        "last_contacted_at": c.last_contacted_at.isoformat() if c.last_contacted_at else None,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


async def _contact(db: AsyncSession, principal: Principal, contact_id: uuid.UUID) -> Contact:
    c = (await db.execute(select(Contact).where(Contact.id == contact_id, Contact.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if c is None:
        raise not_found("Contact")
    return c


def _norm_phone(phone: str) -> str:
    p = re.sub(r"[\s()-]", "", phone or "")
    if not PHONE_RE.match(p):
        raise AppError(422, "invalid_phone", f"Invalid phone number '{phone}'")
    return p


# ------------------------------------------------------------------ contacts
@router.get("/contacts")
async def list_contacts(
    q: str | None = None, stage: str | None = None, segment: str | None = None,
    limit: int = Query(default=200, ge=1, le=500), principal: Principal = Depends(require(Perm.AGENT_READ)),
    db: AsyncSession = Depends(get_db),
):
    cond = [Contact.tenant_id == principal.tenant_id]
    if q:
        like = f"%{q.lower()}%"
        cond.append(or_(func.lower(Contact.name).like(like), Contact.phone.like(like), func.lower(Contact.email).like(like),
                        func.lower(Contact.company).like(like)))
    if stage:
        cond.append(Contact.stage == stage)
    if segment:
        cond.append(Contact.segment == segment)
    rows = (await db.execute(select(Contact).where(*cond).order_by(Contact.score.desc(), Contact.created_at).limit(limit))).scalars().all()
    segments = [s for (s,) in (await db.execute(select(Contact.segment).where(
        Contact.tenant_id == principal.tenant_id, Contact.segment.is_not(None)).distinct())).all()]
    return {"items": [contact_out(c) for c in rows], "stages": CONTACT_STAGES, "segments": sorted(segments)}


class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    phone: str
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    company: str | None = None
    segment: str | None = None
    tags: list[str] = Field(default_factory=list)
    stage: str = "new"


@router.post("/contacts", status_code=201)
async def create_contact(body: ContactIn, request: Request, principal: Principal = Depends(require(Perm.CONTACT_WRITE)),
                         db: AsyncSession = Depends(get_db)):
    if body.stage not in CONTACT_STAGES:
        raise AppError(422, "invalid_stage", f"stage must be one of {CONTACT_STAGES}")
    c = Contact(tenant_id=principal.tenant_id, name=body.name, phone=_norm_phone(body.phone), email=body.email,
                company=body.company, segment=body.segment, tags=body.tags, stage=body.stage, source="manual",
                attributes={})
    db.add(c)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise AppError(409, "duplicate_contact", "A contact with this phone number already exists") from exc
    await add_activity(db, principal.tenant_id, c.id, "contact.created", f"Contact created by {principal.label}")
    await audit(db, request, principal, "contact.create", "contact", str(c.id))
    await db.commit()
    return contact_out(c)


@router.post("/contacts/import")
async def import_contacts(request: Request, file: UploadFile = File(...),
                          principal: Principal = Depends(require(Perm.CONTACT_WRITE)), db: AsyncSession = Depends(get_db)):
    """CSV import with per-row validation. Columns: name, phone, email, company, segment, tags (semicolon list)."""
    raw = await file.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise AppError(413, "too_large", "CSV import is limited to 1 MB")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
    created, skipped, errors = 0, 0, []
    existing = {p for (p,) in (await db.execute(select(Contact.phone).where(Contact.tenant_id == principal.tenant_id))).all()}
    for i, row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        try:
            name = row.get("name") or ""
            if len(name) < 2:
                raise AppError(422, "invalid", "name is required")
            phone = _norm_phone(row.get("phone", ""))
        except AppError as exc:
            errors.append({"row": i, "message": exc.message})
            continue
        if phone in existing:
            skipped += 1
            continue
        existing.add(phone)
        db.add(Contact(tenant_id=principal.tenant_id, name=name, phone=phone, email=row.get("email") or None,
                       company=row.get("company") or None, segment=row.get("segment") or None,
                       tags=[t for t in (row.get("tags") or "").split(";") if t], source="csv_import", attributes={}))
        created += 1
        if created >= 5000:
            break
    await audit(db, request, principal, "contact.import", "contact", None, {"created": created, "skipped": skipped,
                                                                           "errors": len(errors)})
    await db.commit()
    return {"created": created, "skipped_duplicates": skipped, "errors": errors[:50]}


@router.get("/contacts/{contact_id}")
async def get_contact(contact_id: uuid.UUID, principal: Principal = Depends(require(Perm.AGENT_READ)),
                      db: AsyncSession = Depends(get_db)):
    c = await _contact(db, principal, contact_id)
    activities = (await db.execute(select(Activity).where(Activity.contact_id == c.id).order_by(Activity.id.desc()).limit(100))).scalars().all()
    convs = (await db.execute(select(Conversation, Agent).join(Agent, Agent.id == Conversation.agent_id)
                              .where(Conversation.contact_id == c.id).order_by(Conversation.created_at.desc()).limit(20))).all()
    appts = (await db.execute(select(Appointment).where(Appointment.contact_id == c.id).order_by(Appointment.starts_at.desc()))).scalars().all()
    out = contact_out(c)
    out["timeline"] = [{"id": a.id, "type": a.type, "title": a.title, "data": a.data,
                        "created_at": a.created_at.isoformat()} for a in activities]
    out["conversations"] = [{"id": str(cv.id), "agent": ag.persona, "status": cv.status, "disposition": cv.disposition,
                             "sentiment": cv.sentiment, "summary": cv.summary, "channel": cv.channel,
                             "started_at": cv.started_at.isoformat()} for cv, ag in convs]
    out["appointments"] = [appointment_out(a) for a in appts]
    return out


class ContactPatch(BaseModel):
    stage: str | None = None
    dnc: bool | None = None
    email: str | None = None
    tags: list[str] | None = None


@router.patch("/contacts/{contact_id}")
async def patch_contact(contact_id: uuid.UUID, body: ContactPatch, request: Request,
                        principal: Principal = Depends(require(Perm.CONTACT_WRITE)), db: AsyncSession = Depends(get_db)):
    c = await _contact(db, principal, contact_id)
    changes: dict[str, Any] = {}
    if body.stage is not None and body.stage != c.stage:
        if body.stage not in CONTACT_STAGES:
            raise AppError(422, "invalid_stage", f"stage must be one of {CONTACT_STAGES}")
        await add_activity(db, principal.tenant_id, c.id, "stage.changed", f"Stage: {c.stage} → {body.stage} "
                           f"(by {principal.label})", {"from": c.stage, "to": body.stage})
        changes["stage"] = [c.stage, body.stage]
        c.stage = body.stage
    if body.dnc is not None and body.dnc != c.dnc:
        c.dnc = body.dnc
        changes["dnc"] = body.dnc
        await add_activity(db, principal.tenant_id, c.id, "compliance.dnc",
                           "Added to do-not-call list" if body.dnc else "Removed from do-not-call list")
    if body.email is not None:
        c.email = body.email or None
    if body.tags is not None:
        c.tags = body.tags
    await audit(db, request, principal, "contact.update", "contact", str(c.id), changes)
    await db.commit()
    await publish(principal.tenant_id, {"kind": "contact.updated", "contact_id": str(c.id)})
    return contact_out(c)


class CallNowIn(BaseModel):
    agent_id: str


@router.post("/contacts/{contact_id}/call", status_code=202)
async def call_now(contact_id: uuid.UUID, body: CallNowIn, request: Request,
                   principal: Principal = Depends(require(Perm.CAMPAIGN_RUN)), db: AsyncSession = Depends(get_db)):
    """Single outbound AI call = a one-contact campaign (same durable machinery, same audit trail)."""
    c = await _contact(db, principal, contact_id)
    agent = await get_agent(db, principal, body.agent_id)
    campaign = await _create_campaign(db, principal, agent, f"Call {c.name}", [c],
                                      {"concurrency": 1, "max_attempts": 2, "retry_delay_s": 20, "pace_s": 0.6,
                                       "respect_calling_hours": False, "kind": "single_call"})
    await audit(db, request, principal, "contact.call", "contact", str(c.id), {"agent": agent.key,
                                                                              "campaign_id": str(campaign.id)})
    await db.commit()
    await _start_campaign_workflow(db, campaign, [str(c.id)])
    return {"campaign_id": str(campaign.id)}


# ------------------------------------------------------------------ appointments
def appointment_out(a: Appointment, contact: Contact | None = None) -> dict[str, Any]:
    return {"id": str(a.id), "resource": a.resource, "service": a.service, "starts_at": a.starts_at.isoformat(),
            "ends_at": a.ends_at.isoformat(), "status": a.status, "notes": a.notes,
            "contact_id": str(a.contact_id) if a.contact_id else None,
            "contact": {"name": contact.name, "phone": contact.phone} if contact else None,
            "conversation_id": str(a.conversation_id) if a.conversation_id else None}


@router.get("/appointments")
async def list_appointments(start: datetime | None = None, days: int = Query(default=7, ge=1, le=42),
                            principal: Principal = Depends(require(Perm.AGENT_READ)), db: AsyncSession = Depends(get_db)):
    start = start or (datetime.now(UTC) - timedelta(days=1))
    rows = (await db.execute(select(Appointment, Contact).outerjoin(Contact, Contact.id == Appointment.contact_id).where(
        Appointment.tenant_id == principal.tenant_id, Appointment.starts_at >= start,
        Appointment.starts_at < start + timedelta(days=days)).order_by(Appointment.starts_at))).all()
    resources = sorted({a.resource for a, _ in rows})
    return {"items": [appointment_out(a, c) for a, c in rows], "resources": resources}


@router.post("/appointments/{appointment_id}/cancel")
async def cancel_appointment(appointment_id: uuid.UUID, request: Request,
                             principal: Principal = Depends(require(Perm.CONTACT_WRITE)), db: AsyncSession = Depends(get_db)):
    a = (await db.execute(select(Appointment).where(Appointment.id == appointment_id,
                                                    Appointment.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if a is None:
        raise not_found("Appointment")
    if a.status == "booked":
        a.status = "cancelled"
        await add_activity(db, principal.tenant_id, a.contact_id, "appointment.cancelled",
                           f"Appointment with {a.resource} cancelled by {principal.label}")
        await audit(db, request, principal, "appointment.cancel", "appointment", str(a.id))
        await db.commit()
    return appointment_out(a)


# ------------------------------------------------------------------ campaigns
def campaign_out(c: Campaign, agent: Agent | None = None) -> dict[str, Any]:
    return {"id": str(c.id), "name": c.name, "status": c.status, "agent_id": str(c.agent_id),
            "agent": {"name": agent.name, "persona": agent.persona, "key": agent.key} if agent else None,
            "settings": c.settings, "stats": c.stats or {}, "workflow_id": c.workflow_id,
            "temporal_url": temporal_link(c.workflow_id),
            "created_by_label": c.created_by_label,
            "started_at": c.started_at.isoformat() if c.started_at else None,
            "completed_at": c.completed_at.isoformat() if c.completed_at else None,
            "created_at": c.created_at.isoformat() if c.created_at else None}


class CampaignSettings(BaseModel):
    concurrency: int = Field(default=3, ge=1, le=10)
    max_attempts: int = Field(default=2, ge=1, le=5)
    retry_delay_s: int = Field(default=30, ge=5, le=86400)
    pace_s: float = Field(default=0.6, ge=0.0, le=5.0)
    respect_calling_hours: bool = True
    window_start_hour: int = Field(default=9, ge=0, le=23)
    window_end_hour: int = Field(default=21, ge=1, le=24)


class CampaignIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    agent_id: str
    contact_ids: list[uuid.UUID] = Field(default_factory=list)
    segment: str | None = None
    stages: list[str] = Field(default_factory=list)
    settings: CampaignSettings = Field(default_factory=CampaignSettings)
    start: bool = True


async def _create_campaign(db: AsyncSession, principal: Principal, agent: Agent, name: str, contacts: list[Contact],
                           settings: dict[str, Any]) -> Campaign:
    from ballast.models import Tenant

    tenant = await db.get(Tenant, principal.tenant_id)
    cid = uuid.uuid4()
    settings = {**settings, "utc_offset_minutes": (tenant.settings or {}).get("utc_offset_minutes", 330)}
    campaign = Campaign(id=cid, tenant_id=principal.tenant_id, agent_id=agent.id, name=name, status="draft",
                        workflow_id=f"campaign-{cid}", settings=settings, created_by_label=principal.label,
                        stats={"total": len(contacts), "done": 0})
    db.add(campaign)
    await db.flush()
    for c in contacts:
        db.add(CampaignContact(tenant_id=principal.tenant_id, campaign_id=cid, contact_id=c.id,
                               status="skipped_dnc" if c.dnc else "queued"))
    return campaign


async def _start_campaign_workflow(db: AsyncSession, campaign: Campaign, contact_ids: list[str]) -> None:
    s = get_settings()
    try:
        client = await get_temporal_client()
        await client.start_workflow(
            "CampaignWorkflow",
            {"tenant_id": str(campaign.tenant_id), "campaign_id": str(campaign.id), "agent_id": str(campaign.agent_id),
             "contact_ids": contact_ids, "settings": campaign.settings,
             "queues": {"main": s.task_queue_main, "ai": s.task_queue_ai}},
            id=campaign.workflow_id, task_queue=s.task_queue_main,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("campaign.start_failed", campaign_id=str(campaign.id), error=str(exc))
        raise AppError(503, "orchestrator_unavailable", "Could not start the campaign workflow; try again shortly") from exc
    await db.execute(update(Campaign).where(Campaign.id == campaign.id).values(status="running", started_at=datetime.now(UTC)))
    await db.commit()
    await publish(campaign.tenant_id, {"kind": "campaign.updated", "campaign_id": str(campaign.id), "status": "running"})


@router.get("/campaigns")
async def list_campaigns(principal: Principal = Depends(require(Perm.AGENT_READ)), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Campaign, Agent).join(Agent, Agent.id == Campaign.agent_id)
                             .where(Campaign.tenant_id == principal.tenant_id).order_by(Campaign.created_at.desc()).limit(100))).all()
    return {"items": [campaign_out(c, a) for c, a in rows]}


@router.post("/campaigns", status_code=201)
async def create_campaign(body: CampaignIn, request: Request, principal: Principal = Depends(require(Perm.CAMPAIGN_RUN)),
                          db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, body.agent_id)
    if agent.status != "active":
        raise AppError(409, "agent_paused", "This agent is paused")
    cond = [Contact.tenant_id == principal.tenant_id]
    if body.contact_ids:
        cond.append(Contact.id.in_(body.contact_ids))
    if body.segment:
        cond.append(Contact.segment == body.segment)
    if body.stages:
        cond.append(Contact.stage.in_(body.stages))
    if not (body.contact_ids or body.segment or body.stages):
        raise AppError(422, "no_audience", "Choose contacts, a segment or stages for the campaign")
    contacts = (await db.execute(select(Contact).where(*cond).order_by(Contact.created_at).limit(1000))).scalars().all()
    if not contacts:
        raise AppError(422, "empty_audience", "No contacts match this audience")
    if body.contact_ids and len(contacts) != len(set(body.contact_ids)):
        raise AppError(422, "invalid_contacts", "One or more contacts were not found")
    campaign = await _create_campaign(db, principal, agent, body.name, list(contacts), body.settings.model_dump())
    await audit(db, request, principal, "campaign.create", "campaign", str(campaign.id),
                {"agent": agent.key, "contacts": len(contacts), "settings": body.settings.model_dump()})
    await db.commit()
    if body.start:
        await _start_campaign_workflow(db, campaign, [str(c.id) for c in contacts if not c.dnc])
    return campaign_out(campaign, agent)


async def _campaign(db: AsyncSession, principal: Principal, campaign_id: uuid.UUID) -> Campaign:
    c = (await db.execute(select(Campaign).where(Campaign.id == campaign_id, Campaign.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if c is None:
        raise not_found("Campaign")
    return c


@router.get("/campaigns/{campaign_id}")
async def get_campaign(campaign_id: uuid.UUID, principal: Principal = Depends(require(Perm.AGENT_READ)),
                       db: AsyncSession = Depends(get_db)):
    c = await _campaign(db, principal, campaign_id)
    agent = await db.get(Agent, c.agent_id)
    rows = (await db.execute(select(CampaignContact, Contact).join(Contact, Contact.id == CampaignContact.contact_id)
                             .where(CampaignContact.campaign_id == c.id).order_by(Contact.created_at))).all()
    out = campaign_out(c, agent)
    out["contacts"] = [{"contact_id": str(ct.id), "name": ct.name, "phone": ct.phone, "persona": (ct.attributes or {}).get("persona"),
                        "status": cc.status, "attempts": cc.attempts, "disposition": cc.disposition,
                        "conversation_id": str(cc.last_conversation_id) if cc.last_conversation_id else None,
                        "next_attempt_at": cc.next_attempt_at.isoformat() if cc.next_attempt_at else None,
                        "updated_at": cc.updated_at.isoformat() if cc.updated_at else None} for cc, ct in rows]
    live = None
    if c.status in ("running", "paused"):
        try:
            client = await get_temporal_client()
            live = await client.get_workflow_handle(c.workflow_id).query("progress")
        except Exception:  # noqa: BLE001 - live state is a nice-to-have
            live = None
    out["live"] = live
    return out


@router.post("/campaigns/{campaign_id}/{action}")
async def control_campaign(campaign_id: uuid.UUID, action: str, request: Request,
                           principal: Principal = Depends(require(Perm.CAMPAIGN_RUN)), db: AsyncSession = Depends(get_db)):
    if action not in ("pause", "resume", "cancel"):
        raise not_found("Action")
    c = await _campaign(db, principal, campaign_id)
    if c.status not in ("running", "paused"):
        raise AppError(409, "campaign_not_active", f"Campaign is {c.status}")
    try:
        client = await get_temporal_client()
        await client.get_workflow_handle(c.workflow_id).signal(action)
    except Exception as exc:  # noqa: BLE001
        raise AppError(503, "orchestrator_unavailable", "Could not reach the campaign workflow") from exc
    if action in ("pause", "resume"):
        c.status = "paused" if action == "pause" else "running"
    await audit(db, request, principal, f"campaign.{action}", "campaign", str(c.id))
    await db.commit()
    await publish(principal.tenant_id, {"kind": "campaign.updated", "campaign_id": str(c.id), "status": c.status})
    return campaign_out(c)
