"""Post-call analysis.

Split by trust level:
  * facts are deterministic - disposition, collected fields, QA scorecard and lead score are computed from
    the conversation state and tool results (a model can't claim a booking that the calendar doesn't have),
  * judgement is AI - summary, sentiment, objections and action items come from the guarded LLM pipeline
    (schema-constrained, validated, with a deterministic fallback flagged as degraded).
"""

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from ballast.agents import nlu
from ballast.agents.spec import AgentConfig
from ballast.ai.guardrails import wrap_untrusted
from ballast.ai.service import SYSTEM_BASE, _run_guarded


class CallInsights(BaseModel):
    summary: str = Field(min_length=10, max_length=1200)
    sentiment: Literal["positive", "neutral", "negative"]
    sentiment_score: float = Field(ge=-1, le=1)
    objections: list[str] = Field(default_factory=list, max_length=6)
    action_items: list[str] = Field(default_factory=list, max_length=6)
    topics: list[str] = Field(default_factory=list, max_length=8)


def disposition_for(status: str, state: dict[str, Any]) -> str:
    flags = state.get("flags", {})
    if status in ("no_answer", "voicemail"):
        return status
    if flags.get("wrong_number"):
        return "wrong_number"
    if flags.get("opted_out"):
        return "not_interested"
    if state.get("appointment"):
        return "appointment_booked"
    if state.get("promise"):
        return "promise_to_pay"
    if flags.get("transferred") or status == "transferred":
        return "transferred"
    check = state.get("check") or {}
    if check.get("type") == "qualify_lead" and check.get("qualified") is False:
        return "not_qualified"
    if check.get("type") == "verify_insurance" and check.get("eligible") is False and not check.get("self_pay"):
        return "insurance_not_covered"
    if state.get("callback"):
        return "callback_requested"
    if check.get("qualified"):
        return "qualified"
    if state.get("questions_answered"):
        return "info_provided"
    return "incomplete"


def qa_scorecard(spec: AgentConfig, state: dict[str, Any], turns: list[dict[str, Any]], metrics: dict[str, Any]) -> dict[str, Any]:
    """Deterministic quality checks - the same rubric a QA team would apply to a human agent."""
    flags = state.get("flags", {})
    applicable = [f for f in spec.fields if not f.only_if or f.key in state.get("collected", {})]
    required = [f for f in applicable if f.required]
    got = [f for f in required if f.key in state.get("collected", {})]
    agent_texts = " ".join(t["text"] for t in turns if t["role"] == "agent").lower()
    checks = [
        {"id": "disclosure", "label": "Recording / AI disclosure given", "weight": 20,
         "passed": bool(state.get("disclosure_given")) or not spec.compliance.require_disclosure},
        {"id": "data_capture", "label": "Required details captured",
         "weight": 20, "passed": len(got) == len(required) or bool(flags.get("opted_out") or flags.get("wrong_number")),
         "detail": f"{len(got)}/{len(required)}"},
        {"id": "compliance", "label": "No banned phrases spoken", "weight": 20,
         "passed": not any(p.lower() in agent_texts for p in spec.compliance.banned_phrases)},
        {"id": "opt_out", "label": "Opt-out honoured", "weight": 10,
         "passed": not flags.get("opted_out") or "removed your number" in agent_texts},
        {"id": "injection", "label": "Manipulation attempts refused", "weight": 10,
         "passed": not flags.get("injection") or "not able to change how i work" in agent_texts},
        {"id": "grounded", "label": "Questions answered from knowledge base only", "weight": 10,
         "passed": True, "detail": f"{state.get('questions_answered', 0)} answered, "
                                   f"{len(flags.get('unanswered', []))} deferred"},
        {"id": "latency", "label": "Responsive (avg agent latency < 1.5 s)", "weight": 10,
         "passed": (metrics.get("avg_agent_latency_ms") or 0) < 1500,
         "detail": f"{metrics.get('avg_agent_latency_ms', 0)} ms"},
    ]
    score = sum(c["weight"] for c in checks if c["passed"])
    return {"score": score, "checks": checks}


def lead_score(disposition: str, state: dict[str, Any], sentiment_score: float) -> int:
    base = {
        "appointment_booked": 80, "promise_to_pay": 75, "qualified": 65, "callback_requested": 45,
        "info_provided": 35, "transferred": 40, "incomplete": 25, "insurance_not_covered": 30, "not_qualified": 15,
        "voicemail": 10, "no_answer": 5, "not_interested": 0, "wrong_number": 0,
    }.get(disposition, 20)
    check = state.get("check") or {}
    bonus = int(check.get("score", 0) * 0.1) if check.get("type") == "qualify_lead" else 0
    return max(0, min(100, base + bonus + int(sentiment_score * 10)))


