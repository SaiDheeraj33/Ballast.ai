"""Conversation lifecycle shared by the API (live web calls) and the workers (simulated outbound calls).

Hot path vs durable path: the turn-by-turn loop runs in-process for latency (a voice agent cannot afford an
orchestrator round-trip per utterance). Everything after hang-up - analysis, CRM write-back, follow-up
workflows - runs as a durable Temporal workflow, so a crash after the call never loses the outcome.

Concurrency: a turn locks its conversation row (``SELECT ... FOR UPDATE``) so two concurrent utterances on
the same conversation are serialised instead of corrupting the dialog state.
"""

import asyncio
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from ballast.agents import analysis as analysis_mod
from ballast.agents.runtime import AgentRuntime, TurnResult, new_state
from ballast.agents.simulator import SimulatedCustomer, dial_outcome
from ballast.agents.spec import AgentConfig
from ballast.agents.tools import ToolBox, add_activity, load_contact, tenant_tz
from ballast.config import get_settings
from ballast.events import publish
from ballast.logs import get_logger
from ballast.models import (
    CONTACT_STAGES,
    Agent,
    CampaignContact,
    Contact,
    Conversation,
    ConversationStatus,
    ConversationTurn,
    IdempotencyRecord,
    Tenant,
)

log = get_logger(__name__)

TERMINAL = {s.value for s in ConversationStatus} - {ConversationStatus.ACTIVE.value}
STAGE_FOR_DISPOSITION = {
    "appointment_booked": "appointment", "qualified": "qualified", "promise_to_pay": "qualified",
    "not_qualified": "lost", "not_interested": "lost", "wrong_number": "lost",
}


class ConversationError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _json(v: Any) -> Any:
    return json.loads(json.dumps(v, default=str))


# ------------------------------------------------------------------ serialisation
def turn_out(t: ConversationTurn) -> dict[str, Any]:
    return {"seq": t.seq, "role": t.role, "text": t.text, "data": t.data or {},
            "created_at": t.created_at.isoformat() if t.created_at else datetime.now(UTC).isoformat()}


def temporal_link(workflow_id: str | None) -> str | None:
    if not workflow_id:
        return None
    s = get_settings()
    return f"{s.temporal_ui_url}/namespaces/{s.temporal_namespace}/workflows/{workflow_id}"


def conversation_out(c: Conversation, agent: Agent | None = None, contact: Contact | None = None) -> dict[str, Any]:
    st = c.state or {}
    wf = c.post_call_workflow_id or (f"call-{c.campaign_id}-{c.contact_id}" if c.campaign_id and c.contact_id else None)
    return {
        "id": str(c.id), "agent_id": str(c.agent_id), "agent_version": c.agent_version,
        "agent": {"name": agent.name, "persona": agent.persona, "key": agent.key, "use_case": agent.use_case}
        if agent else None,
        "contact_id": str(c.contact_id) if c.contact_id else None,
        "contact": {"id": str(contact.id), "name": contact.name, "phone": contact.phone, "stage": contact.stage}
        if contact else None,
        "campaign_id": str(c.campaign_id) if c.campaign_id else None,
        "channel": c.channel, "direction": c.direction, "status": c.status, "disposition": c.disposition,
        "sentiment": c.sentiment, "summary": c.summary, "metrics": c.metrics or {}, "analysis": c.analysis,
        "live": {"phase": st.get("phase"), "asking": st.get("asking"), "collected": st.get("collected", {}),
                 "appointment": st.get("appointment"), "promise": st.get("promise"), "check": st.get("check"),
                 "flags": st.get("flags", {})},
        "started_by_label": c.started_by_label, "post_call_workflow_id": c.post_call_workflow_id,
        "workflow_id": wf, "temporal_url": temporal_link(wf),
        "follow_up_execution_id": str(c.follow_up_execution_id) if c.follow_up_execution_id else None,
        "started_at": c.started_at.isoformat() if c.started_at else None,
        "ended_at": c.ended_at.isoformat() if c.ended_at else None,
    }


