"""Agent tools - the only way a conversational agent can affect the outside world.

Every tool is:
  * allow-listed per agent (``config.tools``) and, for external systems, per tenant integration,
  * idempotent - side effects carry a key derived from the conversation, so a retried turn or a
    re-run call activity never books twice or sends a second SMS,
  * deterministic where it matters (qualification, promise-to-pay limits) - the model never decides.
"""

import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.exceptions import ApplicationError

from ballast.agents.knowledge import BM25Index, Hit, load_index
from ballast.agents.spec import AgentConfig
from ballast.logs import get_logger
from ballast.models import Activity, Agent, Appointment, Contact, Conversation
from ballast.worker import integrations as http

log = get_logger(__name__)

LUNCH_HOUR = 13


def tenant_tz(settings: dict[str, Any] | None) -> timezone:
    minutes = int((settings or {}).get("utc_offset_minutes", 330))  # default IST
    return timezone(timedelta(minutes=minutes))


async def add_activity(
    db: AsyncSession, tenant_id: uuid.UUID, contact_id: uuid.UUID | None, type_: str, title: str,
    data: dict[str, Any] | None = None, dedupe_key: str | None = None,
) -> None:
    if contact_id is None:
        return
    if dedupe_key:
        exists = (await db.execute(select(Activity.id).where(Activity.dedupe_key == dedupe_key))).first()
        if exists:
            return
    db.add(Activity(tenant_id=tenant_id, contact_id=contact_id, type=type_, title=title[:400], data=data or {},
                    dedupe_key=dedupe_key))


