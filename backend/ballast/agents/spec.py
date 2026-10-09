"""Agent configuration contract (validated on every write) and built-in agent presets."""

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

FieldType = Literal["text", "name", "email", "phone", "money", "number", "date", "datetime", "choice", "boolean"]

TOOLS: dict[str, str] = {
    "search_knowledge": "Answer questions from the agent's knowledge base (with citations).",
    "qualify_lead": "Deterministic lead-qualification policy (revenue, vintage, loan-to-revenue).",
    "verify_insurance": "Real-time insurance eligibility check against the payer system.",
    "check_availability": "Find free slots in the calendar for a resource.",
    "book_appointment": "Book a slot (idempotent; double-booking is impossible by DB constraint).",
    "record_promise_to_pay": "Record a payment commitment (policy-limited window).",
    "send_sms": "Send an SMS via the notification gateway (idempotent).",
    "schedule_callback": "Schedule a callback and set the CRM next action.",
    "transfer_to_human": "Warm hand-off to a human agent with context.",
    "update_contact": "Write collected details to the CRM contact.",
}

DISPOSITIONS = [
    "appointment_booked", "qualified", "not_qualified", "promise_to_pay", "callback_requested", "transferred",
    "not_interested", "wrong_number", "insurance_not_covered", "info_provided", "incomplete", "no_answer",
    "voicemail",
]

POSITIVE_DISPOSITIONS = {"appointment_booked", "qualified", "promise_to_pay"}


class FieldSpec(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    label: str = Field(min_length=2, max_length=80)
    type: FieldType = "text"
    required: bool = True
    ask: str = Field(min_length=3, max_length=300)
    preamble: str | None = Field(default=None, max_length=400)
    options: list[str] = Field(default_factory=list)
    min: float | None = None
    max: float | None = None
    after_check: bool = False
    only_if: dict[str, Any] | None = None  # {"field": "...", "not_in": [...]} | {"field": "...", "in": [...]}

    @model_validator(mode="after")
    def _choice_needs_options(self):
        if self.type == "choice" and not self.options:
            raise ValueError(f"field '{self.key}': choice fields need options")
        return self


class GoalSpec(BaseModel):
    type: Literal["book_appointment", "promise_to_pay", "collect_only"]
    pre_check: Literal["qualify_lead", "verify_insurance"] | None = None
    resource: str = "Team calendar"
    resource_field: str | None = None
    resource_map: dict[str, str] = Field(default_factory=dict)
    service: str = "Consultation"
    slot_minutes: int = Field(default=30, ge=10, le=240)
    date_field: str | None = None
    business_hours: tuple[int, int] = (9, 18)
    qualification: dict[str, float] = Field(default_factory=dict)
    insurance_field: str | None = None
    member_id_field: str | None = None
    amount_field: str | None = None
    max_promise_days: int = Field(default=15, ge=1, le=90)


class VoiceSpec(BaseModel):
    lang: str = "en-IN"
    rate: float = Field(default=1.0, ge=0.5, le=2.0)
    pitch: float = Field(default=1.0, ge=0.0, le=2.0)
    voice_hint: str = ""


class ComplianceSpec(BaseModel):
    require_disclosure: bool = True
    banned_phrases: list[str] = Field(default_factory=list)
    honour_opt_out: bool = True


class PostCallSpec(BaseModel):
    template_key: str | None = None
    dispositions: list[str] = Field(default_factory=list)


class AgentConfig(BaseModel):
    company: str = Field(min_length=2, max_length=120)
    greeting_inbound: str = Field(min_length=5, max_length=600)
    greeting_outbound: str = Field(min_length=5, max_length=600)
    greeting_asks_first_field: bool = False
    disclosure: str = Field(default="This call is recorded for quality and compliance.", max_length=300)
    system_prompt: str = Field(default="", max_length=4000)
    closing: str = Field(default="Thank you for your time. Have a great day!", max_length=400)
    fields: list[FieldSpec] = Field(min_length=1, max_length=20)
    goal: GoalSpec
    tools: list[str] = Field(default_factory=list)
    knowledge_enabled: bool = True
    max_turns: int = Field(default=30, ge=4, le=80)
    voice: VoiceSpec = Field(default_factory=VoiceSpec)
    compliance: ComplianceSpec = Field(default_factory=ComplianceSpec)
    post_call: PostCallSpec = Field(default_factory=PostCallSpec)
    voicemail_message: str = Field(default="", max_length=600)

    @field_validator("tools")
    @classmethod
    def _known_tools(cls, v: list[str]) -> list[str]:
        unknown = [t for t in v if t not in TOOLS]
        if unknown:
            raise ValueError(f"unknown tools: {unknown}")
        return v

    @model_validator(mode="after")
    def _consistency(self):
        keys = [f.key for f in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError("field keys must be unique")
        g = self.goal
        for ref in (g.date_field, g.resource_field, g.insurance_field, g.member_id_field, g.amount_field):
            if ref and ref not in keys:
                raise ValueError(f"goal references unknown field '{ref}'")
        required_tools = {
            "book_appointment": {"check_availability", "book_appointment"},
            "promise_to_pay": {"record_promise_to_pay"},
            "collect_only": set(),
        }[g.type]
        if g.pre_check:
            required_tools.add(g.pre_check)
        missing = required_tools - set(self.tools)
        if missing:
            raise ValueError(f"goal '{g.type}' needs tools {sorted(missing)}")
        for f in self.fields:
            if f.only_if and f.only_if.get("field") not in keys:
                raise ValueError(f"field '{f.key}' only_if references unknown field")
        for d in self.post_call.dispositions:
            if d not in DISPOSITIONS:
                raise ValueError(f"unknown disposition '{d}'")
        return self


def render(template: str, ctx: dict[str, Any]) -> str:
    """Tiny, safe {a.b} placeholder renderer (no expressions, no attribute access on objects)."""

    def repl(m: re.Match[str]) -> str:
        cur: Any = ctx
        for part in m.group(1).split("."):
            if not isinstance(cur, dict) or part not in cur:
                return ""
            cur = cur[part]
        return "" if cur is None else str(cur)

    out = re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_.]*)\}", repl, template)
    out = re.sub(r"\s{2,}", " ", out).replace(" ,", ",")
    out = re.sub(r",\s*([.!?])", r"\1", out)  # "Thanks, ." when a placeholder is empty
    return out.strip()


