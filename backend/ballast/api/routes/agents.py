"""AI agents: configuration (versioned, validated), knowledge base, live test conversations."""

import hashlib
import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.agents import service as conv_service
from ballast.agents.knowledge import chunk_document, load_index
from ballast.agents.spec import DISPOSITIONS, TOOLS, AgentConfig
from ballast.agents.tools import load_contact
from ballast.api.deps import Principal, audit, get_db, require
from ballast.api.errors import AppError, not_found
from ballast.models import Agent, Conversation, KnowledgeChunk, KnowledgeDoc
from ballast.permissions import Perm

router = APIRouter(prefix="/agents", tags=["agents"])

USE_CASES = {
    "lead_qualification": "Lead qualification & sales",
    "appointment_scheduling": "Appointment scheduling",
    "collections": "Collections & payment reminders",
    "support": "Customer support",
}


def agent_out(a: Agent, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": str(a.id), "key": a.key, "name": a.name, "persona": a.persona, "use_case": a.use_case,
        "use_case_label": USE_CASES.get(a.use_case, a.use_case), "description": a.description,
        "language": a.language, "status": a.status, "version": a.version, "config": a.config,
        "stats": stats or {}, "updated_at": a.updated_at.isoformat() if a.updated_at else None,
    }


async def get_agent(db: AsyncSession, principal: Principal, agent_id: str) -> Agent:
    try:
        aid = uuid.UUID(agent_id)
        cond = Agent.id == aid
    except ValueError:
        cond = Agent.key == agent_id
    agent = (await db.execute(select(Agent).where(cond, Agent.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if agent is None:
        raise not_found("Agent")
    return agent


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    try:
        return AgentConfig.model_validate(config).model_dump()
    except ValidationError as exc:
        raise AppError(422, "invalid_agent_config", "Agent configuration is invalid", [
            {"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()
        ]) from exc


@router.get("/catalog")
async def catalog(principal: Principal = Depends(require(Perm.AGENT_READ))):
    return {"tools": [{"name": k, "description": v} for k, v in TOOLS.items()], "dispositions": DISPOSITIONS,
            "use_cases": [{"id": k, "label": v} for k, v in USE_CASES.items()],
            "field_types": ["text", "name", "email", "phone", "money", "number", "date", "datetime", "choice",
                            "boolean"]}


@router.get("")
async def list_agents(principal: Principal = Depends(require(Perm.AGENT_READ)), db: AsyncSession = Depends(get_db)):
    agents = (await db.execute(select(Agent).where(Agent.tenant_id == principal.tenant_id).order_by(Agent.created_at))).scalars().all()
    rows = (await db.execute(
        select(Conversation.agent_id, func.count(), func.count().filter(Conversation.disposition.in_(
            ["appointment_booked", "promise_to_pay", "qualified"])),
            func.avg(Conversation.metrics["avg_agent_latency_ms"].as_float()),
            func.count().filter(Conversation.status == "active"))
        .where(Conversation.tenant_id == principal.tenant_id).group_by(Conversation.agent_id))).all()
    stats = {r[0]: {"conversations": r[1], "successful": r[2], "avg_latency_ms": int(r[3]) if r[3] else None,
                    "active": r[4], "success_rate": round(r[2] / r[1], 3) if r[1] else None} for r in rows}
    return {"items": [agent_out(a, stats.get(a.id)) for a in agents]}


@router.get("/{agent_id}")
async def get_agent_detail(agent_id: str, principal: Principal = Depends(require(Perm.AGENT_READ)),
                           db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    docs = (await db.execute(select(KnowledgeDoc).where(KnowledgeDoc.tenant_id == principal.tenant_id,
                                                        KnowledgeDoc.agent_id == agent.id)
                             .order_by(KnowledgeDoc.created_at))).scalars().all()
    out = agent_out(agent)
    out["knowledge"] = [{"id": str(d.id), "title": d.title, "chunks": d.chunk_count, "chars": len(d.content),
                         "created_at": d.created_at.isoformat()} for d in docs]
    return out


class AgentIn(BaseModel):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,60}$")
    name: str = Field(min_length=2, max_length=200)
    persona: str = Field(min_length=2, max_length=80)
    use_case: str
    description: str = ""
    language: str = "en-IN"
    config: dict[str, Any]


@router.post("", status_code=201)
async def create_agent(body: AgentIn, request: Request, principal: Principal = Depends(require(Perm.AGENT_WRITE)),
                       db: AsyncSession = Depends(get_db)):
    if body.use_case not in USE_CASES:
        raise AppError(422, "invalid_use_case", f"use_case must be one of {sorted(USE_CASES)}")
    exists = (await db.execute(select(Agent.id).where(Agent.tenant_id == principal.tenant_id, Agent.key == body.key))).first()
    if exists:
        raise AppError(409, "agent_exists", "An agent with this key already exists")
    agent = Agent(tenant_id=principal.tenant_id, key=body.key, name=body.name, persona=body.persona,
                  use_case=body.use_case, description=body.description, language=body.language,
                  config=validate_config(body.config), version=1)
    db.add(agent)
    await db.flush()
    await audit(db, request, principal, "agent.create", "agent", str(agent.id), {"key": body.key})
    await db.commit()
    return agent_out(agent)


class AgentPatch(BaseModel):
    name: str | None = None
    persona: str | None = None
    description: str | None = None
    status: str | None = Field(default=None, pattern="^(active|paused)$")
    config: dict[str, Any] | None = None
    expected_version: int | None = None


@router.patch("/{agent_id}")
async def update_agent(agent_id: str, body: AgentPatch, request: Request,
                       principal: Principal = Depends(require(Perm.AGENT_WRITE)), db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    if body.expected_version is not None and body.expected_version != agent.version:
        raise AppError(409, "version_conflict", f"Agent was modified (now v{agent.version}). Reload and retry.")
    changes: dict[str, Any] = {}
    for field in ("name", "persona", "description", "status"):
        value = getattr(body, field)
        if value is not None and value != getattr(agent, field):
            changes[field] = value
            setattr(agent, field, value)
    if body.config is not None:
        agent.config = validate_config(body.config)
        agent.version += 1  # running conversations keep the version they started with (agent_version)
        changes["config_version"] = agent.version
    await audit(db, request, principal, "agent.update", "agent", str(agent.id), changes)
    await db.commit()
    return agent_out(agent)


# ------------------------------------------------------------------ knowledge base
@router.post("/{agent_id}/knowledge", status_code=201)
async def add_knowledge(
    agent_id: str, request: Request, title: str = Form(..., min_length=2, max_length=300),
    content: str | None = Form(None), file: UploadFile | None = File(None),
    principal: Principal = Depends(require(Perm.AGENT_WRITE)), db: AsyncSession = Depends(get_db),
):
    agent = await get_agent(db, principal, agent_id)
    text = content or ""
    if file is not None:
        raw = await file.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise AppError(413, "too_large", "Knowledge files are limited to 2 MB")
        if (file.filename or "").lower().endswith(".pdf"):
            import io

            from pypdf import PdfReader

            text = "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
        else:
            text = raw.decode("utf-8", errors="replace")
    text = text.strip()
    if len(text) < 20:
        raise AppError(422, "empty_document", "Provide at least a few sentences of content")
    chunks = chunk_document(text)
    doc = KnowledgeDoc(tenant_id=principal.tenant_id, agent_id=agent.id, title=title, content=text,
                       sha256=hashlib.sha256(text.encode()).hexdigest(), chunk_count=len(chunks))
    db.add(doc)
    await db.flush()
    for i, (heading, chunk) in enumerate(chunks):
        db.add(KnowledgeChunk(tenant_id=principal.tenant_id, doc_id=doc.id, position=i, heading=heading, text=chunk))
    await audit(db, request, principal, "agent.knowledge_add", "agent", str(agent.id), {"title": title, "chunks": len(chunks)})
    await db.commit()
    return {"id": str(doc.id), "title": doc.title, "chunks": len(chunks)}


@router.get("/{agent_id}/knowledge/{doc_id}")
async def get_knowledge(agent_id: str, doc_id: uuid.UUID, principal: Principal = Depends(require(Perm.AGENT_READ)),
                        db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    doc = (await db.execute(select(KnowledgeDoc).where(KnowledgeDoc.id == doc_id, KnowledgeDoc.agent_id == agent.id,
                                                       KnowledgeDoc.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if doc is None:
        raise not_found("Document")
    chunks = (await db.execute(select(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc.id)
                               .order_by(KnowledgeChunk.position))).scalars().all()
    return {"id": str(doc.id), "title": doc.title, "content": doc.content,
            "chunks": [{"id": str(c.id), "heading": c.heading, "text": c.text} for c in chunks]}


@router.delete("/{agent_id}/knowledge/{doc_id}", status_code=204)
async def delete_knowledge(agent_id: str, doc_id: uuid.UUID, request: Request,
                           principal: Principal = Depends(require(Perm.AGENT_WRITE)), db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    doc = (await db.execute(select(KnowledgeDoc).where(KnowledgeDoc.id == doc_id, KnowledgeDoc.agent_id == agent.id,
                                                       KnowledgeDoc.tenant_id == principal.tenant_id))).scalar_one_or_none()
    if doc is None:
        raise not_found("Document")
    await db.delete(doc)
    await audit(db, request, principal, "agent.knowledge_delete", "agent", str(agent.id), {"title": doc.title})
    await db.commit()


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=500)


@router.post("/{agent_id}/knowledge/search")
async def search_knowledge(agent_id: str, body: SearchIn, principal: Principal = Depends(require(Perm.AGENT_READ)),
                           db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    index = await load_index(db, principal.tenant_id, agent.id)
    return {"hits": [{"doc": h.doc_title, "heading": h.heading, "text": h.text, "score": h.score,
                      "matched_terms": h.matched_terms} for h in index.search(body.query, k=5, min_score=0.3, min_coverage=0.34)]}


# ------------------------------------------------------------------ live conversations (test call / web widget)
class StartConversationIn(BaseModel):
    channel: str = Field(default="web_voice", pattern="^(web_voice|web_chat)$")
    contact_id: uuid.UUID | None = None
    direction: str = Field(default="inbound", pattern="^(inbound|outbound)$")


@router.post("/{agent_id}/conversations", status_code=201)
async def start_conversation(agent_id: str, body: StartConversationIn, request: Request,
                             principal: Principal = Depends(require(Perm.CONVERSATION_START)),
                             db: AsyncSession = Depends(get_db)):
    agent = await get_agent(db, principal, agent_id)
    if agent.status != "active":
        raise AppError(409, "agent_paused", "This agent is paused")
    contact = await load_contact(db, principal.tenant_id, body.contact_id)
    if body.contact_id and contact is None:
        raise not_found("Contact")
    conv, turns = await conv_service.start_conversation(
        db, agent=agent, contact=contact, channel=body.channel, direction=body.direction, label=principal.label,
    )
    await audit(db, request, principal, "conversation.start", "conversation", str(conv.id),
                {"agent": agent.key, "channel": body.channel})
    await db.commit()
    await conv_service._publish_turns(conv, turns)
    return {"conversation": conv_service.conversation_out(conv, agent, contact),
            "turns": [conv_service.turn_out(t) for t in turns]}
