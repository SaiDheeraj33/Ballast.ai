"""Deterministic fallbacks used when no LLM is reachable (and as a baseline in tests).

They keep the platform fully functional on a laptop with no model downloaded; results are marked
``degraded`` which lowers confidence and routes borderline cases to a human.
"""

import re
from typing import Any

_FIELD_ALIASES: dict[str, list[str]] = {
    "company_name": ["company name", "name of company", "legal name", "entity name"],
    "registration_number": ["registration number", "company number", "registration no", "reg no", "cin", "ein"],
    "incorporation_date": ["date of incorporation", "incorporation date", "incorporated on", "date incorporated"],
    "registered_address": ["registered address", "registered office", "address"],
    "directors": ["directors", "director", "officers"],
    "business_activity": ["business activity", "nature of business", "principal activity", "activity"],
    "annual_revenue": ["annual revenue", "turnover", "revenue"],
    "vendor_name": ["vendor", "supplier", "from", "bill from", "seller"],
    "invoice_number": ["invoice number", "invoice no", "invoice #", "invoice"],
    "invoice_date": ["invoice date", "date"],
    "po_number": ["po number", "purchase order", "po #", "po"],
    "subtotal": ["subtotal", "sub total", "net amount"],
    "tax": ["tax", "vat", "gst"],
    "total": ["total due", "amount due", "total", "grand total"],
    "currency": ["currency"],
}


