import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Bot, ExternalLink, FileText, History, Octagon, RotateCw, ShieldAlert, Undo2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ApprovalDecision, ApprovalEvidence } from "../components/ApprovalPanel";
import { Timeline } from "../components/Timeline";
import { WorkflowGraph } from "../components/WorkflowGraph";
import { Button, Card, CopyText, JsonView, PageLoader, Pill, StatusBadge, Tabs } from "../components/ui";
import { api, errorMessage, getAccessToken } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime, duration, shortId } from "../lib/format";
import type { ExecutionDetail as Detail, ExecutionEvent, Step } from "../lib/types";
import { useEventStream } from "../lib/useEventStream";

const ACTIVE = ["pending", "running", "waiting_approval", "compensating"];

function AiMeta({ output }: { output: any }) {
  const meta = output?._meta;
  if (!meta) return null;
  return (
    <div className="rounded-lg border border-cyan-500/20 bg-cyan-500/[0.05] p-3">
      <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-cyan-200">
        <Bot className="h-4 w-4" /> AI provenance & guardrails
      </div>
      <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
        <span className="text-slate-500">Provider / model</span>
        <span className="font-mono text-slate-200">{meta.provider} · {meta.model}</span>
        <span className="text-slate-500">Latency</span>
        <span className="font-mono text-slate-200">{meta.latency_ms} ms · {meta.attempts ?? 1} attempt(s)</span>
        {output.confidence !== undefined && (
          <>
            <span className="text-slate-500">Computed confidence</span>
            <span className="font-mono text-slate-200">{Number(output.confidence).toFixed(3)}</span>
          </>
        )}
        <span className="text-slate-500">Prompt hash</span>
        <span className="font-mono text-slate-200">{meta.prompt_sha256}</span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {meta.degraded ? <Pill tone="amber">degraded → deterministic fallback</Pill> : <Pill tone="emerald">primary model</Pill>}
        {meta.injection_suspected ? <Pill tone="rose">prompt injection: {meta.injection_flags?.join(", ")}</Pill> : meta.injection_flags && <Pill tone="emerald">no injection detected</Pill>}
        {meta.grounding && (
          <Pill tone={Object.values(meta.grounding).every(Boolean) ? "emerald" : "amber"}>
            grounded {Object.values(meta.grounding).filter(Boolean).length}/{Object.keys(meta.grounding).length}
          </Pill>
        )}
        {(meta.errors || []).map((e: string) => <Pill key={e} tone="amber">{e.slice(0, 60)}</Pill>)}
      </div>
    </div>
  );
}

function StepInspector({ step, spec }: { step?: Step; spec?: any }) {
  if (!step || !spec) return <div className="p-6 text-sm text-slate-500">Select a step in the graph.</div>;
  return (
    <div className="space-y-4 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-sm font-semibold text-white">{step.name}</div>
          <div className="font-mono text-[11px] text-slate-500">{step.step_id} · {step.type}{step.action && ` · ${step.action}`}</div>
        </div>
        <StatusBadge status={step.status} />
      </div>
      <div className="grid grid-cols-3 gap-2 text-center">
        <div className="rounded-lg bg-white/[0.03] p-2"><div className="text-[10px] uppercase text-slate-500">Attempts</div><div className="font-mono text-sm text-white">{step.attempts || (step.status === "pending" ? 0 : 1)}</div></div>
        <div className="rounded-lg bg-white/[0.03] p-2"><div className="text-[10px] uppercase text-slate-500">Duration</div><div className="font-mono text-sm text-white">{duration(step.duration_ms)}</div></div>
        <div className="rounded-lg bg-white/[0.03] p-2"><div className="text-[10px] uppercase text-slate-500">Started</div><div className="font-mono text-[11px] text-white">{step.started_at ? dateTime(step.started_at) : "—"}</div></div>
      </div>
      {spec.when && <div className="text-xs text-slate-400">Runs when <code className="kbd">{spec.when}</code></div>}
      {spec.condition && <div className="text-xs text-slate-400">Gate <code className="kbd">{spec.condition}</code></div>}
      {spec.compensate && <div className="flex items-center gap-1.5 text-xs text-orange-300"><Undo2 className="h-3.5 w-3.5" /> Compensated by <code className="kbd">{spec.compensate}</code></div>}
      {step.error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
          <div className="font-semibold">{step.error.type || "Error"}</div>
          <div className="mt-0.5">{step.error.message}</div>
        </div>
      )}
      <AiMeta output={step.output} />
      {step.input && <div><div className="label">Input</div><JsonView value={step.input} maxHeight="max-h-56" /></div>}
      {step.output && <div><div className="label">Output</div><JsonView value={step.output} maxHeight="max-h-72" /></div>}
    </div>
  );
}

