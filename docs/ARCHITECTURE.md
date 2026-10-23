# Architecture & requirements analysis

## 1. What the original brief was missing

The brief described the goal well, but a platform like this needs the following before it can count as production-ready.
Each item is implemented here.

| Gap in the brief | Why it matters | How Ballast handles it |
|---|---|---|
| How workflows are *defined* | "Templates" without a model end up as hard-coded scripts | Versioned JSON templates run by one generic durable interpreter. Static validation checks actions, step order and expression safety |
| Template versioning vs in-flight runs | Editing a running workflow's code breaks determinism | Versions are immutable. Each execution pins its version, and the definition snapshot travels in the workflow input |
| Getting the DB and the workflow engine to agree | A crash between "row saved" and "workflow started" loses work | Outbox-style start: persist first, then start with a deterministic workflow ID (`REJECT_DUPLICATE`). A reconciler retries pending starts |
| Ambiguous failures (timeout after a commit) | Plain retries create duplicate customers and payments | A stable `Idempotency-Key = workflow_id:step_id` on every side effect. The sandbox shows 0 duplicates under commit-then-fail chaos |
| API-level idempotency | Double-clicks and client retries | `Idempotency-Key` header on `POST /executions`, with a request-hash conflict check (409) and race handling |
| Compensation semantics | "Rollback" was not specified | Saga: compensations run in reverse order on reject, fail or cancel. Failed compensations are flagged for manual intervention instead of blocking the rest |
| Retry classification | Retrying a 401 is pointless; not retrying a 503 loses work | 5xx, 429 and timeouts are retryable. Other 4xx, auth errors and validation errors are non-retryable. Per-step retry policies apply |
| Business vs technical outcomes | "Rejected" is not "failed" | Distinct terminal states: `completed`, `rejected`, `failed`, `cancelled` |
| AI authority | An LLM must not take regulated decisions | AI output is advisory. Rules decide. AI can only escalate. Confidence is computed from evidence, not self-reported |
| AI output safety | Hallucinations, prompt injection, malformed JSON | Schema-constrained decoding, Pydantic validation with a repair retry, grounding checks against the source, injection detection, input sanitisation, deterministic fallback, and provenance (model, prompt hash, latency) on every call |
| Resource isolation for AI | Slow model calls starve integrations | A separate `ai` task queue and worker pool with a concurrency limit, plus heartbeats |
| Tool authorisation | "Authorised tool execution" was undefined | An action catalog plus per-tenant integration allow-lists, checked before any network I/O. Credentials are Fernet-encrypted and write-only |
| Approval governance | Who may approve? Can I approve my own request? | Role-gated approvals, segregation of duties, optimistic concurrency (first reviewer wins), a required rejection comment, and a timeout policy |
| Tenant isolation | Shared platform, one data leak ends the business | Tenant ID on every row and query. Cross-tenant reads return 404 (no existence leak). Per-tenant SSE channels and audit chains |
| Identity | Brief listed roles, not auth | Bcrypt passwords, short-lived JWTs, rotating refresh tokens in httpOnly cookies with reuse detection, account lockout, API keys (hashed, expiring, revocable) |
| Auditability | Logs are not evidence | Append-only audit log, SHA-256 hash-chained per tenant, with a verification endpoint |
| Observability | "Execution monitoring" undefined | Live event timeline over SSE, Temporal history view, Prometheus metrics, structured JSON logs with request/tenant IDs, analytics (p50/p95, retries, hotspots, AI stats) |
| Proving resilience | Claims need evidence | A Chaos Lab: failure rate, commit-then-fail, timeouts, latency, fail-next-N, and real worker crashes |
| Abuse controls | Public demo, shared infrastructure | Rate limiting per credential, login brute-force limits, upload size, type and content sniffing, path-traversal guard, security headers |
| Production config safety | Default secrets ship to production | `BALLAST_ENV=production` refuses to boot with default secrets or insecure cookies |

