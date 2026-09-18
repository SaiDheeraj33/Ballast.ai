"""Sandbox "external systems": CRM, KYC registry & sanctions, core banking, ERP and notifications.

They behave like real third-party APIs: bearer-token auth, tenant partitioning, Idempotency-Key
support (stored responses are replayed), and fault injection controlled from the Chaos Lab:
  * failure_rate          - 503 before doing any work
  * commit_then_fail_rate - perform the write, THEN return 503 (the nasty "did it happen?" case)
  * timeout_rate          - hang beyond the client timeout
  * latency_ms / fail_next
"""

import asyncio
import hashlib
import json
import random
import secrets
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from ballast import chaos
from ballast.config import get_settings
from ballast.logs import configure_logging, get_logger
from ballast.policy import name_similarity, normalize_identifier
from ballast.redis_client import get_redis

configure_logging("mock-services")
log = get_logger("mock")
app = FastAPI(title="Ballast Sandbox - External Systems", version="1.0.0")

SERVICE_PREFIX = {"crm": "crm", "kyc": "kyc", "core": "core", "notify": "notify", "erp": "erp", "payer": "payer"}

REGISTRY: dict[str, dict[str, Any]] = {
    "GB48213977": {"name": "Northwind Analytics Ltd", "status": "active", "incorporated": "2019-03-14"},
    "GB09876543": {"name": "Blue Harbor Logistics Ltd", "status": "active", "incorporated": "2016-07-01"},
    "GB11223344": {"name": "Crescent Retail Group PLC", "status": "dissolved", "incorporated": "2008-11-20"},
    "US124567890": {"name": "Contoso Health Inc", "status": "active", "incorporated": "2015-02-02"},
    "INU72900KA2020PTC131234": {"name": "Sahyadri Software Private Limited", "status": "active", "incorporated": "2020-06-18"},
    "DEHRB123456": {"name": "Rheinwerk Maschinenbau GmbH", "status": "active", "incorporated": "2011-04-09"},
    "SG201912345K": {"name": "Lionsgate Payments Pte Ltd", "status": "active", "incorporated": "2019-09-30"},
    "GB55667788": {"name": "Obsidian Ventures Ltd", "status": "active", "incorporated": "2021-01-12"},
}

# Fictional watch-list entries for the sandbox.
SANCTIONS = [
    {"name": "Viktor Kessler", "list": "OFAC-SDN (sandbox)", "program": "CYBER2"},
    {"name": "Obsidian Ventures Ltd", "list": "UK-HMT (sandbox)", "program": "RUSSIA"},
    {"name": "Darius Vance", "list": "EU-CFSP (sandbox)", "program": "IRAN"},
    {"name": "Helena Marsh", "list": "PEP (sandbox)", "program": "Politically Exposed Person"},
]

