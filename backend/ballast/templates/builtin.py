"""Built-in workflow templates seeded for every tenant.

All three run on the same generic durable interpreter (``TemplateWorkflow``) - proving the platform
is a reusable orchestration engine rather than a hard-coded onboarding script.
"""

from typing import Any

ONBOARDING: dict[str, Any] = {
    "schema_version": 1,
    "business_key": "=input.company_name",
    "input_schema": {
        "type": "object",
        "required": ["company_name", "registration_number", "country", "contact_name", "contact_email"],
        "properties": {
            "company_name": {"type": "string", "title": "Company name", "minLength": 2, "maxLength": 200},
            "registration_number": {"type": "string", "title": "Registration number", "minLength": 4},
            "country": {
                "type": "string",
                "title": "Country of incorporation",
                "enum": ["GB", "US", "IN", "DE", "SG", "AE", "RU", "IR"],
            },
            "industry": {
                "type": "string",
                "title": "Industry",
                "enum": ["software", "retail", "manufacturing", "financial_services", "healthcare", "logistics",
                         "crypto", "gambling"],
            },
            "annual_revenue": {"type": "number", "title": "Declared annual revenue", "minimum": 0},
            "currency": {"type": "string", "title": "Account currency", "enum": ["GBP", "USD", "EUR", "INR", "SGD"]},
            "contact_name": {"type": "string", "title": "Contact name", "minLength": 2},
            "contact_email": {"type": "string", "title": "Contact email", "format": "email"},
            "directors": {"type": "array", "title": "Directors", "items": {"type": "string"}, "maxItems": 20},
            "document_ids": {"type": "array", "title": "Documents", "items": {"type": "string"}, "maxItems": 10},
        },
    },
    "config": {
        "auto_approve_below": 30,
        "reject_at_or_above": 80,
        "approval_timeout_s": 86400,
        "high_risk_countries": ["RU", "IR", "KP", "SY"],
        "high_risk_industries": ["crypto", "gambling"],
        "ai_min_confidence": 0.6,
        "default_currency": "GBP",
    },
    "steps": [
        {
            "id": "validate",
            "name": "Validate application",
            "type": "activity",
            "action": "validation.validate_business",
            "input": {"application": "=input"},
        },
        {
            "id": "validation_gate",
            "name": "Application valid?",
            "type": "gate",
            "condition": "steps.validate.output.valid",
            "on_fail": "reject",
            "reason": "Application failed validation",
        },
        {
            "id": "crm_customer",
            "name": "Create CRM customer",
            "type": "activity",
            "action": "crm.upsert_customer",
            "input": {
                "company_name": "=input.company_name",
                "registration_number": "=input.registration_number",
                "country": "=input.country",
                "industry": "=input.industry",
                "contact_name": "=input.contact_name",
                "contact_email": "=input.contact_email",
                "status": "onboarding",
            },
            "compensate": "crm.archive_customer",
            "compensate_input": {
                "customer_id": "=steps.crm_customer.output.customer_id",
                "reason": "Onboarding did not complete",
            },
        },
        {
            "id": "read_documents",
            "name": "Read uploaded documents",
            "type": "activity",
            "action": "documents.extract_text",
            "input": {"document_ids": "=input.document_ids or []"},
        },
        {
            "id": "ai_extract",
            "name": "AI document extraction",
            "type": "activity",
            "action": "ai.extract_fields",
            "when": "steps.read_documents.output.has_text",
            "input": {"schema": "business_registration", "text": "=steps.read_documents.output.text"},
        },
        {
            "id": "registry_check",
            "name": "Company registry lookup",
            "type": "activity",
            "action": "compliance.verify_registration",
            "input": {
                "registration_number": "=input.registration_number",
                "country": "=input.country",
                "company_name": "=input.company_name",
            },
        },
        {
            "id": "sanctions_screen",
            "name": "Sanctions & PEP screening",
            "type": "activity",
            "action": "compliance.screen_sanctions",
            "input": {"names": "=[input.company_name] + (input.directors or [])"},
        },
        {
            "id": "ai_risk",
            "name": "AI risk assessment",
            "type": "activity",
            "action": "ai.assess_risk",
            "input": {
                "context": {
                    "application": "=input",
                    "extraction": "=steps.ai_extract.output",
                    "registry": "=steps.registry_check.output",
                    "sanctions": "=steps.sanctions_screen.output",
                }
            },
        },
        {
            "id": "risk_policy",
            "name": "Risk policy decision",
            "type": "activity",
            "action": "policy.evaluate_onboarding_risk",
            "input": {
                "application": "=input",
                "extraction": "=steps.ai_extract.output",
                "registry": "=steps.registry_check.output",
                "sanctions": "=steps.sanctions_screen.output",
                "ai_assessment": "=steps.ai_risk.output",
                "config": "=config",
            },
        },
        {
            "id": "hard_stop_gate",
            "name": "Hard-stop rules",
            "type": "gate",
            "condition": "steps.risk_policy.output.decision != 'reject'",
            "on_fail": "reject",
            "reason": "Automatically rejected by risk policy",
        },
        {
            "id": "compliance_review",
            "name": "Compliance review",
            "type": "approval",
            "when": "steps.risk_policy.output.decision == 'review'",
            "approval": {
                "title": "='Onboarding review: ' + input.company_name",
                "summary": "=default(steps.ai_risk.output.summary, 'Risk policy requires manual review')",
                "required_role": "reviewer",
                "timeout_s": "=config.approval_timeout_s",
                "on_timeout": "reject",
                "context": {
                    "risk_score": "=steps.risk_policy.output.risk_score",
                    "reasons": "=steps.risk_policy.output.reasons",
                    "ai_assessment": "=steps.ai_risk.output",
                    "extraction": "=steps.ai_extract.output",
                    "registry": "=steps.registry_check.output",
                    "sanctions": "=steps.sanctions_screen.output",
                    "application": "=input",
                },
            },
        },
        {
            "id": "open_account",
            "name": "Open business account",
            "type": "activity",
            "action": "core.open_account",
            "input": {
                "customer_id": "=steps.crm_customer.output.customer_id",
                "company_name": "=input.company_name",
                "currency": "=input.currency or config.default_currency",
                "product": "business_current",
            },
            "compensate": "core.close_account",
            "compensate_input": {
                "account_id": "=steps.open_account.output.account_id",
                "reason": "Onboarding did not complete",
            },
        },
        {
            "id": "crm_activate",
            "name": "Activate CRM customer",
            "type": "activity",
            "action": "crm.update_customer_status",
            "input": {
                "customer_id": "=steps.crm_customer.output.customer_id",
                "status": "active",
                "account_id": "=steps.open_account.output.account_id",
            },
        },
        {
            "id": "welcome_email",
            "name": "Send welcome email",
            "type": "activity",
            "action": "notify.send",
            "input": {
                "channel": "email",
                "to": "=input.contact_email",
                "template": "onboarding_welcome",
                "subject": "='Welcome aboard, ' + input.company_name",
                "body": "='Hi ' + input.contact_name + ', your business account ' + "
                "str(steps.open_account.output.account_number) + ' is now active.'",
            },
        },
    ],
    "output": {
        "customer_id": "=steps.crm_customer.output.customer_id",
        "account_id": "=steps.open_account.output.account_id",
        "account_number": "=steps.open_account.output.account_number",
        "risk_score": "=steps.risk_policy.output.risk_score",
        "decision": "=steps.compliance_review.output.decision or steps.risk_policy.output.decision",
    },
}