export default function ExecutionDetail() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { can } = useAuth();
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<"timeline" | "data" | "temporal" | "documents">("timeline");
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const lastId = useRef(0);

  const q = useQuery({ queryKey: ["execution", id], queryFn: () => api<Detail>(`/executions/${id}`), refetchInterval: (query) => (query.state.data && ACTIVE.includes(query.state.data.status) ? 5000 : false) });
  const temporal = useQuery({ queryKey: ["execution", id, "temporal"], queryFn: () => api<any>(`/executions/${id}/temporal`), enabled: tab === "temporal", refetchInterval: tab === "temporal" ? 5000 : false });

  const fetchEvents = async () => {
    const res = await api<{ items: ExecutionEvent[] }>(`/executions/${id}/events?after_id=${lastId.current}`);
    if (res.items.length) {
      lastId.current = res.items[res.items.length - 1].id;
      setEvents((prev) => [...prev, ...res.items.filter((e) => !prev.some((p) => p.id === e.id))]);
    }
  };
  useEffect(() => {
    setEvents([]);
    lastId.current = 0;
    fetchEvents().catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // live: pull new events + refresh the read model whenever this execution changes
  const pendingRefresh = useRef<number | null>(null);
  useEventStream(() => {
    if (pendingRefresh.current) return;
    pendingRefresh.current = window.setTimeout(() => {
      pendingRefresh.current = null;
      fetchEvents().catch(() => undefined);
      qc.invalidateQueries({ queryKey: ["execution", id] });
    }, 250);
  }, id);

  const ex = q.data;
  const specs = ex?.definition?.steps ?? [];
  const current = selected ?? ex?.current_step ?? ex?.steps.find((s) => s.status === "failed")?.step_id ?? specs[0]?.id ?? null;
  const selectedStep = ex?.steps.find((s) => s.step_id === current);
  const selectedSpec = specs.find((s) => s.id === current);
  const pendingApproval = ex?.approvals.find((a) => a.status === "pending");
  const stats = useMemo(() => {
    const retries = events.filter((e) => e.type === "activity.attempt_failed").length;
    const crashes = events.filter((e) => e.type === "worker.crashed").length;
    const comps = events.filter((e) => e.type === "compensation.step_completed").length;
    return { retries, crashes, comps };
  }, [events]);

  if (q.isLoading) return <PageLoader />;
  if (!ex) return <div className="text-slate-400">Execution not found.</div>;

  const cancel = async () => {
    try {
      await api(`/executions/${id}/cancel`, { method: "POST" });
      toast.success("Cancellation requested — compensations will run");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const retry = async () => {
    try {
      const n = await api<{ id: string }>(`/executions/${id}/retry`, { method: "POST" });
      toast.success("New execution started");
      navigate(`/executions/${n.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <Link to="/executions" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-300"><ArrowLeft className="h-3.5 w-3.5" /> Executions</Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-semibold tracking-tight text-white">{ex.business_key || ex.template_name}</h1>
              <StatusBadge status={ex.status} className="text-xs" />
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
              <span>{ex.template_name} <span className="text-slate-600">v{ex.template_version}</span></span>
              <span>workflow <CopyText text={ex.workflow_id} display={ex.workflow_id.slice(0, 22) + "…"} /></span>
              <span>by {ex.started_by}</span>
              <span>started {ago(ex.started_at || ex.created_at)}</span>
              {ex.completed_at && <span>took <b className="text-slate-300">{duration(ex.duration_ms)}</b></span>}
              {ex.retry_of_id && <Link className="text-indigo-300 hover:underline" to={`/executions/${ex.retry_of_id}`}>retry of {shortId(ex.retry_of_id)}</Link>}
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <a href={ex.temporal_ui_url} target="_blank" rel="noreferrer">
              <Button size="sm" icon={<ExternalLink className="h-3.5 w-3.5" />}>Temporal UI</Button>
            </a>
            {can("executions:start") && !ACTIVE.includes(ex.status) && <Button size="sm" icon={<RotateCw className="h-3.5 w-3.5" />} onClick={retry}>Re-run</Button>}
            {can("executions:cancel") && ACTIVE.includes(ex.status) && <Button size="sm" variant="danger" icon={<Octagon className="h-3.5 w-3.5" />} onClick={cancel}>Cancel</Button>}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        <Pill tone={stats.retries ? "amber" : "slate"}><RotateCw className="h-3 w-3" /> {stats.retries} retried attempts</Pill>
        <Pill tone={stats.crashes ? "rose" : "slate"}>💥 {stats.crashes} worker crashes survived</Pill>
        <Pill tone={stats.comps ? "amber" : "slate"}><Undo2 className="h-3 w-3" /> {stats.comps} compensations</Pill>
        {ex.idempotency_key && <Pill>idempotency-key {ex.idempotency_key.slice(0, 14)}…</Pill>}
      </div>

      {ex.error && (
        <div className={`rounded-xl border p-4 ${ex.status === "rejected" ? "border-amber-500/30 bg-amber-500/[0.07]" : "border-rose-500/30 bg-rose-500/[0.07]"}`}>
          <div className="text-sm font-semibold text-white">{ex.status === "rejected" ? "Rejected" : "Failed"} at <code className="kbd">{ex.error.step_id}</code></div>
          <div className="mt-1 text-sm text-slate-300">{ex.error.message}</div>
          {ex.error.details && Object.keys(ex.error.details).length > 0 && (
            <div className="mt-2 space-y-1">
              {Object.entries(ex.error.details).map(([k, v]) => (
                <div key={k} className="text-xs text-slate-400">
                  <span className="font-mono text-slate-500">{k}</span>:{" "}
                  {Array.isArray(v) ? v.map((x: any) => (typeof x === "string" ? x : x.message)).join(" · ") : typeof v === "object" ? JSON.stringify(v) : String(v)}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {pendingApproval && (
        <Card
          className="border-violet-500/30 shadow-[0_0_0_1px_rgb(var(--orange-500)/.35),0_10px_30px_-12px_rgb(var(--orange-500)/.3)]"
          title={<span className="flex items-center gap-2"><ShieldAlert className="h-4 w-4 text-violet-300" /> {pendingApproval.title}</span>}
          subtitle="The workflow is durably paused (no worker resources held) until a reviewer decides."
        >
          <div className="space-y-5 p-5">
            <ApprovalEvidence approval={pendingApproval} />
            <ApprovalDecision approval={pendingApproval} />
          </div>
        </Card>
      )}

      <div className="grid gap-5 xl:grid-cols-[1.35fr_1fr]">
        <Card title="Workflow" subtitle="Live state from the durable workflow · click a step to inspect" className="overflow-hidden">
          <div className="p-3">
            {specs.length ? <WorkflowGraph specs={specs} steps={ex.steps} selected={current} onSelect={setSelected} /> : <PageLoader />}
          </div>
        </Card>
        <Card title="Step inspector" className="max-h-[700px] overflow-y-auto">
          <StepInspector step={selectedStep} spec={selectedSpec} />
        </Card>
      </div>

      <Card
        title={
          <Tabs
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "timeline", label: <span className="flex items-center gap-1.5"><History className="h-3.5 w-3.5" /> Event timeline ({events.length})</span> },
              { id: "data", label: "Input / output" },
              { id: "temporal", label: "Temporal history" },
              { id: "documents", label: <span className="flex items-center gap-1.5"><FileText className="h-3.5 w-3.5" /> Documents ({ex.documents.length})</span> },
            ]}
          />
        }
      >
        {tab === "timeline" && <div className="max-h-[560px] overflow-y-auto"><Timeline events={events} onSelectStep={setSelected} /></div>}
        {tab === "data" && (
          <div className="grid gap-4 p-4 md:grid-cols-2">
            <div><div className="label">Input</div><JsonView value={ex.input} /></div>
            <div><div className="label">Output</div><JsonView value={ex.output ?? (ex.error ? { error: ex.error } : null)} /></div>
          </div>
        )}
        {tab === "temporal" && (
          <div className="p-4">
            {!temporal.data ? <PageLoader /> : !temporal.data.available ? (
              <div className="text-sm text-slate-500">Temporal unavailable: {temporal.data.message}</div>
            ) : (
              <div className="grid gap-4 md:grid-cols-[1fr_1.2fr]">
                <div className="space-y-2 text-sm">
                  {[
                    ["Workflow status", temporal.data.status],
                    ["Run ID", temporal.data.run_id],
                    ["Task queue", temporal.data.task_queue],
                    ["History events", temporal.data.history_length],
                    ["Started", dateTime(temporal.data.start_time)],
                    ["Closed", dateTime(temporal.data.close_time)],
                  ].map(([k, v]) => (
                    <div key={k as string} className="flex justify-between border-b border-white/[0.04] py-1.5">
                      <span className="text-slate-500">{k}</span><span className="font-mono text-xs text-slate-200">{String(v ?? "—")}</span>
                    </div>
                  ))}
                  <p className="pt-2 text-xs leading-relaxed text-slate-500">
                    This is the durable source of truth: Temporal replays this event history to rebuild workflow state on any worker after a crash.
                  </p>
                </div>
                <div>
                  <div className="label">Event history breakdown</div>
                  <div className="space-y-1">
                    {Object.entries(temporal.data.history_event_counts as Record<string, number>).map(([k, v]) => (
                      <div key={k} className="flex items-center gap-2 text-xs">
                        <span className="w-56 truncate font-mono text-slate-400">{k}</span>
                        <div className="h-1.5 flex-1 rounded-full bg-white/[0.05]"><div className="h-full rounded-full bg-indigo-500/70" style={{ width: `${(v / temporal.data.history_length) * 100 * 3}%`, maxWidth: "100%" }} /></div>
                        <span className="w-8 text-right font-mono text-slate-300">{v}</span>
                      </div>
                    ))}
                  </div>
                  {temporal.data.live_state && (<><div className="label mt-4">Live workflow query (state)</div><JsonView value={temporal.data.live_state} maxHeight="max-h-48" /></>)}
                </div>
              </div>
            )}
          </div>
        )}
        {tab === "documents" && (
          <div className="divide-y divide-white/[0.04]">
            {ex.documents.length === 0 && <div className="p-6 text-sm text-slate-500">No documents attached.</div>}
            {ex.documents.map((d) => (
              <div key={d.id} className="flex items-center justify-between px-4 py-3 text-sm">
                <div className="flex items-center gap-3"><FileText className="h-4 w-4 text-slate-400" /><div><div className="text-slate-200">{d.filename}</div><div className="font-mono text-[10.5px] text-slate-500">sha256 {d.sha256.slice(0, 24)}… · {d.size_bytes} bytes</div></div></div>
                <Button size="sm" onClick={async () => {
                  const res = await fetch(`/api/v1/documents/${d.id}/content`, { headers: { Authorization: `Bearer ${getAccessToken()}` } });
                  const blob = await res.blob();
                  window.open(URL.createObjectURL(blob), "_blank");
                }}>Open</Button>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