## 2. Execution model

```
POST /executions ──▶ [tx] execution + planned steps + idempotency record + audit ──▶ commit
                 └──▶ Temporal.start_workflow(id="exec-<uuid>", REJECT_DUPLICATE)
                        ▲ if this fails, the worker reconciler retries (FOR UPDATE SKIP LOCKED)

TemplateWorkflow (deterministic)
  for step in definition.steps:
     when?      → evaluate safe expression; skip if false
     activity   → execute_activity(action, call{idempotency_key}, retry policy, queue)
     gate       → condition false → StepRejected
     approval   → create_approval activity → wait_condition(signal | timeout)
  on StepRejected / ActivityError / Cancel → compensate(reversed) → report final state
  every transition → local activity platform.report → Postgres read model + Redis publish
```

Temporal's event history is the source of truth. Postgres is a **read model** written through
idempotent projections (`event_uid` de-duplicates replays), so the UI can query cheaply and filter by tenant.

## 3. Failure-mode analysis

| Failure | Behaviour |
|---|---|
| Worker process killed mid-activity | Activity times out (start-to-close / heartbeat) and is rescheduled on another worker. Workflow state is replayed from history |
| Worker killed while waiting for an approval | Nothing is lost. The timer and signal wait live in Temporal |
| External API 503 / timeout | Exponential-backoff retries up to the step's `max_attempts`, with every attempt shown in the timeline |
| External write succeeded but response lost | The retry sends the same Idempotency-Key, the downstream replays the stored response, and no duplicate is created |
| Integration disabled / action revoked mid-flight | Non-retryable `ActionNotAuthorized` / `IntegrationDisabled`, then compensation |
| LLM down / invalid JSON | One repair retry, then deterministic fallback marked `degraded`, which forces more conservative decisions |
| Prompt injection in a document | Flagged and scored. Policy forces human review whatever the AI says |
| Temporal down when an execution is requested | The execution is saved as `pending`. The reconciler starts it once Temporal is back |
| Redis down | Live updates pause. The DB remains the truth and rate limiting fails open |
| Two reviewers decide at once | Conditional `UPDATE … WHERE status='pending'`. The loser gets 409 |
| Signal fails after the DB decision | The transaction is rolled back, so the DB and workflow stay consistent |
| Compensation itself fails | Logged as `compensation.step_failed` (manual intervention). Remaining compensations still run |

## 4. Key design decisions

- **Generic interpreter, not one workflow class per process.** New business processes are data, not deployments. The cost is that templates must be validated statically, so validation is strict.
- **Local activities for progress reporting.** These are cheap and keep the Temporal history lean. A failed report never fails the business process.
- **Deterministic policy over the LLM.** Regulated decisions must be explainable and reproducible. The LLM adds signal, never authority.
- **Separate AI queue.** Model latency is 10–100× integration latency, so the two pools scale independently.
- **Strings rather than PG enums for statuses.** New states don't need locking migrations.
- **Tenant scoping in the service layer, plus 404-on-foreign-ID.** Postgres row-level security is the next hardening step (see roadmap).

## 5. Conversational AI (voice / chat agents)

### What products in this space do, and what Ballast took from them
- **Ringg AI / Desible.ai** sell voice-agent platforms: assistants, bulk outbound campaigns, a knowledge base,
  call history with transcripts, custom post-call analysis fields, dispositions, analytics, webhooks.
- **RevRag** builds BFSI agents for lead qualification, KYC guidance and support. It stresses compliance
  rules, escalation to humans and logging every interaction for audit.
- **Confido Health** builds front-office agents for medical practices: scheduling, insurance eligibility
  checks during the call, and care-coordination outreach.
- **Superleap** builds an AI-native CRM: lead capture, a pipeline, scoring, automatic call summaries
  and workflow automation.