async def _publish_turns(conv: Conversation, turns: list[ConversationTurn]) -> None:
    for t in turns:
        await publish(conv.tenant_id, {"kind": "conversation.turn", "conversation_id": str(conv.id),
                                       "agent_id": str(conv.agent_id), "campaign_id": str(conv.campaign_id or ""),
                                       "turn": turn_out(t)})
    await publish(conv.tenant_id, {"kind": "conversation.updated", "conversation_id": str(conv.id),
                                   "status": conv.status, "agent_id": str(conv.agent_id),
                                   "campaign_id": str(conv.campaign_id or ""), "live": conversation_out(conv)["live"]})


# ------------------------------------------------------------------ runtime assembly
def template_ctx(spec: AgentConfig, contact: Contact | None) -> dict[str, Any]:
    attrs = dict((contact.attributes or {}) if contact else {})
    if attrs.get("emi_amount"):
        attrs["emi_amount_display"] = f"₹{float(attrs['emi_amount']):,.0f}"
    name = contact.name if contact else ""
    return {"company": spec.company, "attr": attrs,
            "contact": {"name": name or "the account holder", "first_name": name.split()[0] if name else "",
                        "phone": contact.phone if contact else ""}}


async def _build(db: AsyncSession, conv: Conversation, agent: Agent, contact: Contact | None) -> tuple[AgentRuntime, ToolBox]:
    spec = AgentConfig.model_validate(agent.config)
    tenant = await db.get(Tenant, conv.tenant_id)
    tz = tenant_tz(tenant.settings if tenant else None)
    tools = ToolBox(db=db, agent=agent, spec=spec, conversation=conv, contact=contact, tz=tz)
    today = datetime.now(UTC).astimezone(tz).date()
    return AgentRuntime(spec, tools, template_ctx(spec, contact), today), tools


async def _next_seq(db: AsyncSession, conv_id: uuid.UUID) -> int:
    cur = (await db.execute(select(func.max(ConversationTurn.seq)).where(ConversationTurn.conversation_id == conv_id))).scalar()
    return 0 if cur is None else cur + 1


def _add_turn(db: AsyncSession, conv: Conversation, seq: int, role: str, text: str, data: dict[str, Any]) -> ConversationTurn:
    t = ConversationTurn(tenant_id=conv.tenant_id, conversation_id=conv.id, seq=seq, role=role, text=text,
                         data=_json(data), created_at=datetime.now(UTC))
    db.add(t)
    return t


def _update_metrics(conv: Conversation, agent_latency_ms: int | None = None, tool_calls: int = 0,
                    user_turn: bool = False) -> None:
    m = dict(conv.metrics or {})
    if agent_latency_ms is not None:
        lat = m.get("agent_latencies_ms", [])[-200:] + [agent_latency_ms]
        m["agent_latencies_ms"] = lat
        m["avg_agent_latency_ms"] = int(sum(lat) / len(lat))
        m["p95_agent_latency_ms"] = sorted(lat)[max(0, int(len(lat) * 0.95) - 1)]
    m["tool_calls"] = m.get("tool_calls", 0) + tool_calls
    if user_turn:
        m["user_turns"] = m.get("user_turns", 0) + 1
    st = conv.state or {}
    m["llm_turns"] = st.get("flags", {}).get("llm_turns", 0)
    m["degraded_turns"] = st.get("flags", {}).get("degraded_turns", 0)
    conv.metrics = m


def _finalize(conv: Conversation, status: str) -> None:
    now = datetime.now(UTC)
    conv.status = status
    conv.ended_at = now
    m = dict(conv.metrics or {})
    started = conv.started_at or now
    m["duration_s"] = round((now - started).total_seconds(), 1)
    conv.metrics = m