PURCHASE_ORDERS = {
    "PO-1001": {"po_number": "PO-1001", "vendor_name": "Acme Office Supplies Ltd", "amount": 4250.00, "currency": "GBP",
                "status": "open", "description": "Office furniture Q4"},
    "PO-1002": {"po_number": "PO-1002", "vendor_name": "Contoso Cloud Services", "amount": 48000.00, "currency": "USD",
                "status": "open", "description": "Annual cloud commitment"},
    "PO-1003": {"po_number": "PO-1003", "vendor_name": "Fabrikam Logistics", "amount": 7800.00, "currency": "EUR",
                "status": "open", "description": "Freight forwarding November"},
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _key(tenant: str, collection: str) -> str:
    return f"mock:{tenant}:{collection}"


async def _save(tenant: str, collection: str, record: dict[str, Any]) -> dict[str, Any]:
    await get_redis().hset(_key(tenant, collection), record["id"], json.dumps(record))
    return record


async def _get(tenant: str, collection: str, record_id: str) -> dict[str, Any] | None:
    raw = await get_redis().hget(_key(tenant, collection), record_id)
    return json.loads(raw) if raw else None


async def _list(tenant: str, collection: str) -> list[dict[str, Any]]:
    raw = await get_redis().hgetall(_key(tenant, collection))
    return sorted((json.loads(v) for v in raw.values()), key=lambda r: r.get("created_at", ""), reverse=True)


# ------------------------------------------------------------------ middleware: auth + chaos + idempotency
@app.middleware("http")
async def gateway(request: Request, call_next):
    path = request.url.path
    if path in ("/health", "/docs", "/openapi.json"):
        return await call_next(request)
    auth = request.headers.get("authorization", "")
    if not secrets.compare_digest(auth, f"Bearer {get_settings().mock_api_key}"):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    tenant = request.headers.get("x-tenant-id")
    if not tenant and not path.startswith("/_admin"):
        return JSONResponse({"error": "X-Tenant-ID header required"}, status_code=400)

    service = path.strip("/").split("/")[0]
    if service in SERVICE_PREFIX:
        cfg = (await chaos.get_service_chaos()).get(service, {})
        if cfg.get("latency_ms"):
            await asyncio.sleep(min(float(cfg["latency_ms"]), 20000) / 1000)
        if random.random() < float(cfg.get("timeout_rate") or 0):
            await asyncio.sleep(25)
        if await chaos.decrement_fail_next(service) or random.random() < float(cfg.get("failure_rate") or 0):
            log.info("chaos.injected_failure", service=service, path=path)
            return JSONResponse({"error": "service_unavailable", "injected": True}, status_code=503)

    idem_key = request.headers.get("idempotency-key")
    redis_key = f"mock:idem:{tenant}:{service}:{idem_key}" if idem_key and request.method in ("POST", "PATCH") else None
    if redis_key:
        stored = await get_redis().get(redis_key)
        if stored:
            body = json.loads(stored)
            return JSONResponse(body["body"], status_code=body["status"], headers={"Idempotent-Replayed": "true"})

    response = await call_next(request)

    if redis_key and 200 <= response.status_code < 300:
        body_bytes = b"".join([chunk async for chunk in response.body_iterator])
        await get_redis().set(
            redis_key, json.dumps({"status": response.status_code, "body": json.loads(body_bytes or b"{}")}), ex=86400 * 7
        )
        cfg = (await chaos.get_service_chaos()).get(service, {})
        if random.random() < float(cfg.get("commit_then_fail_rate") or 0):
            log.info("chaos.commit_then_fail", service=service, path=path)
            return JSONResponse({"error": "gateway_timeout_after_commit", "injected": True}, status_code=503)
        return JSONResponse(json.loads(body_bytes or b"{}"), status_code=response.status_code)
    return response


@app.get("/health")
async def health():
    await get_redis().ping()
    return {"status": "ok", "services": list(SERVICE_PREFIX)}


# ------------------------------------------------------------------ CRM
@app.post("/crm/customers", status_code=201)
async def create_customer(payload: dict[str, Any], x_tenant_id: str = Header(...), idempotency_key: str | None = Header(None)):
    record = {
        "id": "CUS-" + secrets.token_hex(4).upper(),
        **{k: payload.get(k) for k in ("company_name", "registration_number", "country", "industry",
                                       "contact_name", "contact_email")},
        "status": payload.get("status", "lead"),
        "created_at": _now(),
        "idempotency_key": idempotency_key,
    }
    return await _save(x_tenant_id, "customers", record)


@app.patch("/crm/customers/{customer_id}")
async def update_customer(customer_id: str, payload: dict[str, Any], x_tenant_id: str = Header(...)):
    record = await _get(x_tenant_id, "customers", customer_id)
    if not record:
        raise HTTPException(404, "customer not found")
    record.update({k: v for k, v in payload.items() if v is not None}, updated_at=_now())
    return await _save(x_tenant_id, "customers", record)


@app.post("/crm/customers/{customer_id}/archive")
async def archive_customer(customer_id: str, payload: dict[str, Any], x_tenant_id: str = Header(...)):
    record = await _get(x_tenant_id, "customers", customer_id)
    if not record:
        raise HTTPException(404, "customer not found")
    record.update(status="archived", archived_reason=payload.get("reason"), updated_at=_now())
    return await _save(x_tenant_id, "customers", record)


@app.get("/crm/customers")
async def list_customers(x_tenant_id: str = Header(...)):
    return {"items": await _list(x_tenant_id, "customers")}


@app.post("/crm/cases", status_code=201)
async def create_case(payload: dict[str, Any], x_tenant_id: str = Header(...), idempotency_key: str | None = Header(None)):
    record = {
        "id": "CASE-" + secrets.token_hex(3).upper(),
        **{k: payload.get(k) for k in ("subject", "description", "customer_email", "category", "priority")},
        "status": "open",
        "created_at": _now(),
        "idempotency_key": idempotency_key,
    }
    return await _save(x_tenant_id, "cases", record)


@app.post("/crm/cases/{case_id}/close")
async def close_case(case_id: str, payload: dict[str, Any], x_tenant_id: str = Header(...)):
    record = await _get(x_tenant_id, "cases", case_id)
    if not record:
        raise HTTPException(404, "case not found")
    record.update(status="closed", resolution=payload.get("resolution"), updated_at=_now())
    return await _save(x_tenant_id, "cases", record)


@app.get("/crm/cases")
async def list_cases(x_tenant_id: str = Header(...)):
    return {"items": await _list(x_tenant_id, "cases")}


# ------------------------------------------------------------------ KYC
@app.post("/kyc/registry/verify")
async def verify_registry(payload: dict[str, Any]):
    reg = normalize_identifier(payload.get("registration_number"))
    entry = REGISTRY.get(reg)
    if not entry:
        return {"found": False, "registration_number": payload.get("registration_number"), "name_match": False,
                "source": "Companies Registry (sandbox)"}
    similarity = name_similarity(entry["name"], payload.get("company_name"))
    return {
        "found": True,
        "registration_number": payload.get("registration_number"),
        "registered_name": entry["name"],
        "status": entry["status"],
        "incorporation_date": entry["incorporated"],
        "name_match": similarity >= 0.85,
        "name_similarity": round(similarity, 3),
        "source": "Companies Registry (sandbox)",
    }


@app.post("/kyc/sanctions/screen")
async def screen(payload: dict[str, Any]):
    hits = []
    for name in payload.get("names") or []:
        for entry in SANCTIONS:
            score = max(
                SequenceMatcher(None, name.lower().strip(), entry["name"].lower()).ratio(),
                name_similarity(name, entry["name"]),
            )
            if score >= 0.88:
                hits.append({"name": name, "matched_entry": entry["name"], "score": round(score, 3),
                             "list": entry["list"], "program": entry["program"]})
    return {"screened": len(payload.get("names") or []), "hits": hits, "lists": ["OFAC-SDN", "UK-HMT", "EU-CFSP", "PEP"],
            "screened_at": _now()}


# ------------------------------------------------------------------ Core banking
@app.post("/core/accounts", status_code=201)
async def open_account(payload: dict[str, Any], x_tenant_id: str = Header(...), idempotency_key: str | None = Header(None)):
    record = {
        "id": "ACC-" + secrets.token_hex(4).upper(),
        "account_number": "".join(random.choice("0123456789") for _ in range(8)),
        "sort_code": "04-00-" + "".join(random.choice("0123456789") for _ in range(2)),
        "customer_id": payload.get("customer_id"),
        "company_name": payload.get("company_name"),
        "currency": payload.get("currency", "GBP"),
        "product": payload.get("product"),
        "status": "active",
        "created_at": _now(),
        "idempotency_key": idempotency_key,
    }
    return await _save(x_tenant_id, "accounts", record)


@app.post("/core/accounts/{account_id}/close")
async def close_account(account_id: str, payload: dict[str, Any], x_tenant_id: str = Header(...)):
    record = await _get(x_tenant_id, "accounts", account_id)
    if not record:
        raise HTTPException(404, "account not found")
    record.update(status="closed", closed_reason=payload.get("reason"), updated_at=_now())
    return await _save(x_tenant_id, "accounts", record)


@app.get("/core/accounts")
async def list_accounts(x_tenant_id: str = Header(...)):
    return {"items": await _list(x_tenant_id, "accounts")}


# ------------------------------------------------------------------ ERP
@app.get("/erp/purchase-orders/{po_number}")
async def get_po(po_number: str):
    po = PURCHASE_ORDERS.get(po_number.upper())
    if not po:
        raise HTTPException(404, "purchase order not found")
    return po


@app.post("/erp/invoices", status_code=201)
async def post_invoice(payload: dict[str, Any], x_tenant_id: str = Header(...), idempotency_key: str | None = Header(None)):
    record = {
        "id": "INV-" + secrets.token_hex(4).upper(),
        **{k: payload.get(k) for k in ("vendor_name", "invoice_number", "po_number", "amount", "currency")},
        "status": "posted",
        "created_at": _now(),
        "idempotency_key": idempotency_key,
    }
    return await _save(x_tenant_id, "invoices", record)


@app.post("/erp/invoices/{invoice_id}/void")
async def void_invoice(invoice_id: str, payload: dict[str, Any], x_tenant_id: str = Header(...)):
    record = await _get(x_tenant_id, "invoices", invoice_id)
    if not record:
        raise HTTPException(404, "invoice not found")
    record.update(status="void", void_reason=payload.get("reason"), updated_at=_now())
    return await _save(x_tenant_id, "invoices", record)


@app.get("/erp/invoices")
async def list_invoices(x_tenant_id: str = Header(...)):
    return {"items": await _list(x_tenant_id, "invoices")}


@app.get("/erp/purchase-orders")
async def list_pos():
    return {"items": list(PURCHASE_ORDERS.values())}


# ------------------------------------------------------------------ Notifications
@app.post("/notify/messages", status_code=201)
async def send_message(payload: dict[str, Any], x_tenant_id: str = Header(...), idempotency_key: str | None = Header(None)):
    record = {
        "id": "MSG-" + secrets.token_hex(4).upper(),
        **{k: payload.get(k) for k in ("channel", "to", "subject", "body", "template")},
        "status": "delivered",
        "created_at": _now(),
        "idempotency_key": idempotency_key,
    }
    return await _save(x_tenant_id, "messages", record)


@app.get("/notify/messages")
async def list_messages(x_tenant_id: str = Header(...)):
    return {"items": await _list(x_tenant_id, "messages")}


# ------------------------------------------------------------------ admin
# ------------------------------------------------------------------ Payer (insurance eligibility)
PAYER_PLANS = {
    "star_health": ("Star Comprehensive", 300),
    "hdfc_ergo": ("my:Optima Secure", 500),
    "icici_lombard": ("Complete Health Insurance", 400),
    "niva_bupa": ("ReAssure 2.0", 0),
    "care_health": ("Care Supreme", 250),
}


@app.post("/payer/eligibility")
async def check_eligibility(payload: dict[str, Any], x_tenant_id: str = Header(...)):
    """Deterministic sandbox payer: member IDs ending in 0 are inactive, unknown providers are out of network."""
    provider = str(payload.get("provider") or "").lower()
    member = "".join(ch for ch in str(payload.get("member_id") or "") if ch.isalnum()).upper()
    ref = "ELG-" + hashlib.sha256(f"{x_tenant_id}:{provider}:{member}".encode()).hexdigest()[:10].upper()
    if provider not in PAYER_PLANS:
        return {"eligible": False, "reason": "out_of_network", "reference": ref}
    if len(member) < 4:
        return {"eligible": False, "reason": "invalid_member_id", "reference": ref}
    if member.endswith("0"):
        return {"eligible": False, "reason": "policy_inactive", "reference": ref}
    plan, copay = PAYER_PLANS[provider]
    return {"eligible": True, "plan": plan, "copay": copay, "network": "in_network", "reference": ref,
            "checked_at": _now()}


@app.delete("/_admin/tenants/{tenant_id}")
async def reset_tenant(tenant_id: str):
    r = get_redis()
    keys = [k async for k in r.scan_iter(f"mock:{tenant_id}:*")] + [k async for k in r.scan_iter(f"mock:idem:{tenant_id}:*")]
    if keys:
        await r.delete(*keys)
    return {"deleted": len(keys)}