# ====================================================================== presets
LOAN_QUALIFIER: dict[str, Any] = {
    "company": "Acme Fintech",
    "greeting_inbound": "Hi, I'm Aarav, Acme Fintech's AI loan assistant. {disclosure} I can check your eligibility "
    "for a business loan in about two minutes. Shall we begin?",
    "greeting_outbound": "Hi {contact.first_name}, this is Aarav, an AI assistant calling from Acme Fintech about "
    "your business loan enquiry. {disclosure} Do you have two minutes?",
    "disclosure": "This call is recorded for quality and compliance.",
    "system_prompt": "You are Aarav, a warm, concise loan pre-qualification assistant for Acme Fintech, a regulated "
    "lender in India. Never promise approval, interest rates outside the published range, or anything not in the "
    "knowledge base. If the caller wants a human, transfer them.",
    "closing": "Thanks for your time, {contact.first_name}. Have a great day!",
    "fields": [
        {"key": "full_name", "label": "Full name", "type": "name", "ask": "May I have your full name, please?"},
        {"key": "business_name", "label": "Business name", "type": "text",
         "ask": "What's the name of your business?"},
        {"key": "years_in_business", "label": "Years in business", "type": "number", "min": 0, "max": 100,
         "ask": "How many years has the business been operating?"},
        {"key": "annual_revenue", "label": "Annual revenue", "type": "money", "min": 0,
         "ask": "Roughly what is the business's annual revenue?"},
        {"key": "loan_amount", "label": "Loan amount", "type": "money", "min": 50000, "max": 50000000,
         "ask": "And how much would you like to borrow?"},
        {"key": "email", "label": "Email", "type": "email",
         "ask": "What's the best email address to send the details to?"},
        {"key": "preferred_date", "label": "Preferred consultation day", "type": "date", "after_check": True,
         "ask": "Which day would suit you for a 30-minute call with our loan advisor?"},
    ],
    "goal": {
        "type": "book_appointment", "pre_check": "qualify_lead", "resource": "Neha Kapoor (Loan Advisor)",
        "service": "Business loan consultation", "slot_minutes": 30, "date_field": "preferred_date",
        "qualification": {"min_annual_revenue": 1000000, "min_years": 1, "max_loan_to_revenue": 0.5},
    },
    "tools": ["search_knowledge", "qualify_lead", "check_availability", "book_appointment", "send_sms",
              "schedule_callback", "transfer_to_human", "update_contact"],
    "voice": {"lang": "en-IN", "rate": 1.02, "pitch": 1.0, "voice_hint": "male"},
    "compliance": {"require_disclosure": True, "honour_opt_out": True,
                   "banned_phrases": ["guaranteed approval", "100% approval", "no credit check",
                                      "risk-free", "lowest rate in india"]},
    "post_call": {"template_key": "post-call-follow-up",
                  "dispositions": ["appointment_booked", "qualified", "callback_requested", "transferred"]},
    "voicemail_message": "Hi {contact.first_name}, this is Aarav from Acme Fintech about your business loan "
    "enquiry. We'll try you again shortly, or reply to our SMS to pick a time. Thank you!",
}