INVOICE: dict[str, Any] = {
    "schema_version": 1,
    "business_key": "=input.vendor_name + ' / ' + input.invoice_number",
    "input_schema": {
        "type": "object",
        "required": ["vendor_name", "invoice_number", "amount", "currency"],
        "properties": {
            "vendor_name": {"type": "string", "title": "Vendor", "minLength": 2},
            "invoice_number": {"type": "string", "title": "Invoice number", "minLength": 2},
            "po_number": {"type": "string", "title": "Purchase order number"},
            "amount": {"type": "number", "title": "Invoice total", "exclusiveMinimum": 0},
            "currency": {"type": "string", "title": "Currency", "enum": ["GBP", "USD", "EUR", "INR"]},
            "requester_email": {"type": "string", "title": "Requester email", "format": "email"},
            "document_ids": {"type": "array", "title": "Documents", "items": {"type": "string"}, "maxItems": 5},
        },
    },
    "config": {
        "amount_tolerance_pct": 2.0,
        "approval_threshold": 10000,
        "approval_timeout_s": 172800,
        "ap_channel": "#accounts-payable",
    },
    "steps": [
        {
            "id": "read_documents",
            "name": "Read invoice document",
            "type": "activity",
            "action": "documents.extract_text",
            "input": {"document_ids": "=input.document_ids or []"},
        },
        {
            "id": "ai_extract",
            "name": "AI invoice extraction",
            "type": "activity",
            "action": "ai.extract_fields",
            "when": "steps.read_documents.output.has_text",
            "input": {"schema": "invoice", "text": "=steps.read_documents.output.text"},
        },
        {
            "id": "fetch_po",
            "name": "Fetch purchase order",
            "type": "activity",
            "action": "erp.get_purchase_order",
            "input": {"po_number": "=input.po_number or steps.ai_extract.output.fields.po_number"},
        },
        {
            "id": "three_way_match",
            "name": "Three-way match",
            "type": "activity",
            "action": "policy.match_invoice",
            "input": {
                "invoice": "=input",
                "extraction": "=steps.ai_extract.output",
                "purchase_order": "=steps.fetch_po.output",
                "config": "=config",
            },
        },
        {
            "id": "finance_approval",
            "name": "Finance approval",
            "type": "approval",
            "when": "steps.three_way_match.output.requires_approval",
            "approval": {
                "title": "='Invoice approval: ' + input.vendor_name + ' ' + str(input.amount) + ' ' + input.currency",
                "summary": "=join(steps.three_way_match.output.reasons, '; ')",
                "required_role": "reviewer",
                "timeout_s": "=config.approval_timeout_s",
                "on_timeout": "reject",
                "context": {
                    "match": "=steps.three_way_match.output",
                    "purchase_order": "=steps.fetch_po.output",
                    "extraction": "=steps.ai_extract.output",
                    "invoice": "=input",
                },
            },
        },
        {
            "id": "post_invoice",
            "name": "Post to accounts payable",
            "type": "activity",
            "action": "erp.post_invoice",
            "input": {
                "vendor_name": "=input.vendor_name",
                "invoice_number": "=input.invoice_number",
                "po_number": "=steps.fetch_po.output.purchase_order.po_number",
                "amount": "=input.amount",
                "currency": "=input.currency",
            },
            "compensate": "erp.void_invoice",
            "compensate_input": {"invoice_id": "=steps.post_invoice.output.invoice_id", "reason": "Workflow aborted"},
        },
        {
            "id": "notify_ap",
            "name": "Notify accounts payable",
            "type": "activity",
            "action": "notify.send",
            "input": {
                "channel": "slack",
                "to": "=config.ap_channel",
                "template": "invoice_posted",
                "subject": "='Invoice posted: ' + input.invoice_number",
                "body": "='Invoice ' + input.invoice_number + ' from ' + input.vendor_name + ' for ' + "
                "str(input.amount) + ' ' + input.currency + ' was posted as ' + "
                "str(steps.post_invoice.output.invoice_id)",
            },
        },
    ],
    "output": {
        "invoice_id": "=steps.post_invoice.output.invoice_id",
        "match_status": "=steps.three_way_match.output.status",
        "approved_by": "=steps.finance_approval.output.decided_by",
    },
}

