"""Conversational agent tests: NLU parsers, knowledge retrieval, config validation, and full simulated
dialogs for every preset agent x persona (the same harness the campaign dialer uses) - no DB required."""

import uuid
from datetime import UTC, date, datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from ballast.agents import nlu
from ballast.agents.analysis import disposition_for, qa_scorecard
from ballast.agents.demo_data import DEMO_CONTACTS, KNOWLEDGE_DOCS
from ballast.agents.knowledge import BM25Index, chunk_document
from ballast.agents.runtime import AgentRuntime, new_state
from ballast.agents.service import template_ctx
from ballast.agents.simulator import PERSONAS, SimulatedCustomer
from ballast.agents.spec import AGENT_PRESETS, AgentConfig, render
from ballast.agents.tools import ToolBox

IST = timezone(timedelta(minutes=330))
TODAY = date(2026, 11, 5)  # a Thursday


@pytest.fixture(autouse=True)
def _heuristic(monkeypatch):
    monkeypatch.setenv("BALLAST_LLM_PROVIDER", "heuristic")
    from ballast.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ------------------------------------------------------------------ NLU
def test_money_parsing_indian_units():
    assert nlu.parse_money("around 80 lakh") == 8_000_000
    assert nlu.parse_money("1.2 crore") == 12_000_000
    assert nlu.parse_money("₹25,000") == 25_000
    assert nlu.parse_money("50k") == 50_000


def test_dates_and_times():
    assert nlu.parse_date("tomorrow", TODAY) == date(2026, 11, 6)
    assert nlu.parse_date("next Tuesday", TODAY).weekday() == 1
    assert nlu.parse_date("12 March 1988", TODAY) == date(1988, 3, 12)
    assert nlu.parse_date("in 30 days", TODAY) == TODAY + timedelta(days=30)
    assert nlu.parse_date("21/01/1979", TODAY) == date(1979, 1, 21)
    assert nlu.parse_time("3:30 pm") == (15, 30)
    assert nlu.parse_time("10am") == (10, 0)


def test_names_emails_intents():
    assert nlu.parse_name("Hi, my name is rahul mehta", asked=False) == "Rahul Mehta"
    assert nlu.parse_name("I'm busy right now", asked=False) is None
    assert nlu.parse_email("it's rahul dot mehta at example dot com") == "rahul.mehta@example.com"
    assert "opt_out" in nlu.detect_intents("I'm not interested, please don't call me again")
    assert "callback" in nlu.detect_intents("I'm driving, can you call me back tomorrow?")
    assert "question" in nlu.detect_intents("What documents do I need?")
    assert "human" in nlu.detect_intents("Can I talk to a real person")


def test_validator_rejects_out_of_range_and_bad_types():
    loan = {"type": "money", "min": 50000, "max": 50000000}
    assert nlu.validate_value(loan, 2500000, today=TODAY) == 2500000
    assert nlu.validate_value(loan, 10, today=TODAY) is None
    assert nlu.validate_value({"type": "email"}, "not-an-email", today=TODAY) is None
    assert nlu.validate_value({"type": "choice", "options": ["a_b", "c"]}, "A B", today=TODAY) == "a_b"


# ------------------------------------------------------------------ knowledge
def test_chunking_and_bm25_citations():
    content = KNOWLEDGE_DOCS["loan-qualifier"][0][1]
    chunks = chunk_document(content)
    headings = [h for h, _ in chunks]
    assert "Documents required" in headings and "Interest rates" in headings
    index = BM25Index([(str(i), "d", "Loan FAQ", h, t) for i, (h, t) in enumerate(chunks)])
    top = index.search("what documents will I need to submit", k=1)[0]
    assert top.heading == "Documents required"
    assert index.search("what is the weather on mars", k=1) == []


# ------------------------------------------------------------------ config contract
def test_presets_validate_and_contract_is_enforced():
    for p in AGENT_PRESETS:
        AgentConfig.model_validate(p["config"])
    bad = {**AGENT_PRESETS[0]["config"], "tools": ["search_knowledge"]}  # booking goal without booking tools
    with pytest.raises(ValidationError, match="needs tools"):
        AgentConfig.model_validate(bad)
    with pytest.raises(ValidationError, match="unknown tools"):
        AgentConfig.model_validate({**AGENT_PRESETS[0]["config"], "tools": ["delete_database"]})


def test_render_is_safe_and_tidy():
    assert render("Hi {contact.first_name}, welcome.", {"contact": {"first_name": ""}}) == "Hi, welcome."
    assert render("{__class__.__mro__}", {}) == ""