CLINIC_FRONT_DESK: dict[str, Any] = {
    "company": "CityCare Multispeciality Clinic",
    "greeting_inbound": "Thank you for calling CityCare Clinic, this is Maya, the clinic's AI front-desk assistant. "
    "{disclosure} I can book an appointment for you. Shall we get started?",
    "greeting_outbound": "Hello {contact.first_name}, this is Maya, the AI assistant from CityCare Clinic. "
    "{disclosure} I'm calling to help you schedule your visit. Is now a good time?",
    "disclosure": "This call is recorded, and your details are handled under our patient privacy policy.",
    "system_prompt": "You are Maya, a calm and caring front-desk assistant for CityCare Clinic. You never give "
    "medical advice or diagnoses. For emergencies tell the caller to dial 112 immediately.",
    "closing": "Thank you for choosing CityCare. Take care!",
    "fields": [
        {"key": "patient_name", "label": "Patient name", "type": "name",
         "ask": "May I have the patient's full name?"},
        {"key": "date_of_birth", "label": "Date of birth", "type": "date",
         "ask": "And the patient's date of birth, for verification?"},
        {"key": "reason_for_visit", "label": "Department", "type": "choice",
         "options": ["general_physician", "dermatology", "pediatrics", "orthopedics"],
         "ask": "Which department do you need - general physician, dermatology, pediatrics or orthopedics?"},
        {"key": "insurance_provider", "label": "Insurance provider", "type": "choice",
         "options": ["star_health", "hdfc_ergo", "icici_lombard", "niva_bupa", "care_health", "self_pay"],
         "ask": "Will you be using insurance? If so, which provider - for example Star Health, HDFC Ergo, "
                "ICICI Lombard, Niva Bupa or Care Health? Or self pay?"},
        {"key": "member_id", "label": "Insurance member ID", "type": "text",
         "only_if": {"field": "insurance_provider", "not_in": ["self_pay"]},
         "ask": "Could you read out the insurance member ID on the card?"},
        {"key": "preferred_date", "label": "Preferred date", "type": "date", "after_check": True,
         "ask": "Which day would you like to come in?"},
    ],
    "goal": {
        "type": "book_appointment", "pre_check": "verify_insurance", "resource": "Dr. Asha Sharma (General Physician)",
        "resource_field": "reason_for_visit",
        "resource_map": {
            "general_physician": "Dr. Asha Sharma (General Physician)",
            "dermatology": "Dr. Vikram Rao (Dermatologist)",
            "pediatrics": "Dr. Leela Menon (Pediatrician)",
            "orthopedics": "Dr. Arjun Nair (Orthopedics)",
        },
        "service": "Outpatient consultation", "slot_minutes": 20, "date_field": "preferred_date",
        "insurance_field": "insurance_provider", "member_id_field": "member_id", "business_hours": [9, 17],
    },
    "tools": ["search_knowledge", "verify_insurance", "check_availability", "book_appointment", "send_sms",
              "schedule_callback", "transfer_to_human", "update_contact"],
    "voice": {"lang": "en-IN", "rate": 0.98, "pitch": 1.1, "voice_hint": "female"},
    "compliance": {"require_disclosure": True, "honour_opt_out": True,
                   "banned_phrases": ["your diagnosis is", "i diagnose", "you should take", "guaranteed cure"]},
    "post_call": {"template_key": "post-call-follow-up", "dispositions": ["appointment_booked", "transferred"]},
    "voicemail_message": "Hello {contact.first_name}, this is Maya from CityCare Clinic calling to schedule "
    "your visit. Please call us back or reply to our SMS. Thank you!",
}