TRIAGE: dict[str, Any] = {
    "schema_version": 1,
    "business_key": "=input.subject",
    "input_schema": {
        "type": "object",
        "required": ["customer_email", "customer_name", "subject", "body"],
        "properties": {
            "customer_name": {"type": "string", "title": "Customer name", "minLength": 2},
            "customer_email": {"type": "string", "title": "Customer email", "format": "email"},
            "subject": {"type": "string", "title": "Subject", "minLength": 3, "maxLength": 200},
            "body": {"type": "string", "title": "Message", "minLength": 5, "maxLength": 5000},
        },
    },
    "config": {
        "labels": ["billing", "technical", "account_access", "fraud", "feature_request", "other"],
        "escalate_labels": ["fraud"],
    },
    "steps": [
        {
            "id": "classify",
            "name": "AI ticket classification",
            "type": "activity",
            "action": "ai.classify",
            "input": {"text": "='Subject: ' + input.subject + '\\n\\n' + input.body", "labels": "=config.labels"},
        },
        {
            "id": "create_case",
            "name": "Open CRM case",
            "type": "activity",
            "action": "crm.create_case",
            "input": {
                "subject": "=input.subject",
                "description": "=input.body",
                "customer_email": "=input.customer_email",
                "category": "=steps.classify.output.label",
                "priority": "=steps.classify.output.priority",
            },
            "compensate": "crm.close_case",
            "compensate_input": {"case_id": "=steps.create_case.output.case_id", "resolution": "escalation_rejected"},
        },
        {
            "id": "fraud_escalation",
            "name": "Fraud team escalation",
            "type": "approval",
            "when": "steps.classify.output.label in config.escalate_labels",
            "approval": {
                "title": "='Fraud escalation: ' + input.subject",
                "summary": "=steps.classify.output.rationale",
                "required_role": "reviewer",
                "timeout_s": 14400,
                "on_timeout": "reject",
                "context": {"classification": "=steps.classify.output", "ticket": "=input"},
            },
        },
        {
            "id": "draft_reply",
            "name": "AI draft reply",
            "type": "activity",
            "action": "ai.draft_message",
            "input": {
                "purpose": "support_reply",
                "context": {
                    "customer_name": "=input.customer_name",
                    "subject": "=input.subject",
                    "message": "=input.body",
                    "category": "=steps.classify.output.label",
                    "priority": "=steps.classify.output.priority",
                    "case_id": "=steps.create_case.output.case_id",
                },
            },
        },
        {
            "id": "send_reply",
            "name": "Send reply to customer",
            "type": "activity",
            "action": "notify.send",
            "input": {
                "channel": "email",
                "to": "=input.customer_email",
                "template": "support_reply",
                "subject": "=steps.draft_reply.output.subject",
                "body": "=steps.draft_reply.output.body",
            },
        },
    ],
    "output": {
        "case_id": "=steps.create_case.output.case_id",
        "category": "=steps.classify.output.label",
        "priority": "=steps.classify.output.priority",
        "reply_subject": "=steps.draft_reply.output.subject",
    },
}

