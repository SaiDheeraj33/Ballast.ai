"""Business activities. Each one is small, idempotent and safe to retry.

Side-effecting calls send a stable ``Idempotency-Key`` (workflow_id:step_id) so that a retry after an
ambiguous failure (timeout, crash after commit) never creates a duplicate customer, account, invoice or
notification.
"""

import io
import uuid
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select
from temporalio import activity

from ballast import policy
from ballast.ai import service as ai
from ballast.ai.service import AITaskError
from ballast.db import get_sessionmaker
from ballast.models import Document
from ballast.storage import get_storage
from ballast.worker import integrations as http
from ballast.worker.activities.base import REGISTRY, fail, tracked

MAX_TEXT_CHARS = 20000


def _in(call: dict[str, Any]) -> dict[str, Any]:
    return call.get("input") or {}


async def _ai_heartbeat() -> None:
    activity.heartbeat()


# ------------------------------------------------------------------ deterministic validation / policy
@tracked("validation.validate_business")
async def validate_business(call: dict[str, Any]) -> dict[str, Any]:
    return policy.validate_business(_in(call).get("application") or {})


@tracked("policy.evaluate_onboarding_risk")
async def evaluate_onboarding_risk(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    return policy.evaluate_onboarding_risk(
        p.get("application") or {},
        p.get("extraction"),
        p.get("registry"),
        p.get("sanctions"),
        p.get("ai_assessment"),
        p.get("config") or {},
    )


@tracked("policy.match_invoice")
async def match_invoice(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    return policy.match_invoice(p.get("invoice") or {}, p.get("extraction"), p.get("purchase_order"), p.get("config") or {})


# ------------------------------------------------------------------ documents
@tracked("documents.extract_text")
async def extract_text(call: dict[str, Any]) -> dict[str, Any]:
    ids = _in(call).get("document_ids") or []
    if not ids:
        return {"text": "", "has_text": False, "documents": []}
    tenant_id = uuid.UUID(call["tenant_id"])
    async with get_sessionmaker()() as session:
        docs = (
            await session.execute(
                select(Document).where(Document.tenant_id == tenant_id, Document.id.in_([uuid.UUID(i) for i in ids]))
            )
        ).scalars().all()
    if len(docs) != len(set(ids)):
        raise fail("One or more documents are missing for this tenant", "TenantMismatch")

    storage = get_storage()
    parts, summary = [], []
    for doc in docs:
        raw = await storage.get(doc.storage_key)
        if doc.content_type == "application/pdf" or doc.filename.lower().endswith(".pdf"):
            try:
                reader = PdfReader(io.BytesIO(raw))
                text = "\n".join(page.extract_text() or "" for page in reader.pages[:30])
            except Exception as exc:  # noqa: BLE001
                raise fail(f"Unreadable PDF '{doc.filename}': {exc}", "ValidationFailed") from exc
        elif doc.content_type.startswith("text/") or doc.filename.lower().endswith((".txt", ".md", ".csv")):
            text = raw.decode("utf-8", errors="replace")
        else:
            text = ""
        summary.append({"id": str(doc.id), "filename": doc.filename, "chars": len(text), "sha256": doc.sha256})
        if text.strip():
            parts.append(f"--- {doc.filename} ---\n{text.strip()}")
    joined = "\n\n".join(parts)
    return {
        "text": joined[:MAX_TEXT_CHARS],
        "has_text": bool(joined.strip()),
        "truncated": len(joined) > MAX_TEXT_CHARS,
        "documents": summary,
    }


# ------------------------------------------------------------------ AI (advisory, guarded)
def _ai_error(exc: AITaskError):
    return fail(str(exc), "AITaskFailed", retryable=True)


@tracked("ai.extract_fields", heartbeat=True)
async def ai_extract_fields(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    try:
        return await ai.extract_fields(p.get("schema", ""), p.get("text") or "", heartbeat=_ai_heartbeat)
    except AITaskError as exc:
        raise _ai_error(exc) from exc


@tracked("ai.assess_risk", heartbeat=True)
async def ai_assess_risk(call: dict[str, Any]) -> dict[str, Any]:
    try:
        return await ai.assess_risk(_in(call).get("context") or {}, heartbeat=_ai_heartbeat)
    except AITaskError as exc:
        raise _ai_error(exc) from exc


@tracked("ai.classify", heartbeat=True)
async def ai_classify(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    labels = p.get("labels") or ["other"]
    try:
        return await ai.classify(p.get("text") or "", labels, heartbeat=_ai_heartbeat)
    except AITaskError as exc:
        raise _ai_error(exc) from exc


@tracked("ai.draft_message", heartbeat=True)
async def ai_draft_message(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    try:
        return await ai.draft_message(p.get("purpose") or "message", p.get("context") or {}, heartbeat=_ai_heartbeat)
    except AITaskError as exc:
        raise _ai_error(exc) from exc


# ------------------------------------------------------------------ CRM
@tracked("crm.upsert_customer")
async def crm_upsert_customer(call: dict[str, Any]) -> dict[str, Any]:
    data = await http.call(call, "crm", "POST", "/crm/customers", json=_in(call), idempotent=True)
    return {"customer_id": data["id"], "status": data.get("status"), "replayed": bool(data.get("_idempotent_replay"))}


@tracked("crm.update_customer_status")
async def crm_update_customer_status(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("customer_id"):
        raise fail("customer_id is required", "ValidationFailed")
    data = await http.call(
        call, "crm", "PATCH", f"/crm/customers/{p['customer_id']}",
        json={"status": p.get("status"), "account_id": p.get("account_id")}, idempotent=True,
    )
    return {"customer_id": data["id"], "status": data["status"]}


@tracked("crm.archive_customer")
async def crm_archive_customer(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("customer_id"):
        return {"skipped": True, "reason": "no customer to archive"}
    data = await http.call(
        call, "crm", "POST", f"/crm/customers/{p['customer_id']}/archive",
        json={"reason": p.get("reason")}, idempotent=True, allow_404=True,
    )
    return {"customer_id": p["customer_id"], "status": data.get("status", "archived")}


@tracked("crm.create_case")
async def crm_create_case(call: dict[str, Any]) -> dict[str, Any]:
    data = await http.call(call, "crm", "POST", "/crm/cases", json=_in(call), idempotent=True)
    return {"case_id": data["id"], "status": data.get("status")}


@tracked("crm.close_case")
async def crm_close_case(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("case_id"):
        return {"skipped": True}
    data = await http.call(
        call, "crm", "POST", f"/crm/cases/{p['case_id']}/close",
        json={"resolution": p.get("resolution")}, idempotent=True, allow_404=True,
    )
    return {"case_id": p["case_id"], "status": data.get("status", "closed")}


# ------------------------------------------------------------------ KYC
@tracked("compliance.verify_registration")
async def verify_registration(call: dict[str, Any]) -> dict[str, Any]:
    return await http.call(call, "kyc", "POST", "/kyc/registry/verify", json=_in(call))


@tracked("compliance.screen_sanctions")
async def screen_sanctions(call: dict[str, Any]) -> dict[str, Any]:
    names = [n for n in (_in(call).get("names") or []) if n]
    return await http.call(call, "kyc", "POST", "/kyc/sanctions/screen", json={"names": names})


@tracked("payer.check_eligibility")
async def check_eligibility(call: dict[str, Any]) -> dict[str, Any]:
    return await http.call(call, "payer", "POST", "/payer/eligibility", json=_in(call))


# ------------------------------------------------------------------ core banking
@tracked("core.open_account")
async def open_account(call: dict[str, Any]) -> dict[str, Any]:
    data = await http.call(call, "core_banking", "POST", "/core/accounts", json=_in(call), idempotent=True)
    return {"account_id": data["id"], "account_number": data["account_number"], "status": data["status"]}


@tracked("core.close_account")
async def close_account(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("account_id"):
        return {"skipped": True}
    data = await http.call(
        call, "core_banking", "POST", f"/core/accounts/{p['account_id']}/close",
        json={"reason": p.get("reason")}, idempotent=True, allow_404=True,
    )
    return {"account_id": p["account_id"], "status": data.get("status", "closed")}


# ------------------------------------------------------------------ ERP
@tracked("erp.get_purchase_order")
async def get_purchase_order(call: dict[str, Any]) -> dict[str, Any]:
    po = _in(call).get("po_number")
    if not po:
        return {"found": False, "purchase_order": None}
    data = await http.call(call, "erp", "GET", f"/erp/purchase-orders/{po}", allow_404=True)
    if data.get("_not_found"):
        return {"found": False, "purchase_order": None}
    return {"found": True, "purchase_order": data}


@tracked("erp.post_invoice")
async def post_invoice(call: dict[str, Any]) -> dict[str, Any]:
    data = await http.call(call, "erp", "POST", "/erp/invoices", json=_in(call), idempotent=True)
    return {"invoice_id": data["id"], "status": data["status"]}


@tracked("erp.void_invoice")
async def void_invoice(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("invoice_id"):
        return {"skipped": True}
    data = await http.call(
        call, "erp", "POST", f"/erp/invoices/{p['invoice_id']}/void",
        json={"reason": p.get("reason")}, idempotent=True, allow_404=True,
    )
    return {"invoice_id": p["invoice_id"], "status": data.get("status", "void")}


# ------------------------------------------------------------------ notifications
@tracked("notify.send")
async def notify_send(call: dict[str, Any]) -> dict[str, Any]:
    p = _in(call)
    if not p.get("to"):
        raise fail("Notification recipient is required", "ValidationFailed")
    data = await http.call(call, "notifications", "POST", "/notify/messages", json=p, idempotent=True)
    return {"message_id": data["id"], "channel": data.get("channel"), "replayed": bool(data.get("_idempotent_replay"))}


AI_ACTIONS = {"ai.extract_fields", "ai.assess_risk", "ai.classify", "ai.draft_message"}


def main_queue_activities() -> list[Any]:
    return [fn for name, fn in REGISTRY.items() if name not in AI_ACTIONS]


def ai_queue_activities() -> list[Any]:
    return [fn for name, fn in REGISTRY.items() if name in AI_ACTIONS]