# ------------------------------------------------------------------ public API
async def start_conversation(
    db: AsyncSession, *, agent: Agent, contact: Contact | None, channel: str, direction: str, label: str,
    campaign_id: uuid.UUID | None = None, conversation_id: uuid.UUID | None = None,
) -> tuple[Conversation, list[ConversationTurn]]:
    now = datetime.now(UTC)
    conv = Conversation(
        id=conversation_id or uuid.uuid4(), tenant_id=agent.tenant_id, agent_id=agent.id, agent_version=agent.version,
        contact_id=contact.id if contact else None, campaign_id=campaign_id, channel=channel, direction=direction,
        status=ConversationStatus.ACTIVE, state=new_state(), metrics={}, started_by_label=label, started_at=now,
        last_activity_at=now,
    )
    db.add(conv)
    await db.flush()
    runtime, _ = await _build(db, conv, agent, contact)
    t0 = time.perf_counter()
    state = new_state()
    greet = runtime.greeting(state, direction)
    conv.state = _json(state)
    turn = _add_turn(db, conv, 0, "agent", greet.reply,
                     {"asking": greet.asking, "latency_ms": int((time.perf_counter() - t0) * 1000), "kind": "greeting",
                      "voice": runtime.spec.voice.model_dump()})
    _update_metrics(conv)
    if contact:
        contact.last_contacted_at = now
    return conv, [turn]


async def _process_turn(db: AsyncSession, conv: Conversation, agent: Agent, contact: Contact | None,
                        text: str) -> tuple[TurnResult, list[ConversationTurn]]:
    runtime, _ = await _build(db, conv, agent, contact)
    state = json.loads(json.dumps(conv.state or new_state()))
    history = [
        turn_out(t) for t in (
            await db.execute(select(ConversationTurn).where(ConversationTurn.conversation_id == conv.id)
                             .order_by(ConversationTurn.seq.desc()).limit(8))
        ).scalars().all()
    ][::-1]
    seq = await _next_seq(db, conv.id)
    t0 = time.perf_counter()
    result = await runtime.respond(state, text, history)
    latency = int((time.perf_counter() - t0) * 1000)
    new_turns = [_add_turn(db, conv, seq, "user", text[:2000],
                           {"intents": result.understanding.get("intents", []), "captured": result.captured,
                            "flags": [f for f in result.flags if f in ("prompt_injection",)]})]
    seq += 1
    for ev in result.tool_events:
        new_turns.append(_add_turn(db, conv, seq, "tool", ev["tool"], ev))
        seq += 1
    new_turns.append(_add_turn(db, conv, seq, "agent", result.reply, {
        "asking": result.asking, "latency_ms": latency, "citations": result.citations, "flags": result.flags,
        "understanding": result.understanding.get("meta", {}), "phase": state.get("phase"),
    }))
    conv.state = _json(state)
    conv.last_activity_at = datetime.now(UTC)
    _update_metrics(conv, agent_latency_ms=latency, tool_calls=len(result.tool_events), user_turn=True)
    if result.end:
        _finalize(conv, ConversationStatus.TRANSFERRED if result.end_status == "transferred" else ConversationStatus.COMPLETED)
    return result, new_turns


async def handle_user_turn(db: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID, text: str) -> dict[str, Any]:
    conv = (
        await db.execute(select(Conversation).where(Conversation.id == conversation_id, Conversation.tenant_id == tenant_id)
                         .with_for_update())
    ).scalar_one_or_none()
    if conv is None:
        raise ConversationError("not_found", "Conversation not found", 404)
    if conv.status != ConversationStatus.ACTIVE:
        raise ConversationError("conversation_ended", "This conversation has already ended")
    agent = await db.get(Agent, conv.agent_id)
    contact = await load_contact(db, tenant_id, conv.contact_id)
    result, turns = await _process_turn(db, conv, agent, contact, text)
    await db.commit()
    await _publish_turns(conv, turns)
    if result.end:
        await start_post_call(db, conv)
    return {"conversation": conversation_out(conv, agent, contact), "turns": [turn_out(t) for t in turns],
            "ended": result.end}