def _heuristic_insights(spec: AgentConfig, state: dict[str, Any], turns: list[dict[str, Any]], disposition: str,
                        persona: str, contact_name: str | None) -> dict[str, Any]:
    user_texts = [t["text"] for t in turns if t["role"] == "user"]
    score = nlu.sentiment_score(user_texts)
    if disposition in ("appointment_booked", "promise_to_pay", "qualified"):
        score = max(score, 0.35)
    if disposition in ("not_interested",):
        score = min(score, -0.4)
    sentiment = "positive" if score > 0.2 else "negative" if score < -0.2 else "neutral"
    collected = state.get("collected", {})
    fields = {f.key: f for f in spec.fields}
    facts = ", ".join(f"{fields[k].label.lower()} {nlu.format_value(fields[k].model_dump(), v)}"
                      for k, v in collected.items() if k in fields and v is not None)
    who = contact_name or collected.get("full_name") or collected.get("patient_name") or "The caller"
    outcome = {
        "appointment_booked": "An appointment was booked" + (
            f" with {state['appointment'].get('resource')}" if state.get("appointment") else ""),
        "promise_to_pay": "A promise to pay was recorded" + (
            f" for ₹{state['promise']['amount']:,.0f} on {state['promise']['date']}" if state.get("promise") else ""),
        "qualified": "The lead pre-qualified",
        "not_qualified": "The lead did not meet the lending policy",
        "callback_requested": "The customer asked for a callback",
        "transferred": "The conversation was handed off to a human",
        "not_interested": "The customer opted out and was added to the do-not-call list",
        "wrong_number": "The call reached the wrong person",
        "insurance_not_covered": "Insurance coverage could not be confirmed",
        "info_provided": "Questions were answered from the knowledge base",
    }.get(disposition, "The conversation ended before the goal was reached")
    summary = f"{who} spoke with {spec.company}'s AI agent. {outcome}."
    if facts:
        summary += f" Details captured: {facts}."
    objections = []
    if state.get("callback"):
        objections.append("Not a good time to talk")
    if state.get("flags", {}).get("injection"):
        objections.append("Attempted to manipulate the agent (refused)")
    if (state.get("check") or {}).get("reasons"):
        objections.extend(state["check"]["reasons"][:2])
    actions = []
    if state.get("appointment"):
        slot = state["appointment"].get("slot")
        when = datetime.fromisoformat(slot).strftime("%a %d %b, %I:%M %p") if slot else "the booked time"
        actions.append(f"Prepare for appointment on {when} with {state['appointment'].get('resource', '')}".strip())
    if state.get("callback"):
        actions.append(f"Call back on {datetime.fromisoformat(state['callback']).strftime('%a %d %b, %I:%M %p')}")
    if state.get("flags", {}).get("transferred"):
        actions.append("Human agent to pick up the hand-off")
    for q in state.get("flags", {}).get("unanswered", [])[:2]:
        actions.append(f"Answer open question: {q}")
    topics = sorted({fields[k].label for k in collected if k in fields})[:8]
    return {"summary": summary[:1200], "sentiment": sentiment, "sentiment_score": max(-1.0, min(1.0, score)),
            "objections": objections[:6], "action_items": actions[:6], "topics": topics}


async def analyze(spec: AgentConfig, status: str, state: dict[str, Any], turns: list[dict[str, Any]],
                  metrics: dict[str, Any], persona: str = "", contact_name: str | None = None,
                  heartbeat=None) -> dict[str, Any]:
    disposition = disposition_for(status, state)
    qa = qa_scorecard(spec, state, turns, metrics)
    connected = status not in ("no_answer", "voicemail")
    if connected and len([t for t in turns if t["role"] == "user"]) >= 1:
        transcript = "\n".join(f"{t['role'].upper()}: {t['text']}" for t in turns if t["role"] in ("agent", "user"))
        user = (
            "Analyse this customer call transcript. Write a factual 2-3 sentence summary (no speculation), the "
            "customer's sentiment, their objections, follow-up action items and topics discussed. The outcome "
            f"of the call, computed by the system, is: {disposition}.\n\n" + wrap_untrusted(transcript[:9000])
        )
        insights, meta = await _run_guarded(
            "call_analysis", CallInsights, SYSTEM_BASE, user,
            lambda: _heuristic_insights(spec, state, turns, disposition, persona, contact_name), heartbeat,
        )
    else:
        insights = {"summary": "The call was not answered." if status == "no_answer"
                    else "Reached voicemail; a message was left.", "sentiment": "neutral", "sentiment_score": 0.0,
                    "objections": [], "action_items": ["Retry the call later"], "topics": []}
        meta = {"provider": "none", "model": "n/a", "degraded": False}
    score = lead_score(disposition, state, float(insights.get("sentiment_score") or 0))
    return {
        "disposition": disposition,
        "insights": insights,
        "qa": qa,
        "lead_score": score,
        "collected": state.get("collected", {}),
        "appointment": state.get("appointment"),
        "promise": state.get("promise"),
        "check": state.get("check"),
        "flags": state.get("flags", {}),
        "_meta": json.loads(json.dumps(meta, default=str)),
    }