Ballast implements the common core of all of them on the same durable platform. It does not use real
telephony, which costs money per minute. Browser Web Speech provides live voice, and simulated customers
make outbound campaigns reproducible.

### Hot path vs durable path
```
 caller ──speech──▶ browser STT ──text──▶ POST /conversations/{id}/turns ──▶ AgentRuntime (in-process, ~20–200 ms)
                                                   │                          ├─ sanitise + injection check
                                                   │                          ├─ understand: LLM (schema) ∪ deterministic NLU → validate + ground
                                                   │                          ├─ dialog policy → tools (allow-listed, idempotent)
                                                   │                          └─ compliance guard → reply
                    browser TTS ◀──reply──────────┘
 hang-up ──▶ PostCallWorkflow (Temporal): analyze (AI queue) → CRM write-back → follow-up TemplateWorkflow
 campaign ──▶ CampaignWorkflow ─(bounded fan-out)─▶ CallWorkflow per contact: dial → [retry after durable timer] → post-call
```
A voice turn can't pay an orchestrator round-trip, so the dialog loop runs in-process. A conversation row
lock serialises concurrent utterances. Everything that must not be lost after the call ends runs on Temporal.

### Failure modes specific to agents
| Failure | Handling |
|---|---|
| Model server down mid-call | A cached 1 s reachability probe and a circuit breaker switch to deterministic NLU. The call continues, flagged `degraded`. It costs at most one probe, not one timeout per turn |
| Model hallucinates a value ("email: test@test.com") | Every proposed value is type-validated and must be grounded in the caller's utterance; otherwise it is rejected and logged in `rejected_values` |
| Caller tries prompt injection | Detected, refused in words, and flagged on the transcript and in QA. Tools are chosen by policy, so the injection has nothing to grab |
| Question the knowledge base doesn't cover | The coverage threshold means no answer is returned. The agent says it doesn't know and logs the question as an action item |
| Two callers grab the same slot | Partial unique index `(tenant, resource, starts_at) WHERE status='booked'`. The loser's savepoint rolls back and new slots are offered |
| Worker killed mid-call | The heartbeat loop (5 s) and the 20 s heartbeat timeout mean redial within seconds. A fencing token on the conversation row stops the zombie attempt writing next to its replacement (found by chaos-testing this exact case). Side effects carry `conv:{id}:…` keys, so bookings and SMS are replayed, never duplicated |
| Browser closed without hang-up | The reconciler marks conversations idle for 10 minutes as `abandoned` and starts their post-call workflow |
| API crash between hang-up and workflow start | The reconciler starts the post-call workflow for any ended conversation without one (deterministic workflow id) |
| Customer opts out | The contact is added to do-not-call immediately. Campaigns skip them at enqueue time |
| Calling outside legal hours | `CampaignWorkflow` sleeps on a durable timer until the window (e.g. TRAI 9 AM–9 PM) opens |
| Promise-to-pay beyond policy | The deterministic window check makes the agent re-ask. The promise is never recorded out of policy |

### Why BM25 rather than a vector database
On a free 1–4 vCPU VM, an embedding model plus a vector store costs RAM and adds latency to every turn.
For a per-agent FAQ, BM25 with heading boosting and a coverage threshold is accurate, takes microseconds, and is
**explainable**: the UI shows the matched terms behind every citation. The retriever interface is a single
`search()` call, so pgvector can be swapped in for large corpora.

## 6. Roadmap (deliberately out of scope)

Real telephony (Twilio / Exotel / Plivo SIP) behind the same runtime · streaming STT/TTS (Deepgram, ElevenLabs,
Sarvam for Indic languages) · pgvector retrieval for large knowledge bases · Postgres row-level security as defence
in depth · S3/GCS document storage and OCR for scanned images · outbound webhooks with HMAC signing · a visual
template builder · OpenTelemetry traces across API → Temporal → worker · SSO (OIDC/SAML) · per-tenant Temporal
namespaces for large customers.