EMI_COLLECTIONS: dict[str, Any] = {
    "company": "Acme Fintech",
    "greeting_inbound": "Hello, this is Kabir, Acme Fintech's AI payments assistant. {disclosure} "
    "Am I speaking with {contact.name}?",
    "greeting_outbound": "Hello, this is Kabir, an AI assistant from Acme Fintech. {disclosure} "
    "Am I speaking with {contact.name}?",
    "greeting_asks_first_field": True,
    "disclosure": "This call is recorded.",
    "system_prompt": "You are Kabir, a respectful EMI reminder assistant. Follow fair-practice collection rules: "
    "never threaten, never shame, never discuss the debt with anyone other than the borrower.",
    "closing": "Thank you, {contact.first_name}. Have a good day.",
    "fields": [
        {"key": "identity_confirmed", "label": "Identity confirmed", "type": "boolean",
         "ask": "Am I speaking with {contact.name}?"},
        {"key": "payment_date", "label": "Promise-to-pay date", "type": "date",
         "preamble": "Thanks for confirming. I'm calling about your EMI of {attr.emi_amount_display} for loan "
                     "{attr.loan_ref}, which was due on {attr.due_date}.",
         "ask": "When will you be able to make this payment?"},
        {"key": "payment_amount", "label": "Promised amount", "type": "money", "min": 100,
         "ask": "And how much will you be able to pay on that day?"},
    ],
    "goal": {"type": "promise_to_pay", "date_field": "payment_date", "amount_field": "payment_amount",
             "max_promise_days": 15},
    "tools": ["search_knowledge", "record_promise_to_pay", "send_sms", "schedule_callback", "transfer_to_human",
              "update_contact"],
    "voice": {"lang": "en-IN", "rate": 1.0, "pitch": 0.95, "voice_hint": "male"},
    "compliance": {"require_disclosure": True, "honour_opt_out": True,
                   "banned_phrases": ["legal action", "police", "arrest", "we will visit your home", "shame"]},
    "post_call": {"template_key": "post-call-follow-up", "dispositions": ["promise_to_pay", "transferred"]},
    "voicemail_message": "Hello, this is Kabir from Acme Fintech with a reminder for {contact.first_name}. "
    "Please call us back at your convenience. Thank you.",
}

AGENT_PRESETS: list[dict[str, Any]] = [
    {
        "key": "loan-qualifier", "name": "Business Loan Qualifier", "persona": "Aarav",
        "use_case": "lead_qualification", "language": "en-IN", "config": LOAN_QUALIFIER,
        "description": "Calls inbound loan leads within minutes, pre-qualifies them with a deterministic credit "
        "policy and books a consultation with a human loan advisor (BFSI sales agent).",
    },
    {
        "key": "clinic-front-desk", "name": "Clinic Front Desk", "persona": "Maya",
        "use_case": "appointment_scheduling", "language": "en-IN", "config": CLINIC_FRONT_DESK,
        "description": "Verifies the patient, checks insurance eligibility in real time and books the right "
        "specialist - a healthcare front-office agent.",
    },
    {
        "key": "emi-reminder", "name": "EMI Payment Reminder", "persona": "Kabir",
        "use_case": "collections", "language": "en-IN", "config": EMI_COLLECTIONS,
        "description": "Fair-practice EMI reminder: verifies the borrower, captures a policy-limited "
        "promise-to-pay and sends a payment link by SMS.",
    },
]
