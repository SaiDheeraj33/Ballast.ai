"""Idempotent demo seed: two isolated tenants, role-based users, templates and integrations."""

import asyncio
import hashlib

from sqlalchemy import select

from ballast.agents.demo_data import DEMO_CONTACTS, GLOBEX_CONTACTS, KNOWLEDGE_DOCS
from ballast.agents.knowledge import chunk_document
from ballast.agents.spec import AGENT_PRESETS, AgentConfig
from ballast.audit import write_audit
from ballast.config import get_settings
from ballast.db import get_sessionmaker
from ballast.logs import configure_logging, get_logger
from ballast.models import (
    Agent,
    Contact,
    Integration,
    KnowledgeChunk,
    KnowledgeDoc,
    Membership,
    TemplateVersion,
    Tenant,
    User,
    WorkflowTemplate,
)
from ballast.permissions import Role
from ballast.security import encrypt_json, hash_password
from ballast.templates.builtin import BUILTIN_TEMPLATES
from ballast.templates.catalog import INTEGRATION_ACTIONS
from ballast.templates.definition import validate_definition

log = get_logger("seed")

TENANTS = [
    {"slug": "acme", "name": "Acme Fintech", "plan": "enterprise"},
    {"slug": "globex", "name": "Globex Bank", "plan": "growth"},
]

USERS = [
    ("admin@acme.test", "Ava Admin", [("acme", Role.ADMIN)]),
    ("ops@acme.test", "Oscar Operator", [("acme", Role.OPERATOR)]),
    ("reviewer@acme.test", "Riya Reviewer", [("acme", Role.REVIEWER)]),
    ("dev@acme.test", "Dev Developer", [("acme", Role.DEVELOPER)]),
    ("viewer@acme.test", "Vic Viewer", [("acme", Role.VIEWER)]),
    ("admin@globex.test", "Gina Globex", [("globex", Role.ADMIN)]),
    ("reviewer@globex.test", "Greg Reviewer", [("globex", Role.REVIEWER)]),
    ("consultant@demo.test", "Casey Consultant", [("acme", Role.VIEWER), ("globex", Role.OPERATOR)]),
]

INTEGRATIONS = [
    ("crm", "Salesforce-compatible CRM (sandbox)", "crm"),
    ("kyc", "KYC Registry & Sanctions (sandbox)", "kyc"),
    ("core_banking", "Core Banking Ledger (sandbox)", "core_banking"),
    ("erp", "ERP / Accounts Payable (sandbox)", "erp"),
    ("notifications", "Notification Gateway (sandbox)", "notifications"),
    ("payer", "Insurance Payer - Eligibility (sandbox)", "payer"),
]


async def seed_agents(db, tenant: Tenant, contacts: list[dict]) -> None:
    for preset in AGENT_PRESETS:
        agent = (await db.execute(select(Agent).where(
            Agent.tenant_id == tenant.id, Agent.key == preset["key"]))).scalar_one_or_none()
        if agent is None:
            config = AgentConfig.model_validate(preset["config"]).model_dump()
            agent = Agent(tenant_id=tenant.id, key=preset["key"], name=preset["name"], persona=preset["persona"],
                          use_case=preset["use_case"], description=preset["description"],
                          language=preset["language"], status="active", version=1, config=config)
            db.add(agent)
            await db.flush()
            for title, content in KNOWLEDGE_DOCS.get(preset["key"], []):
                chunks = chunk_document(content)
                doc = KnowledgeDoc(tenant_id=tenant.id, agent_id=agent.id, title=title, content=content,
                                   sha256=hashlib.sha256(content.encode()).hexdigest(), chunk_count=len(chunks))
                db.add(doc)
                await db.flush()
                for i, (heading, text) in enumerate(chunks):
                    db.add(KnowledgeChunk(tenant_id=tenant.id, doc_id=doc.id, position=i, heading=heading,
                                          text=text))
    for c in contacts:
        exists = (await db.execute(select(Contact.id).where(
            Contact.tenant_id == tenant.id, Contact.phone == c["phone"]))).first()
        if exists is None:
            db.add(Contact(tenant_id=tenant.id, **c))


async def seed() -> None:
    settings = get_settings()
    async with get_sessionmaker()() as db:
        tenants: dict[str, Tenant] = {}
        for t in TENANTS:
            tenant = (await db.execute(select(Tenant).where(Tenant.slug == t["slug"]))).scalar_one_or_none()
            if tenant is None:
                tenant = Tenant(slug=t["slug"], name=t["name"], plan=t["plan"],
                                settings={"enforce_segregation_of_duties": True})
                db.add(tenant)
                await db.flush()
                log.info("seed.tenant_created", slug=t["slug"])
            tenants[t["slug"]] = tenant

        for email, name, memberships in USERS:
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None:
                user = User(email=email, full_name=name, password_hash=hash_password(settings.demo_password),
                            is_platform_admin=email == "admin@acme.test")
                db.add(user)
                await db.flush()
            for slug, role in memberships:
                exists = (await db.execute(select(Membership).where(
                    Membership.tenant_id == tenants[slug].id, Membership.user_id == user.id))).scalar_one_or_none()
                if exists is None:
                    db.add(Membership(tenant_id=tenants[slug].id, user_id=user.id, role=role.value))

        for tenant in tenants.values():
            for tpl in BUILTIN_TEMPLATES:
                existing = (await db.execute(select(WorkflowTemplate).where(
                    WorkflowTemplate.tenant_id == tenant.id, WorkflowTemplate.key == tpl["key"]))).scalar_one_or_none()
                if existing is not None:
                    continue
                definition = validate_definition(tpl["definition"]).model_dump(exclude_none=True)
                wt = WorkflowTemplate(tenant_id=tenant.id, key=tpl["key"], name=tpl["name"],
                                      description=tpl["description"], category=tpl["category"], current_version=1)
                db.add(wt)
                await db.flush()
                db.add(TemplateVersion(tenant_id=tenant.id, template_id=wt.id, version=1, definition=definition,
                                       changelog="Built-in template"))

            for key, name, kind in INTEGRATIONS:
                existing = (await db.execute(select(Integration).where(
                    Integration.tenant_id == tenant.id, Integration.key == key))).scalar_one_or_none()
                if existing is None:
                    db.add(Integration(
                        tenant_id=tenant.id, key=key, name=name, kind=kind, base_url=settings.mock_services_url,
                        enabled=True, allowed_actions=sorted(INTEGRATION_ACTIONS.get(key, [])),
                        credentials_encrypted=encrypt_json({"api_key": settings.mock_api_key}),
                        config={"timeout_s": 10},
                    ))
            if "utc_offset_minutes" not in (tenant.settings or {}):
                tenant.settings = {**(tenant.settings or {}), "utc_offset_minutes": 330}
            await seed_agents(db, tenant, DEMO_CONTACTS if tenant.slug == "acme" else GLOBEX_CONTACTS)
            await write_audit(db, tenant_id=tenant.id, actor_type="system", actor_id=None, actor_label="system:seed",
                              action="tenant.seed", resource_type="tenant", resource_id=str(tenant.id),
                              details={"templates": [t["key"] for t in BUILTIN_TEMPLATES]})
        await db.commit()
    log.info("seed.complete")


def main() -> None:
    configure_logging("seed")
    asyncio.run(seed())


if __name__ == "__main__":
    main()