def _kv_lines(text: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][A-Za-z #./()]{1,40}?)\s*[:\-–]\s*(.+?)\s*$", line)
        if m:
            key = re.sub(r"\s*\(.*?\)", "", m.group(1)).strip().lower()
            pairs.setdefault(key, m.group(2).strip())
    return pairs


def _find(pairs: dict[str, str], field: str) -> str | None:
    for alias in _FIELD_ALIASES.get(field, []):
        if alias in pairs:
            return pairs[alias]
    for alias in _FIELD_ALIASES.get(field, []):
        for key, value in pairs.items():
            if key.startswith(alias):
                return value
    return None


def _currency(text: str) -> str | None:
    m = re.search(r"\b(GBP|USD|EUR|INR|SGD|AED)\b", text)
    if m:
        return m.group(1)
    for sym, code in (("£", "GBP"), ("$", "USD"), ("€", "EUR"), ("₹", "INR")):
        if sym in text:
            return code
    return None


def extract_business_registration(text: str) -> dict[str, Any]:
    pairs = _kv_lines(text)
    directors_raw = _find(pairs, "directors")
    return {
        "company_name": _find(pairs, "company_name"),
        "registration_number": _find(pairs, "registration_number"),
        "incorporation_date": _find(pairs, "incorporation_date"),
        "registered_address": _find(pairs, "registered_address"),
        "directors": [d.strip() for d in re.split(r"[,;]| and ", directors_raw or "") if d.strip()],
        "business_activity": _find(pairs, "business_activity"),
        "annual_revenue": _find(pairs, "annual_revenue"),
        "currency": _currency(_find(pairs, "annual_revenue") or "") or _currency(text),
    }


def extract_invoice(text: str) -> dict[str, Any]:
    pairs = _kv_lines(text)
    items = []
    for line in text.splitlines():
        m = re.match(r"^\s*[-*]?\s*(.+?)\s+(\d+(?:\.\d+)?)\s*[x×@]\s*([\d,]+(?:\.\d+)?)\s*=\s*([\d,]+(?:\.\d+)?)\s*$", line)
        if m:
            items.append(
                {
                    "description": m.group(1).strip(),
                    "quantity": float(m.group(2)),
                    "unit_price": float(m.group(3).replace(",", "")),
                    "amount": float(m.group(4).replace(",", "")),
                }
            )
    return {
        "vendor_name": _find(pairs, "vendor_name"),
        "invoice_number": _find(pairs, "invoice_number"),
        "invoice_date": _find(pairs, "invoice_date"),
        "po_number": _find(pairs, "po_number"),
        "currency": _find(pairs, "currency") or _currency(text),
        "subtotal": _find(pairs, "subtotal"),
        "tax": _find(pairs, "tax"),
        "total": _find(pairs, "total"),
        "line_items": items,
    }


EXTRACTORS = {"business_registration": extract_business_registration, "invoice": extract_invoice}


def assess_risk(context: dict[str, Any]) -> dict[str, Any]:
    concerns: list[str] = []
    sanctions = (context.get("sanctions") or {}).get("hits") or []
    registry = context.get("registry") or {}
    extraction = context.get("extraction") or {}
    if sanctions:
        concerns.append("Sanctions screening returned potential matches")
    if registry and not registry.get("found"):
        concerns.append("Company could not be located in the registry")
    elif registry and not registry.get("name_match"):
        concerns.append("Registry name does not match the application")
    if not extraction:
        concerns.append("No supporting document evidence")
    elif (extraction.get("_meta") or {}).get("injection_suspected"):
        concerns.append("Document contains text attempting to manipulate automated review")
    level = "high" if sanctions or len(concerns) >= 2 else "medium" if concerns else "low"
    rec = "reject" if sanctions else "review" if concerns else "approve"
    summary = (
        "No material concerns identified from registry, sanctions and document evidence."
        if not concerns
        else "Concerns: " + "; ".join(concerns) + "."
    )
    return {"risk_level": level, "recommendation": rec, "confidence": 0.55, "summary": summary, "concerns": concerns}


_LABEL_KEYWORDS = {
    "fraud": ["fraud", "unauthori", "stolen", "scam", "didn't make", "did not make", "phishing", "hacked"],
    "billing": ["invoice", "charge", "refund", "billing", "payment", "overcharged", "subscription"],
    "account_access": ["password", "login", "log in", "locked", "2fa", "reset", "access"],
    "technical": ["error", "bug", "crash", "not working", "api", "timeout", "500", "broken"],
    "feature_request": ["feature", "would be great", "suggest", "request", "could you add"],
}


def classify(text: str, labels: list[str]) -> dict[str, Any]:
    low = (text or "").lower()
    scores = {label: sum(low.count(k) for k in _LABEL_KEYWORDS.get(label, [])) for label in labels}
    best = max(scores, key=lambda k: scores[k]) if scores else "other"
    if not scores or scores[best] == 0:
        best = "other" if "other" in labels else labels[0]
    urgent = any(w in low for w in ("urgent", "asap", "immediately", "fraud", "stolen", "locked out"))
    priority = "urgent" if best == "fraud" else "high" if urgent else "medium" if best in ("billing", "technical") else "low"
    return {
        "label": best,
        "priority": priority,
        "confidence": 0.5 if scores.get(best) else 0.3,
        "rationale": f"Keyword match for '{best}'" if scores.get(best) else "No strong keyword signal",
    }


def draft_message(purpose: str, context: dict[str, Any]) -> dict[str, Any]:
    name = context.get("customer_name") or "there"
    if purpose == "post_call_follow_up":
        company = context.get("company") or "our team"
        body = (
            f"Hi {name},\n\nThank you for speaking with {context.get('agent_name', 'us')} from {company} today. "
            f"{context.get('next_step') or ''}\n\nIf anything changes, just reply to this email and a member of "
            f"our team will help.\n\nWarm regards,\n{company}"
        )
        return {"subject": f"Following up on your call with {company}"[:200], "body": body}
    case = context.get("case_id") or "your request"
    subject = f"Re: {context.get('subject') or 'Your request'} [{case}]"
    body = (
        f"Hi {name},\n\nThanks for contacting us. We've opened case {case} "
        f"({context.get('category', 'general')}, priority {context.get('priority', 'medium')}) and a specialist "
        "will follow up shortly.\n\nKind regards,\nCustomer Support"
    )
    return {"subject": subject[:200], "body": body}