FOLLOW_UP: dict[str, Any] = {
    "schema_version": 1,
    "business_key": "=input.customer_name + ' - ' + input.disposition",
    "input_schema": {
        "type": "object",
        "required": ["customer_name", "customer_email", "agent_name", "company", "disposition", "summary",
                     "sentiment", "next_step", "conversation_id"],
        "properties": {
            "customer_name": {"type": "string", "title": "Customer name", "minLength": 1},
            "customer_email": {"type": "string", "title": "Customer email", "format": "email"},
            "agent_name": {"type": "string", "title": "AI agent"},
            "company": {"type": "string", "title": "Company"},
            "disposition": {"type": "string", "title": "Call disposition"},
            "summary": {"type": "string", "title": "Call summary", "maxLength": 2000},
            "sentiment": {"type": "string", "title": "Sentiment", "enum": ["positive", "neutral", "negative"]},
            "next_step": {"type": "string", "title": "Next step"},
            "conversation_id": {"type": "string", "title": "Conversation id"},
        },
    },
    "config": {"case_dispositions": ["transferred", "callback_requested"]},
    "steps": [
        {
            "id": "draft",
            "name": "AI drafts follow-up email",
            "type": "activity",
            "action": "ai.draft_message",
            "input": {
                "purpose": "post_call_follow_up",
                "context": {
                    "customer_name": "=input.customer_name",
                    "agent_name": "=input.agent_name",
                    "company": "=input.company",
                    "disposition": "=input.disposition",
                    "call_summary": "=input.summary",
                    "next_step": "=input.next_step",
                },
            },
        },
        {
            "id": "review",
            "name": "Human review (unhappy customer)",
            "type": "approval",
            "when": "input.sentiment == 'negative'",
            "approval": {
                "title": "='Review follow-up to ' + input.customer_name",
                "summary": "=input.summary",
                "required_role": "reviewer",
                "timeout_s": 86400,
                "on_timeout": "reject",
                "context": {"draft": "=steps.draft.output", "call": "=input"},
            },
        },
        {
            "id": "send",
            "name": "Send follow-up email",
            "type": "activity",
            "action": "notify.send",
            "input": {
                "channel": "email",
                "to": "=input.customer_email",
                "template": "post_call_follow_up",
                "subject": "=steps.draft.output.subject",
                "body": "=steps.draft.output.body",
            },
        },
        {
            "id": "human_task",
            "name": "Open CRM task for a human",
            "type": "activity",
            "action": "crm.create_case",
            "when": "input.disposition in config.case_dispositions",
            "input": {
                "subject": "='Follow up: ' + input.customer_name + ' (' + input.disposition + ')'",
                "description": "=input.summary",
                "customer_email": "=input.customer_email",
                "category": "agent_handoff",
                "priority": "high",
            },
        },
    ],
    "output": {
        "message_id": "=steps.send.output.message_id",
        "subject": "=steps.draft.output.subject",
    },
}

BUILTIN_TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "business-onboarding",
        "name": "Business Customer Onboarding",
        "category": "onboarding",
        "description": "KYB onboarding for a business customer: validation, CRM record, AI document extraction, "
        "registry + sanctions checks, AI-assisted risk policy, human compliance review, account opening and "
        "notifications - with saga compensation on rejection.",
        "definition": ONBOARDING,
    },
    {
        "key": "invoice-approval",
        "name": "Invoice Processing & Approval",
        "category": "finance",
        "description": "AI extracts invoice fields, a three-way match against the ERP purchase order decides whether "
        "finance approval is needed, then the invoice is posted to accounts payable.",
        "definition": INVOICE,
    },
    {
        "key": "support-triage",
        "name": "Support Ticket Triage",
        "category": "support",
        "description": "AI classifies an inbound ticket, a CRM case is opened, fraud is escalated to a human, and "
        "an AI-drafted reply is sent to the customer.",
        "definition": TRIAGE,
    },
    {
        "key": "post-call-follow-up",
        "name": "Post-call Follow-up",
        "category": "conversations",
        "description": "Started automatically by AI agents after a call: AI drafts a personalised follow-up, a "
        "human reviews it if the customer was unhappy, the email is sent and a CRM task is opened when a human "
        "needs to act.",
        "definition": FOLLOW_UP,
    },
]
