"""Registry of actions a workflow template may invoke.

The catalog is the contract between template authors and worker code: templates can only call
registered actions, every action declares which integration (tool) it needs, which task queue it
runs on, and sensible timeout / retry defaults. This is what makes tool execution *authorised*
rather than free-form - neither a template nor an AI model can invent a new side effect.
"""

from dataclasses import asdict, dataclass, field
from typing import Literal

Queue = Literal["main", "ai"]
Kind = Literal["integration", "ai", "policy", "platform"]


@dataclass(frozen=True)
class ActionSpec:
    name: str
    title: str
    description: str
    kind: Kind
    queue: Queue = "main"
    integration: str | None = None
    side_effect: bool = False
    compensation: str | None = None
    default_timeout_s: int = 30
    default_max_attempts: int = 6
    inputs: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


_ACTIONS: list[ActionSpec] = [
    # ---------------------------------------------------------------- validation / policy (deterministic)
    ActionSpec(
        "validation.validate_business",
        "Validate business application",
        "Deterministic validation of an onboarding application: formats, registration number patterns, "
        "allowed jurisdictions.",
        kind="policy",
        inputs={"application": "object"},
        outputs={"valid": "bool", "errors": "list[str]", "warnings": "list[str]"},
    ),
    ActionSpec(
        "policy.evaluate_onboarding_risk",
        "Evaluate onboarding risk policy",
        "Rule-based risk scoring. Combines registry, sanctions, document and AI signals. AI can only "
        "escalate risk, never lower it.",
        kind="policy",
        inputs={"application": "object", "extraction": "object", "registry": "object", "sanctions": "object",
                "ai_assessment": "object", "config": "object"},
        outputs={"risk_score": "int", "decision": "approve|review|reject", "reasons": "list"},
    ),
    ActionSpec(
        "policy.match_invoice",
        "Three-way invoice match",
        "Compares invoice (declared + AI-extracted) against the purchase order with tolerances.",
        kind="policy",
        inputs={"invoice": "object", "extraction": "object", "purchase_order": "object", "config": "object"},
        outputs={"status": "matched|mismatch", "requires_approval": "bool", "variance_pct": "float"},
    ),
    # ---------------------------------------------------------------- documents
    ActionSpec(
        "documents.extract_text",
        "Extract document text",
        "Loads tenant documents from storage and extracts text (PDF / plain text).",
        kind="platform",
        inputs={"document_ids": "list[uuid]"},
        outputs={"text": "str", "has_text": "bool", "documents": "list"},
    ),
    # ---------------------------------------------------------------- AI (advisory, guarded)
    ActionSpec(
        "ai.extract_fields",
        "AI structured extraction",
        "LLM extracts schema-validated fields from document text with grounding checks, prompt-injection "
        "detection and deterministic fallback.",
        kind="ai",
        queue="ai",
        default_timeout_s=180,
        default_max_attempts=3,
        inputs={"schema": "business_registration|invoice", "text": "str"},
        outputs={"fields": "object", "confidence": "float", "_meta": "object"},
    ),
    ActionSpec(
        "ai.assess_risk",
        "AI risk assessment",
        "LLM produces an advisory risk narrative and recommendation. Never executes actions.",
        kind="ai",
        queue="ai",
        default_timeout_s=180,
        default_max_attempts=3,
        inputs={"context": "object"},
        outputs={"risk_level": "low|medium|high", "recommendation": "approve|review|reject", "summary": "str"},
    ),
    ActionSpec(
        "ai.classify",
        "AI classification",
        "Classifies free text into one of the allowed labels with priority and rationale.",
        kind="ai",
        queue="ai",
        default_timeout_s=120,
        default_max_attempts=3,
        inputs={"text": "str", "labels": "list[str]"},
        outputs={"label": "str", "priority": "str", "confidence": "float"},
    ),
    ActionSpec(
        "ai.draft_message",
        "AI draft message",
        "Drafts a customer-facing message for a given purpose and context.",
        kind="ai",
        queue="ai",
        default_timeout_s=120,
        default_max_attempts=3,
        inputs={"purpose": "str", "context": "object"},
        outputs={"subject": "str", "body": "str"},
    ),
    # ---------------------------------------------------------------- CRM
    ActionSpec(
        "crm.upsert_customer",
        "Create CRM customer",
        "Creates the customer record in the CRM (idempotent).",
        kind="integration",
        integration="crm",
        side_effect=True,
        compensation="crm.archive_customer",
        outputs={"customer_id": "str"},
    ),
    ActionSpec(
        "crm.update_customer_status",
        "Update CRM customer status",
        "Sets the lifecycle status of a CRM customer.",
        kind="integration",
        integration="crm",
        side_effect=True,
        inputs={"customer_id": "str", "status": "str"},
    ),
    ActionSpec(
        "crm.archive_customer",
        "Archive CRM customer",
        "Compensation: archives a CRM customer created by an aborted workflow.",
        kind="integration",
        integration="crm",
        side_effect=True,
        default_max_attempts=10,
    ),
    ActionSpec(
        "crm.create_case",
        "Create CRM case",
        "Opens a support case in the CRM (idempotent).",
        kind="integration",
        integration="crm",
        side_effect=True,
        compensation="crm.close_case",
        outputs={"case_id": "str"},
    ),
    ActionSpec(
        "crm.close_case",
        "Close CRM case",
        "Compensation / resolution: closes a support case.",
        kind="integration",
        integration="crm",
        side_effect=True,
        default_max_attempts=10,
    ),
    # ---------------------------------------------------------------- KYC / compliance
    ActionSpec(
        "compliance.verify_registration",
        "Verify company registry",
        "Looks the company up in the official business registry.",
        kind="integration",
        integration="kyc",
        outputs={"found": "bool", "name_match": "bool", "registered_name": "str"},
    ),
    ActionSpec(
        "compliance.screen_sanctions",
        "Sanctions & PEP screening",
        "Screens company and director names against sanctions / PEP lists.",
        kind="integration",
        integration="kyc",
        outputs={"hits": "list", "screened": "int"},
    ),
    # ---------------------------------------------------------------- core banking
    ActionSpec(
        "core.open_account",
        "Open account",
        "Opens the customer's account in the core banking system (idempotent).",
        kind="integration",
        integration="core_banking",
        side_effect=True,
        compensation="core.close_account",
        outputs={"account_id": "str", "account_number": "str"},
    ),
    ActionSpec(
        "core.close_account",
        "Close account",
        "Compensation: closes an account opened by an aborted workflow.",
        kind="integration",
        integration="core_banking",
        side_effect=True,
        default_max_attempts=10,
    ),
    # ---------------------------------------------------------------- ERP
    ActionSpec(
        "erp.get_purchase_order",
        "Fetch purchase order",
        "Retrieves a purchase order from the ERP.",
        kind="integration",
        integration="erp",
        outputs={"found": "bool", "purchase_order": "object"},
    ),
    ActionSpec(
        "erp.post_invoice",
        "Post invoice to ERP",
        "Posts an approved invoice to accounts payable (idempotent).",
        kind="integration",
        integration="erp",
        side_effect=True,
        compensation="erp.void_invoice",
        outputs={"invoice_id": "str"},
    ),
    ActionSpec(
        "erp.void_invoice",
        "Void invoice",
        "Compensation: voids a posted invoice.",
        kind="integration",
        integration="erp",
        side_effect=True,
        default_max_attempts=10,
    ),
    # ---------------------------------------------------------------- notifications
    ActionSpec(
        "notify.send",
        "Send notification",
        "Sends an email / SMS / Slack notification (idempotent - never sent twice).",
        kind="integration",
        integration="notifications",
        side_effect=True,
        inputs={"channel": "email|sms|slack", "to": "str", "subject": "str", "body": "str"},
        outputs={"message_id": "str"},
    ),
    # ---------------------------------------------------------------- healthcare payer
    ActionSpec(
        "payer.check_eligibility",
        "Insurance eligibility check",
        "Real-time eligibility / coverage check against the insurance payer (read-only).",
        kind="integration",
        integration="payer",
        inputs={"provider": "str", "member_id": "str"},
        outputs={"eligible": "bool", "plan": "str", "copay": "number"},
    ),
]

ACTIONS: dict[str, ActionSpec] = {a.name: a for a in _ACTIONS}

INTEGRATION_ACTIONS: dict[str, list[str]] = {}
for _a in _ACTIONS:
    if _a.integration:
        INTEGRATION_ACTIONS.setdefault(_a.integration, []).append(_a.name)


def action_queue_map() -> dict[str, str]:
    return {name: spec.queue for name, spec in ACTIONS.items()}


def action_timeout_map() -> dict[str, int]:
    return {name: spec.default_timeout_s for name, spec in ACTIONS.items()}


def action_attempts_map() -> dict[str, int]:
    return {name: spec.default_max_attempts for name, spec in ACTIONS.items()}