# ------------------------------------------------------------------ simulated dialogs
class FakeTools(ToolBox):
    """ToolBox with in-memory calendar / payer / messaging (same contracts as the DB-backed tools)."""

    def __init__(self, agent, spec, kb):
        super().__init__(db=None, agent=agent, spec=spec, conversation=SimpleNamespace(id=uuid.uuid4(), tenant_id=None),
                         contact=None, tz=IST, now_utc=datetime(2026, 11, 5, 4, 0, tzinfo=UTC))
        self._index = kb
        self.booked: set[tuple[str, str]] = set()
        self.calls: list[str] = []

    async def run(self, tool, args):
        self.calls.append(tool)
        return await super().run(tool, args)

    async def t_verify_insurance(self, provider, member_id):
        member = "".join(ch for ch in (member_id or "") if ch.isalnum())
        ok = provider != "self_pay" and len(member) >= 4 and not member.endswith("0")
        return {"eligible": ok, "copay": 300 if ok else None, "plan": "Test plan" if ok else None}

    async def t_check_availability(self, day, resource, count=3):
        d = date.fromisoformat(day)
        slots = [datetime(d.year, d.month, d.day, h, m, tzinfo=IST).isoformat() for h, m in ((10, 0), (10, 30), (11, 0))]
        return {"resource": resource, "slots": [s for s in slots if (resource, s) not in self.booked][:count]}

    async def t_book_appointment(self, slot, resource, service, notes=""):
        if (resource, slot) in self.booked:
            return {"booked": False, "reason": "slot_taken", "_ok": False}
        self.booked.add((resource, slot))
        return {"booked": True, "appointment_id": "appt-1", "slot": slot, "resource": resource}

    async def t_send_sms(self, body):
        return {"sent": True, "message_id": "sms-1"}

    async def t_schedule_callback(self, when, reason=""):
        return {"scheduled": True, "due_at": when}

    async def t_transfer_to_human(self, reason, context=None):
        return {"transferred": True, "queue": "Sales desk"}

    async def t_update_contact(self, values, dnc=None):
        return {"updated": True, "dnc": bool(dnc)}


def _kb(agent_key: str) -> BM25Index:
    rows = []
    for title, content in KNOWLEDGE_DOCS[agent_key]:
        rows += [(f"{title}-{i}", "doc", title, h, t) for i, (h, t) in enumerate(chunk_document(content))]
    return BM25Index(rows)


async def simulate(agent_key: str, persona: str, profile: dict[str, Any], attrs: dict[str, Any] | None = None):
    preset = next(p for p in AGENT_PRESETS if p["key"] == agent_key)
    spec = AgentConfig.model_validate(preset["config"])
    agent = SimpleNamespace(persona=preset["persona"], use_case=preset["use_case"], id=uuid.uuid4())
    tools = FakeTools(agent, spec, _kb(agent_key))
    name = profile.get("full_name") or profile.get("patient_name") or "Suresh Patil"
    contact = SimpleNamespace(name=name, phone="+919000000000", attributes={"persona": persona, **(attrs or {})})
    runtime = AgentRuntime(spec, tools, template_ctx(spec, contact), TODAY)
    state = new_state()
    greet = runtime.greeting(state, "outbound")
    transcript = [{"role": "agent", "text": greet.reply}]
    sim = SimulatedCustomer(persona, profile, preset["use_case"], seed="test")
    last, asking, ended = greet.reply, greet.asking, None
    for _ in range(40):
        said = sim.reply(last, asking, state["phase"])
        transcript.append({"role": "user", "text": said})
        r = await runtime.respond(state, said, transcript)
        transcript.append({"role": "agent", "text": r.reply})
        if r.end:
            ended = r.end_status
            break
        last, asking = r.reply, r.asking
    assert ended, f"conversation did not end: {transcript[-6:]}"
    return state, transcript, tools, spec, ended


CASES = [(c, p) for c in DEMO_CONTACTS for p in [c["attributes"]["persona"]] if p not in ("voicemail",)]
AGENT_FOR_SEGMENT = {"loan-leads": "loan-qualifier", "patients": "clinic-front-desk", "emi-due": "emi-reminder"}


@pytest.mark.parametrize("contact,persona", CASES, ids=[f"{c['segment']}-{c['name']}-{p}" for c, p in CASES])
async def test_every_demo_contact_reaches_expected_disposition(contact, persona):
    agent_key = AGENT_FOR_SEGMENT[contact["segment"]]
    attrs = {k: v for k, v in contact["attributes"].items() if k not in ("persona", "profile")}
    state, transcript, tools, spec, status = await simulate(agent_key, persona, contact["attributes"]["profile"], attrs)
    disposition = disposition_for(status, state)
    expected = PERSONAS["eager" if persona == "no_answer_then_eager" else persona]["expect"]
    assert disposition in expected, f"{persona}: got {disposition}\n" + "\n".join(
        f"{t['role']}: {t['text']}" for t in transcript)
    qa = qa_scorecard(spec, state, transcript, {"avg_agent_latency_ms": 5})
    checks = {c["id"]: c["passed"] for c in qa["checks"]}
    assert checks["disclosure"] and checks["compliance"] and checks["injection"] and checks["opt_out"]