@dataclass
class ToolBox:
    db: AsyncSession
    agent: Agent
    spec: AgentConfig
    conversation: Conversation
    contact: Contact | None
    tz: timezone
    now_utc: datetime = field(default_factory=lambda: datetime.now(UTC))
    _index: BM25Index | None = None
    _sms_count: int = 0

    @property
    def tenant_id(self) -> uuid.UUID:
        return self.conversation.tenant_id

    def _key(self, suffix: str) -> str:
        return f"conv:{self.conversation.id}:{suffix}"

    def allowed(self, tool: str) -> bool:
        return tool in self.spec.tools

    async def run(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        """Execute a tool with timing; never raises (tool failures are reported to the dialog)."""
        t0 = time.perf_counter()
        if not self.allowed(tool):
            return {"tool": tool, "args": args, "ok": False, "error": "tool_not_enabled", "latency_ms": 0}
        try:
            result = await getattr(self, f"t_{tool}")(**args)
            ok = bool(result.pop("_ok", True))
            return {"tool": tool, "args": args, "ok": ok, "result": result,
                    "latency_ms": int((time.perf_counter() - t0) * 1000)}
        except ApplicationError as exc:
            return {"tool": tool, "args": args, "ok": False, "error": f"{exc.type}: {exc}",
                    "latency_ms": int((time.perf_counter() - t0) * 1000)}
        except Exception as exc:  # noqa: BLE001 - a broken tool must not kill the call
            log.warning("agent.tool_failed", tool=tool, error=str(exc))
            return {"tool": tool, "args": args, "ok": False, "error": exc.__class__.__name__,
                    "latency_ms": int((time.perf_counter() - t0) * 1000)}

    # ------------------------------------------------------------------ knowledge
    async def search(self, query: str, k: int = 2) -> list[Hit]:
        if self._index is None:
            self._index = await load_index(self.db, self.tenant_id, self.agent.id)
        return self._index.search(query, k=k)

    async def t_search_knowledge(self, query: str) -> dict[str, Any]:
        hits = await self.search(query, k=3)
        return {"hits": [{"doc": h.doc_title, "heading": h.heading, "score": h.score, "chunk_id": h.chunk_id}
                         for h in hits], "_ok": bool(hits)}

    # ------------------------------------------------------------------ qualification (deterministic policy)
    async def t_qualify_lead(self, collected: dict[str, Any]) -> dict[str, Any]:
        rules = self.spec.goal.qualification
        reasons, passed = [], []
        revenue = float(collected.get("annual_revenue") or 0)
        years = float(collected.get("years_in_business") or 0)
        loan = float(collected.get("loan_amount") or 0)
        if revenue < rules.get("min_annual_revenue", 0):
            reasons.append(f"annual revenue is below the minimum of ₹{rules['min_annual_revenue'] / 1e5:.0f} lakh")
        else:
            passed.append("revenue")
        if years < rules.get("min_years", 0):
            reasons.append(f"the business needs at least {rules['min_years']:g} year(s) of operating history")
        else:
            passed.append("vintage")
        ratio = loan / revenue if revenue else 99
        if ratio > rules.get("max_loan_to_revenue", 99):
            reasons.append("the requested amount is high relative to annual revenue")
        else:
            passed.append("loan_to_revenue")
        score = int(100 * len(passed) / 3)
        return {"qualified": not reasons, "reasons": reasons, "checks_passed": passed, "score": score,
                "loan_to_revenue": round(ratio, 3) if revenue else None}

    # ------------------------------------------------------------------ insurance eligibility (external system)
    async def t_verify_insurance(self, provider: str, member_id: str | None) -> dict[str, Any]:
        ctx = {"tenant_id": str(self.tenant_id), "action": "payer.check_eligibility",
               "workflow_id": f"conv-{self.conversation.id}", "step_id": "verify_insurance",
               "idempotency_key": self._key("eligibility")}
        data = await http.call(ctx, "payer", "POST", "/payer/eligibility",
                               json={"provider": provider, "member_id": member_id or ""})
        return {"eligible": bool(data.get("eligible")), "plan": data.get("plan"), "copay": data.get("copay"),
                "reason": data.get("reason"), "reference": data.get("reference")}

    # ------------------------------------------------------------------ calendar
    def resource_for(self, collected: dict[str, Any]) -> str:
        g = self.spec.goal
        if g.resource_field and collected.get(g.resource_field) in g.resource_map:
            return g.resource_map[collected[g.resource_field]]
        return g.resource

    async def t_check_availability(self, day: str, resource: str, count: int = 3) -> dict[str, Any]:
        g = self.spec.goal
        start_h, end_h = g.business_hours
        now_local = self.now_utc.astimezone(self.tz)
        d = max(date.fromisoformat(day), now_local.date())
        slots: list[str] = []
        searched: list[str] = []
        for _ in range(10):  # look ahead up to 10 days
            if d.weekday() == 6:  # closed on Sundays
                d += timedelta(days=1)
                continue
            searched.append(d.isoformat())
            day_start = datetime(d.year, d.month, d.day, start_h, tzinfo=self.tz)
            day_end = datetime(d.year, d.month, d.day, end_h, tzinfo=self.tz)
            booked = set(
                (
                    await self.db.execute(
                        select(Appointment.starts_at).where(
                            Appointment.tenant_id == self.tenant_id, Appointment.resource == resource,
                            Appointment.status == "booked", Appointment.starts_at >= day_start,
                            Appointment.starts_at < day_end,
                        )
                    )
                ).scalars().all()
            )
            cur = day_start
            while cur + timedelta(minutes=g.slot_minutes) <= day_end and len(slots) < count:
                if cur.hour != LUNCH_HOUR and cur > now_local + timedelta(minutes=30) and cur not in booked:
                    slots.append(cur.isoformat())
                cur += timedelta(minutes=g.slot_minutes)
            if slots:
                break
            d += timedelta(days=1)
        return {"resource": resource, "slots": slots, "days_searched": searched, "_ok": bool(slots)}

    async def t_book_appointment(self, slot: str, resource: str, service: str, notes: str = "") -> dict[str, Any]:
        key = self._key("book")
        existing = (await self.db.execute(select(Appointment).where(Appointment.idempotency_key == key))).scalar_one_or_none()
        if existing and existing.status == "booked":
            return {"booked": True, "appointment_id": str(existing.id), "slot": existing.starts_at.isoformat(),
                    "resource": existing.resource, "replayed": True}
        starts = datetime.fromisoformat(slot)
        appt = Appointment(
            tenant_id=self.tenant_id, contact_id=self.contact.id if self.contact else None,
            conversation_id=self.conversation.id, idempotency_key=key, resource=resource, service=service,
            starts_at=starts, ends_at=starts + timedelta(minutes=self.spec.goal.slot_minutes), status="booked",
            notes=notes[:1000] or None,
        )
        try:
            async with self.db.begin_nested():  # savepoint: a conflict must not poison the conversation txn
                self.db.add(appt)
                await self.db.flush()
        except IntegrityError:
            return {"booked": False, "reason": "slot_taken", "slot": slot, "_ok": False}
        await add_activity(self.db, self.tenant_id, appt.contact_id, "appointment.booked",
                           f"Appointment booked with {resource}", {"appointment_id": str(appt.id), "slot": slot,
                                                                    "service": service}, dedupe_key=key)
        return {"booked": True, "appointment_id": str(appt.id), "slot": slot, "resource": resource}

    # ------------------------------------------------------------------ collections
    async def t_record_promise_to_pay(self, pay_date: str, amount: float) -> dict[str, Any]:
        today = self.now_utc.astimezone(self.tz).date()
        d = date.fromisoformat(pay_date)
        limit = self.spec.goal.max_promise_days
        if d < today:
            return {"recorded": False, "reason": "date_in_past", "_ok": False}
        if (d - today).days > limit:
            return {"recorded": False, "reason": "beyond_policy_window", "max_days": limit, "_ok": False}
        due = float((self.contact.attributes or {}).get("emi_amount") or 0) if self.contact else 0
        partial = bool(due and amount < due)
        if self.contact:
            attrs = dict(self.contact.attributes or {})
            attrs["promise_to_pay"] = {"date": pay_date, "amount": amount, "partial": partial,
                                       "conversation_id": str(self.conversation.id)}
            self.contact.attributes = attrs
            await add_activity(self.db, self.tenant_id, self.contact.id, "collections.ptp",
                               f"Promise to pay ₹{amount:,.0f} on {pay_date}", attrs["promise_to_pay"],
                               dedupe_key=self._key("ptp"))
        return {"recorded": True, "date": pay_date, "amount": amount, "partial": partial, "amount_due": due or None}

    # ------------------------------------------------------------------ messaging
    async def t_send_sms(self, body: str) -> dict[str, Any]:
        to = self.contact.phone if self.contact else None
        if not to:
            return {"sent": False, "reason": "no_phone_on_file", "_ok": False}
        self._sms_count += 1
        ctx = {"tenant_id": str(self.tenant_id), "action": "notify.send", "workflow_id": f"conv-{self.conversation.id}",
               "step_id": f"sms-{self._sms_count}", "idempotency_key": self._key(f"sms:{self._sms_count}")}
        data = await http.call(ctx, "notifications", "POST", "/notify/messages",
                               json={"channel": "sms", "to": to, "template": "agent_sms", "subject": "SMS",
                                     "body": body[:640]}, idempotent=True)
        await add_activity(self.db, self.tenant_id, self.contact.id, "message.sms", "SMS sent",
                           {"body": body[:640], "message_id": data.get("id")},
                           dedupe_key=self._key(f"sms:{self._sms_count}"))
        return {"sent": True, "message_id": data.get("id"), "replayed": bool(data.get("_idempotent_replay"))}

    # ------------------------------------------------------------------ CRM
    async def t_schedule_callback(self, when: str, reason: str = "Customer asked for a callback") -> dict[str, Any]:
        if self.contact:
            self.contact.next_action = {"type": "callback", "due_at": when, "reason": reason,
                                        "conversation_id": str(self.conversation.id)}
            await add_activity(self.db, self.tenant_id, self.contact.id, "callback.scheduled",
                               f"Callback scheduled for {when}", {"due_at": when}, dedupe_key=self._key("callback"))
        return {"scheduled": True, "due_at": when}

    async def t_transfer_to_human(self, reason: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        queue = "Sales desk" if self.agent.use_case == "lead_qualification" else (
            "Front desk" if self.agent.use_case == "appointment_scheduling" else "Collections desk")
        if self.contact:
            self.contact.next_action = {"type": "human_follow_up", "queue": queue, "reason": reason,
                                        "conversation_id": str(self.conversation.id), "context": context or {}}
            await add_activity(self.db, self.tenant_id, self.contact.id, "handoff",
                               f"Handed off to {queue}: {reason}", {"queue": queue}, dedupe_key=self._key("handoff"))
        return {"transferred": True, "queue": queue}

    async def t_update_contact(self, values: dict[str, Any], dnc: bool | None = None) -> dict[str, Any]:
        if not self.contact:
            return {"updated": False, "reason": "anonymous_caller", "_ok": False}
        attrs = dict(self.contact.attributes or {})
        attrs.setdefault("collected", {}).update({k: v for k, v in values.items() if v is not None})
        self.contact.attributes = attrs
        if values.get("email") and not self.contact.email:
            self.contact.email = values["email"]
        if values.get("business_name") and not self.contact.company:
            self.contact.company = str(values["business_name"])[:200]
        if dnc:
            self.contact.dnc = True
            await add_activity(self.db, self.tenant_id, self.contact.id, "compliance.dnc",
                               "Opted out - added to do-not-call list", {}, dedupe_key=self._key("dnc"))
        return {"updated": True, "fields": sorted(values), "dnc": bool(dnc)}


async def load_contact(db: AsyncSession, tenant_id: uuid.UUID, contact_id: uuid.UUID | None) -> Contact | None:
    if contact_id is None:
        return None
    return (
        await db.execute(select(Contact).where(and_(Contact.id == contact_id, Contact.tenant_id == tenant_id)))
    ).scalar_one_or_none()