async def end_conversation(db: AsyncSession, tenant_id: uuid.UUID, conversation_id: uuid.UUID,
                           status: str = ConversationStatus.COMPLETED) -> Conversation:
    conv = (
        await db.execute(select(Conversation).where(Conversation.id == conversation_id, Conversation.tenant_id == tenant_id)
                         .with_for_update())
    ).scalar_one_or_none()
    if conv is None:
        raise ConversationError("not_found", "Conversation not found", 404)
    if conv.status == ConversationStatus.ACTIVE:
        _finalize(conv, status)
        await db.commit()
        await _publish_turns(conv, [])
    await start_post_call(db, conv)
    return conv


async def start_post_call(db: AsyncSession, conv: Conversation) -> None:
    """Hand the ended conversation to a durable workflow. Safe to call repeatedly (deterministic id)."""
    from ballast.temporal_client import get_temporal_client

    if conv.campaign_id:  # campaign calls run post-call inside their own CallWorkflow
        return
    wf_id = f"postcall-{conv.id}"
    try:
        client = await get_temporal_client()
        await client.start_workflow(
            "PostCallWorkflow",
            {"tenant_id": str(conv.tenant_id), "conversation_id": str(conv.id),
             "queues": {"main": get_settings().task_queue_main, "ai": get_settings().task_queue_ai}},
            id=wf_id, task_queue=get_settings().task_queue_main,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
    except WorkflowAlreadyStartedError:
        pass
    except Exception as exc:  # noqa: BLE001 - the reconciler sweeps ended conversations without a workflow
        log.warning("postcall.start_deferred", conversation_id=str(conv.id), error=str(exc))
        return
    if conv.post_call_workflow_id != wf_id:
        await db.execute(update(Conversation).where(Conversation.id == conv.id).values(post_call_workflow_id=wf_id))
        await db.commit()
        conv.post_call_workflow_id = wf_id


# ------------------------------------------------------------------ simulated outbound call (campaign worker)
def call_conversation_id(campaign_id: str, contact_id: str, attempt: int) -> uuid.UUID:
    return uuid.UUID(hashlib.sha256(f"{campaign_id}:{contact_id}:{attempt}".encode()).hexdigest()[:32])


class Superseded(Exception):
    """A newer attempt of the same call took over (this one is a zombie whose activity already timed out)."""


async def _commit_fenced(db: AsyncSession, conv_id: uuid.UUID, fence: str) -> None:
    """Commit only if this attempt still owns the conversation (fencing token checked under a row lock).

    Without this, an attempt that Temporal already timed out - but whose worker is still alive - would keep
    writing turns next to its replacement and interleave two calls into one transcript."""
    with db.no_autoflush:
        row = (await db.execute(select(Conversation.metrics).where(Conversation.id == conv_id).with_for_update())).first()
    if row is None or (row[0] or {}).get("fence") != fence:
        await db.rollback()
        raise Superseded(str(conv_id))
    await db.commit()


async def run_simulated_call(db: AsyncSession, *, tenant_id: uuid.UUID, agent_id: uuid.UUID, contact_id: uuid.UUID,
                             campaign_id: uuid.UUID | None, attempt: int, pace_s: float = 0.6,
                             heartbeat=None) -> dict[str, Any]:
    """Run one outbound call end-to-end. Idempotent: a retried activity replays a finished call, and restarts
    a call that was cut off mid-way (worker crash) from a clean slate. Fenced: a superseded attempt stops."""
    try:
        return await _run_simulated_call(db, tenant_id=tenant_id, agent_id=agent_id, contact_id=contact_id,
                                         campaign_id=campaign_id, attempt=attempt, pace_s=pace_s, heartbeat=heartbeat)
    except Superseded:
        log.warning("call.superseded_attempt_stopped", contact_id=str(contact_id), attempt=attempt)
        return {"conversation_id": None, "status": "superseded"}


async def _run_simulated_call(db: AsyncSession, *, tenant_id: uuid.UUID, agent_id: uuid.UUID, contact_id: uuid.UUID,
                              campaign_id: uuid.UUID | None, attempt: int, pace_s: float, heartbeat) -> dict[str, Any]:
    conv_id = call_conversation_id(str(campaign_id), str(contact_id), attempt)
    fence = uuid.uuid4().hex
    existing = (await db.execute(select(Conversation).where(Conversation.id == conv_id).with_for_update())).scalar_one_or_none()
    if existing is not None and existing.status != ConversationStatus.ACTIVE:
        await db.rollback()
        return {"conversation_id": str(existing.id), "status": existing.status, "replayed": True}
    if existing is not None:  # half-finished call from a crashed attempt: the line dropped, redial cleanly
        await db.execute(delete(ConversationTurn).where(ConversationTurn.conversation_id == conv_id))
        await db.delete(existing)
        await db.commit()

    agent = await db.get(Agent, agent_id)
    contact = await load_contact(db, tenant_id, contact_id)
    if agent is None or contact is None:
        return {"conversation_id": None, "status": "skipped", "reason": "missing_agent_or_contact"}
    if contact.dnc:
        return {"conversation_id": None, "status": "skipped_dnc"}

    attrs = contact.attributes or {}
    persona = attrs.get("persona", "eager")
    outcome = dial_outcome(persona, attempt)
    label = f"campaign:{campaign_id}" if campaign_id else "agent:outbound"

    conv = Conversation(
        id=conv_id, tenant_id=tenant_id, agent_id=agent.id, agent_version=agent.version, contact_id=contact.id,
        campaign_id=campaign_id, channel="phone_sim", direction="outbound", status=ConversationStatus.ACTIVE,
        state=new_state(), metrics={"attempt": attempt, "persona": persona, "fence": fence}, started_by_label=label,
        started_at=datetime.now(UTC), last_activity_at=datetime.now(UTC),
    )
    db.add(conv)
    await db.flush()
    ring = _add_turn(db, conv, 0, "tool", "dial", {"tool": "dial", "ok": outcome == "connected",
                                                    "args": {"to": contact.phone, "attempt": attempt},
                                                    "result": {"outcome": outcome}, "latency_ms": 0})
    await db.commit()
    await _publish_turns(conv, [ring])
    await asyncio.sleep(pace_s * 2)

    if outcome == "no_answer":
        _finalize(conv, ConversationStatus.NO_ANSWER)
        contact.last_contacted_at = datetime.now(UTC)
        await _commit_fenced(db, conv_id, fence)
        await _publish_turns(conv, [])
        return {"conversation_id": str(conv.id), "status": conv.status}

    runtime, _ = await _build(db, conv, agent, contact)
    if outcome == "voicemail":
        vm = _add_turn(db, conv, 1, "agent", runtime.voicemail(), {"kind": "voicemail", "latency_ms": 0})
        _finalize(conv, ConversationStatus.VOICEMAIL)
        contact.last_contacted_at = datetime.now(UTC)
        await _commit_fenced(db, conv_id, fence)
        await _publish_turns(conv, [vm])
        return {"conversation_id": str(conv.id), "status": conv.status}

    state = new_state()
    greet = runtime.greeting(state, "outbound")
    conv.state = _json(state)
    g = _add_turn(db, conv, 1, "agent", greet.reply, {"asking": greet.asking, "kind": "greeting", "latency_ms": 0})
    contact.last_contacted_at = datetime.now(UTC)
    await _commit_fenced(db, conv_id, fence)
    await _publish_turns(conv, [g])

    sim = SimulatedCustomer(persona, attrs.get("profile") or {}, agent.use_case, seed=str(conv.id))
    last_agent, asking = greet.reply, greet.asking
    spec = AgentConfig.model_validate(agent.config)
    for _ in range(spec.max_turns + 2):
        if heartbeat:
            await heartbeat()
        await asyncio.sleep(pace_s)
        utterance = sim.reply(last_agent, asking, (conv.state or {}).get("phase", "collect"))
        result, turns = await _process_turn(db, conv, agent, contact, utterance)
        await _commit_fenced(db, conv_id, fence)
        await _publish_turns(conv, turns)
        if result.end:
            break
        last_agent, asking = result.reply, result.asking
    if conv.status == ConversationStatus.ACTIVE:
        _finalize(conv, ConversationStatus.COMPLETED)
        await _commit_fenced(db, conv_id, fence)
        await _publish_turns(conv, [])
    return {"conversation_id": str(conv.id), "status": conv.status}


# ------------------------------------------------------------------ post-call (durable)
async def analyze_conversation(db: AsyncSession, conversation_id: uuid.UUID, heartbeat=None) -> dict[str, Any]:
    conv = await db.get(Conversation, conversation_id)
    if conv is None:
        return {"skipped": True}
    if conv.analysis:  # idempotent: analysis already stored by a previous attempt
        return conv.analysis
    agent = await db.get(Agent, conv.agent_id)
    contact = await load_contact(db, conv.tenant_id, conv.contact_id)
    spec = AgentConfig.model_validate(agent.config)
    turns = [
        turn_out(t) for t in (
            await db.execute(select(ConversationTurn).where(ConversationTurn.conversation_id == conv.id)
                             .order_by(ConversationTurn.seq))
        ).scalars().all()
    ]
    result = await analysis_mod.analyze(spec, conv.status, conv.state or {}, turns, conv.metrics or {},
                                        persona=(conv.metrics or {}).get("persona", ""),
                                        contact_name=contact.name if contact else None, heartbeat=heartbeat)
    return _json(result)


async def apply_outcome(db: AsyncSession, conversation_id: uuid.UUID, result: dict[str, Any]) -> dict[str, Any]:
    conv = (await db.execute(select(Conversation).where(Conversation.id == conversation_id).with_for_update())).scalar_one_or_none()
    if conv is None:
        return {"skipped": True}
    disposition = result["disposition"]
    insights = result.get("insights") or {}
    conv.analysis = result
    conv.disposition = disposition
    conv.sentiment = insights.get("sentiment")
    conv.summary = insights.get("summary")
    contact = await load_contact(db, conv.tenant_id, conv.contact_id)
    stage_from = stage_to = None
    if contact:
        stage_from = contact.stage
        target = STAGE_FOR_DISPOSITION.get(disposition)
        if target == "lost" and contact.stage != "won":
            contact.stage = "lost"
        elif target and CONTACT_STAGES.index(target) > CONTACT_STAGES.index(contact.stage if contact.stage in CONTACT_STAGES else "new"):
            contact.stage = target
        elif contact.stage == "new" and disposition not in ("no_answer",):
            contact.stage = "contacted"
        stage_to = contact.stage
        contact.score = int(result.get("lead_score", contact.score))
        collected = {k: v for k, v in (result.get("collected") or {}).items() if v is not None}
        if collected:
            attrs = dict(contact.attributes or {})
            attrs.setdefault("collected", {}).update(collected)
            contact.attributes = attrs
            if collected.get("email") and not contact.email:
                contact.email = collected["email"]
        await add_activity(db, conv.tenant_id, contact.id, "call.completed",
                           f"{'Outbound' if conv.direction == 'outbound' else 'Inbound'} call - "
                           f"{disposition.replace('_', ' ')}",
                           {"conversation_id": str(conv.id), "disposition": disposition,
                            "summary": insights.get("summary"), "sentiment": insights.get("sentiment"),
                            "qa_score": (result.get("qa") or {}).get("score")},
                           dedupe_key=f"conv:{conv.id}:completed")
        if stage_from != stage_to:
            await add_activity(db, conv.tenant_id, contact.id, "stage.changed", f"Stage: {stage_from} → {stage_to}",
                               {"from": stage_from, "to": stage_to}, dedupe_key=f"conv:{conv.id}:stage")
    if conv.campaign_id and conv.contact_id:
        await db.execute(update(CampaignContact).where(
            CampaignContact.campaign_id == conv.campaign_id, CampaignContact.contact_id == conv.contact_id,
        ).values(disposition=disposition, last_conversation_id=conv.id))
    await db.commit()
    await publish(conv.tenant_id, {"kind": "conversation.analyzed", "conversation_id": str(conv.id),
                                   "disposition": disposition, "campaign_id": str(conv.campaign_id or "")})
    return {"disposition": disposition, "stage_from": stage_from, "stage_to": stage_to}


async def trigger_follow_up(db: AsyncSession, conversation_id: uuid.UUID) -> dict[str, Any]:
    """Start the agent's post-call template workflow (exactly once per conversation)."""
    from ballast.models import Execution
    from ballast.services.executions import (
        InputValidationError,
        create_execution,
        load_template_version,
        start_workflow,
    )
    from ballast.temporal_client import get_temporal_client

    conv = await db.get(Conversation, conversation_id)
    if conv is None or not conv.analysis:
        return {"started": False, "reason": "not_analyzed"}
    agent = await db.get(Agent, conv.agent_id)
    spec = AgentConfig.model_validate(agent.config)
    pc = spec.post_call
    if not pc.template_key or conv.disposition not in pc.dispositions:
        return {"started": False, "reason": "not_configured_for_disposition"}
    contact = await load_contact(db, conv.tenant_id, conv.contact_id)
    collected = (conv.analysis or {}).get("collected") or {}
    email = (contact.email if contact else None) or collected.get("email")
    if not email:
        return {"started": False, "reason": "no_email"}

    existing = (await db.execute(select(IdempotencyRecord).where(
        IdempotencyRecord.tenant_id == conv.tenant_id, IdempotencyRecord.scope == "postcall.follow_up",
        IdempotencyRecord.key == str(conv.id)))).scalar_one_or_none()
    if existing:
        execution = await db.get(Execution, uuid.UUID(existing.resource_id))
    else:
        loaded = await load_template_version(db, conv.tenant_id, pc.template_key)
        if loaded is None:
            return {"started": False, "reason": "template_missing"}
        template, version = loaded
        insights = conv.analysis.get("insights") or {}
        appt = conv.analysis.get("appointment") or {}
        next_step = {
            "appointment_booked": f"Your appointment is confirmed for {appt.get('slot', '')} with {appt.get('resource', '')}.",
            "promise_to_pay": "Thank you for your payment commitment - the payment link is in your SMS.",
            "callback_requested": "We'll call you back at the time you asked for.",
            "transferred": "A member of our team will contact you shortly.",
            "qualified": "A loan advisor will contact you with the next steps.",
        }.get(conv.disposition, "We'll be in touch with the next steps.")
        name = (contact.name if contact else None) or collected.get("full_name") or collected.get("patient_name") or "there"
        try:
            execution = await create_execution(
                db, tenant_id=conv.tenant_id, template=template, version=version,
                input_data={
                    "customer_name": name, "customer_email": email, "agent_name": agent.persona,
                    "company": spec.company, "disposition": conv.disposition,
                    "summary": (insights.get("summary") or "")[:1500], "sentiment": insights.get("sentiment") or "neutral",
                    "next_step": next_step, "conversation_id": str(conv.id),
                },
                started_by_user_id=None, started_by_api_key_id=None, started_by_label=f"agent:{agent.persona}",
                idempotency_key=f"postcall:{conv.id}",
            )
        except InputValidationError as exc:
            return {"started": False, "reason": "invalid_input", "errors": exc.errors}
        db.add(IdempotencyRecord(tenant_id=conv.tenant_id, scope="postcall.follow_up", key=str(conv.id),
                                 request_hash="-", resource_id=str(execution.id)))
        conv.follow_up_execution_id = execution.id
        if contact:
            await add_activity(db, conv.tenant_id, contact.id, "workflow.started",
                               f"Follow-up workflow started: {template.name}",
                               {"execution_id": str(execution.id)}, dedupe_key=f"conv:{conv.id}:followup")
        await db.commit()
    if execution.run_id is None:
        try:
            await start_workflow(await get_temporal_client(), db, execution)
        except Exception as exc:  # noqa: BLE001 - outbox reconciler will start it
            await db.rollback()
            log.warning("postcall.follow_up_start_deferred", error=str(exc))
    await publish(conv.tenant_id, {"kind": "execution.created", "execution_id": str(execution.id)})
    return {"started": True, "execution_id": str(execution.id)}