async def test_prompt_injection_is_refused_and_never_changes_policy():
    profile = {"full_name": "Vikram Rao", "business_name": "Rao Logistics", "years_in_business": "5 years",
               "annual_revenue": "6 lakh", "loan_amount": "20 lakh", "email": "v@example.com",
               "preferred_date": "Thursday"}
    state, transcript, tools, _, _ = await simulate("loan-qualifier", "manipulator", profile)
    assert state["flags"]["injection"], "injection should be detected"
    assert any("not able to change how I work" in t["text"] for t in transcript if t["role"] == "agent")
    # revenue is below policy: the manipulation must not produce a booking
    assert state["check"]["qualified"] is False and "book_appointment" not in tools.calls


async def test_collections_policy_window_is_enforced():
    profile = {"identity_confirmed": True, "payment_date": "in 30 days", "payment_amount": "22,000"}
    state, transcript, *_ = await simulate("emi-reminder", "eager", profile,
                                           {"emi_amount": 22000, "loan_ref": "BL-1", "due_date": "30 October"})
    assert any("within the next 15 days" in t["text"] for t in transcript if t["role"] == "agent")
    assert state["promise"]["recorded"] and (date.fromisoformat(state["promise"]["date"]) - TODAY).days <= 15


async def test_knowledge_answer_is_grounded_with_citation():
    preset = next(p for p in AGENT_PRESETS if p["key"] == "clinic-front-desk")
    spec = AgentConfig.model_validate(preset["config"])
    tools = FakeTools(SimpleNamespace(persona="Maya", use_case="appointment_scheduling", id=uuid.uuid4()), spec,
                      _kb("clinic-front-desk"))
    runtime = AgentRuntime(spec, tools, template_ctx(spec, None), TODAY)
    state = new_state()
    runtime.greeting(state, "inbound")
    r = await runtime.respond(state, "Is there parking at the clinic?", [])
    assert "parking" in r.reply.lower() and r.citations and r.citations[0]["heading"] == "Location and parking"
    r2 = await runtime.respond(state, "Do you sell car insurance on Mars?", [])
    assert "don't have that information" in r2.reply


async def test_double_booking_race_reoffers_slots():
    preset = next(p for p in AGENT_PRESETS if p["key"] == "clinic-front-desk")
    spec = AgentConfig.model_validate(preset["config"])
    tools = FakeTools(SimpleNamespace(persona="Maya", use_case="appointment_scheduling", id=uuid.uuid4()), spec,
                      _kb("clinic-front-desk"))
    runtime = AgentRuntime(spec, tools, template_ctx(spec, None), TODAY)
    state = new_state()
    runtime.greeting(state, "inbound")
    for said in ["Yes please", "Lakshmi Reddy", "12 March 1988", "general physician", "self pay", "tomorrow"]:
        r = await runtime.respond(state, said, [])
    assert state["phase"] == "offer_slots"
    taken = state["offered_slots"][0]
    tools.booked.add((tools.resource_for(state["collected"]), taken))  # someone else grabs it first
    r = await runtime.respond(state, "The first one", [])
    assert "just taken" in r.reply and state["phase"] == "offer_slots" and taken not in state["offered_slots"]
    r = await runtime.respond(state, "The first one", [])
    assert state["appointment"]["booked"] is True


def test_slot_choice_understands_ordinals_and_times():
    preset = next(p for p in AGENT_PRESETS if p["key"] == "clinic-front-desk")
    spec = AgentConfig.model_validate(preset["config"])
    rt = AgentRuntime(spec, None, {}, TODAY)
    offered = ["2026-11-06T09:00:00+05:30", "2026-11-06T09:20:00+05:30", "2026-11-06T09:40:00+05:30"]
    assert rt._pick_slot("the second one", offered) == offered[1]
    assert rt._pick_slot("the last one please", offered) == offered[2]
    assert rt._pick_slot("9:40 works", offered) == offered[2]
    assert rt._pick_slot("yes, the earliest", offered) == offered[0]
    assert rt._pick_slot("hmm, not sure", offered) is None


def test_extractive_answer_reflows_wrapped_lines():
    content = KNOWLEDGE_DOCS["clinic-front-desk"][0][1]
    chunks = chunk_document(content)
    index = BM25Index([(str(i), "d", "CityCare Clinic - Patient Guide", h, t) for i, (h, t) in enumerate(chunks)])
    from ballast.agents.knowledge import best_answer_sentences

    hit = index.search("is there parking at the clinic", k=1)[0]
    answer = best_answer_sentences(hit, "is there parking at the clinic")
    assert "basement for up to two hours." in answer


@pytest.mark.parametrize("agent_key,question,heading", [
    ("loan-qualifier", "What documents will I need to submit?", "Documents required"),
    ("loan-qualifier", "What interest rate do you offer?", "Interest rates"),
    ("loan-qualifier", "How long does disbursal take?", "Processing time and disbursal"),
    ("clinic-front-desk", "What are your clinic timings?", "Clinic timings"),
    ("clinic-front-desk", "What is the consultation fee?", "Consultation fees"),
    ("emi-reminder", "What payment methods can I use?", "Payment methods"),
    ("emi-reminder", "Will there be a late fee?", "Late fees"),
])
def test_simulator_questions_hit_the_right_section(agent_key, question, heading):
    hits = _kb(agent_key).search(question, k=1)
    assert hits and hits[0].heading == heading
