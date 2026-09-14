"""Deterministic business policy.

This is the heart of "controlled AI": the LLM produces *signals*, and auditable, versioned rules make the
*decision*. The AI can push an application towards human review (escalate) but can never on its own
lower a risk score or auto-approve something the rules would send to a human.
"""

import re
from difflib import SequenceMatcher
from typing import Any

_COMPANY_SUFFIXES = re.compile(
    r"\b(ltd|limited|llc|inc|incorporated|plc|gmbh|pvt|private|pte|corp|corporation|co|company|llp)\b\.?",
    re.IGNORECASE,
)


def normalize_name(value: str | None) -> str:
    if not value:
        return ""
    value = _COMPANY_SUFFIXES.sub(" ", value.lower())
    value = re.sub(r"[^a-z0-9 ]+", " ", value)
    return " ".join(value.split())


def name_similarity(a: str | None, b: str | None) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def normalize_identifier(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _reason(code: str, points: int, message: str, severity: str = "medium") -> dict[str, Any]:
    return {"code": code, "points": points, "message": message, "severity": severity}


def evaluate_onboarding_risk(
    application: dict[str, Any],
    extraction: dict[str, Any] | None,
    registry: dict[str, Any] | None,
    sanctions: dict[str, Any] | None,
    ai_assessment: dict[str, Any] | None,
    config: dict[str, Any],
) -> dict[str, Any]:
    reasons: list[dict[str, Any]] = []
    force_review = False
    hard_reject = False

    # --- Sanctions (hard stop) --------------------------------------------------------------------
    hits = (sanctions or {}).get("hits") or []
    if hits:
        names = ", ".join(sorted({h.get("name", "?") for h in hits}))
        reasons.append(_reason("SANCTIONS_HIT", 100, f"Sanctions / PEP match for: {names}", "critical"))
        hard_reject = True

    # --- Registry -------------------------------------------------------------------------------
    if registry is None:
        reasons.append(_reason("REGISTRY_UNAVAILABLE", 20, "Registry check result unavailable"))
    elif not registry.get("found"):
        reasons.append(_reason("REGISTRY_NOT_FOUND", 35, "Company not found in the official registry", "high"))
    else:
        if not registry.get("name_match"):
            reasons.append(
                _reason(
                    "REGISTRY_NAME_MISMATCH",
                    30,
                    f"Registered name '{registry.get('registered_name')}' differs from application",
                    "high",
                )
            )
        if (registry.get("status") or "active").lower() != "active":
            reasons.append(_reason("COMPANY_NOT_ACTIVE", 40, f"Registry status is {registry.get('status')}", "high"))

    # --- Jurisdiction / industry ------------------------------------------------------------------
    if application.get("country") in set(config.get("high_risk_countries", [])):
        reasons.append(_reason("HIGH_RISK_JURISDICTION", 30, f"High-risk jurisdiction {application['country']}", "high"))
    if application.get("industry") in set(config.get("high_risk_industries", [])):
        reasons.append(_reason("HIGH_RISK_INDUSTRY", 25, f"High-risk industry '{application['industry']}'"))

    # --- Document evidence (AI extraction) --------------------------------------------------------
    if not extraction:
        reasons.append(_reason("NO_DOCUMENT_EVIDENCE", 20, "No readable incorporation document was provided"))
    else:
        meta = extraction.get("_meta") or {}
        fields = extraction.get("fields") or {}
        if meta.get("injection_suspected"):
            force_review = True
            reasons.append(
                _reason(
                    "PROMPT_INJECTION_SUSPECTED",
                    40,
                    "Document contains instructions aimed at the AI system: " + ", ".join(meta.get("injection_flags", [])),
                    "critical",
                )
            )
        if meta.get("degraded"):
            reasons.append(_reason("AI_DEGRADED", 5, "AI model unavailable - deterministic fallback extractor used", "low"))
        confidence = float(extraction.get("confidence") or 0)
        if confidence < float(config.get("ai_min_confidence", 0.6)):
            reasons.append(_reason("LOW_EXTRACTION_CONFIDENCE", 15, f"Extraction confidence {confidence:.2f} is low"))
        ungrounded = [k for k, ok in (meta.get("grounding") or {}).items() if not ok]
        if ungrounded:
            reasons.append(
                _reason("UNGROUNDED_FIELDS", 10, "Extracted values not found in source: " + ", ".join(ungrounded))
            )

        doc_name = fields.get("company_name")
        if doc_name:
            sim = name_similarity(doc_name, application.get("company_name"))
            if sim < 0.85:
                reasons.append(
                    _reason(
                        "DOCUMENT_NAME_MISMATCH",
                        25,
                        f"Document names '{doc_name}' (similarity {sim:.2f})",
                        "high",
                    )
                )
        doc_reg = fields.get("registration_number")
        if doc_reg and normalize_identifier(doc_reg) != normalize_identifier(application.get("registration_number")):
            reasons.append(
                _reason("DOCUMENT_REGNO_MISMATCH", 30, f"Document registration number is '{doc_reg}'", "high")
            )
        declared, doc_rev = application.get("annual_revenue"), fields.get("annual_revenue")
        if declared and doc_rev:
            try:
                delta = abs(float(declared) - float(doc_rev)) / max(float(doc_rev), 1.0)
                if delta > 0.25:
                    reasons.append(
                        _reason("REVENUE_MISMATCH", 10, f"Declared revenue differs from document by {delta:.0%}", "low")
                    )
            except (TypeError, ValueError):
                pass

    # --- AI advisory signal (escalate only) -------------------------------------------------------
    ai = ai_assessment or {}
    if ai.get("risk_level") == "high":
        reasons.append(_reason("AI_HIGH_RISK", 15, "AI assessment rated the application high risk"))
    if ai.get("recommendation") in ("review", "reject"):
        force_review = force_review or ai.get("recommendation") == "reject"
    if ai and float(ai.get("confidence") or 0) < 0.5:
        reasons.append(_reason("AI_LOW_CONFIDENCE", 5, "AI assessment confidence is low", "low"))

    score = min(100, sum(r["points"] for r in reasons))
    reject_at = int(config.get("reject_at_or_above", 80))
    approve_below = int(config.get("auto_approve_below", 30))

    # Hard stops reject outright. A high score rejects too - unless something (e.g. suspected prompt
    # injection or an AI "reject" recommendation) means a human must look at it first.
    if hard_reject or (score >= reject_at and not force_review):
        decision = "reject"
    elif score >= approve_below or force_review:
        decision = "review"
    else:
        decision = "approve"

    ai_alignment = None
    if ai.get("recommendation"):
        ai_alignment = "agrees" if ai["recommendation"] == decision else "differs"

    return {
        "risk_score": score,
        "decision": decision,
        "reasons": sorted(reasons, key=lambda r: -r["points"]),
        "thresholds": {"auto_approve_below": approve_below, "reject_at_or_above": reject_at},
        "ai_alignment": ai_alignment,
        "policy_version": "onboarding-risk/1.2",
    }


def match_invoice(
    invoice: dict[str, Any],
    extraction: dict[str, Any] | None,
    purchase_order: dict[str, Any] | None,
    config: dict[str, Any],
) -> dict[str, Any]:
    reasons: list[str] = []
    tolerance = float(config.get("amount_tolerance_pct", 2.0))
    threshold = float(config.get("approval_threshold", 10000))
    amount = float(invoice.get("amount") or 0)
    po = (purchase_order or {}).get("purchase_order") if (purchase_order or {}).get("found") else None
    fields = (extraction or {}).get("fields") or {}

    status = "matched"
    variance_pct = None
    if not po:
        status = "mismatch"
        reasons.append("No matching purchase order found")
    else:
        po_amount = float(po.get("amount") or 0)
        variance_pct = round(abs(amount - po_amount) / max(po_amount, 0.01) * 100, 2)
        if variance_pct > tolerance:
            status = "mismatch"
            reasons.append(f"Invoice amount differs from PO by {variance_pct}% (tolerance {tolerance}%)")
        if (po.get("currency") or "").upper() != (invoice.get("currency") or "").upper():
            status = "mismatch"
            reasons.append(f"Currency {invoice.get('currency')} does not match PO currency {po.get('currency')}")
        if name_similarity(po.get("vendor_name"), invoice.get("vendor_name")) < 0.8:
            status = "mismatch"
            reasons.append(f"Vendor '{invoice.get('vendor_name')}' does not match PO vendor '{po.get('vendor_name')}'")

    doc_total = fields.get("total")
    if doc_total is not None:
        try:
            if abs(float(doc_total) - amount) > max(0.01, amount * 0.005):
                status = "mismatch"
                reasons.append(f"Document total {doc_total} differs from declared amount {amount}")
        except (TypeError, ValueError):
            pass
    if (extraction or {}).get("_meta", {}).get("injection_suspected"):
        status = "mismatch"
        reasons.append("Invoice document contains suspicious instructions to the AI")

    requires_approval = status != "matched" or amount >= threshold
    if amount >= threshold:
        reasons.append(f"Amount {amount:,.2f} is at or above the approval threshold {threshold:,.0f}")
    if not reasons:
        reasons.append("Invoice matches purchase order within tolerance")

    return {
        "status": status,
        "requires_approval": requires_approval,
        "variance_pct": variance_pct,
        "reasons": reasons,
        "policy_version": "invoice-match/1.0",
    }


_REG_PATTERNS = {
    "GB": r"^GB-?\d{8}$",
    "US": r"^US-?\d{2}-?\d{7}$",
    "IN": r"^IN-?[A-Z0-9]{8,21}$",
    "DE": r"^DE-?HRB\d{4,6}$",
    "SG": r"^SG-?\d{9}[A-Z]$",
    "AE": r"^AE-?\d{6,10}$",
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.IGNORECASE)
_DISPOSABLE = {"mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com"}


def validate_business(application: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    name = (application.get("company_name") or "").strip()
    if len(name) < 2:
        errors.append("Company name is required")
    elif not re.search(r"[A-Za-z]", name):
        errors.append("Company name must contain letters")

    country = application.get("country")
    reg = (application.get("registration_number") or "").strip().upper()
    pattern = _REG_PATTERNS.get(country or "")
    if pattern and not re.match(pattern, reg):
        errors.append(f"Registration number '{reg}' does not match the {country} format")
    elif not pattern:
        warnings.append(f"No registration format rule for country {country}; manual verification advised")

    email = application.get("contact_email") or ""
    if not _EMAIL.match(email):
        errors.append("Contact email is invalid")
    elif email.split("@")[-1].lower() in _DISPOSABLE:
        errors.append("Disposable email domains are not accepted")

    if not application.get("document_ids"):
        warnings.append("No supporting documents uploaded")
    if application.get("annual_revenue") in (None, ""):
        warnings.append("Annual revenue not declared")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "normalized": {"registration_number": reg, "company_name": " ".join(name.split())},
    }
