import { useQuery } from "@tanstack/react-query";
import { Bomb, Bot, CheckCircle2, Gauge, Hourglass, Play, RotateCw, ShieldCheck, Timer, Undo2, Workflow } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { StartExecutionModal } from "../components/StartExecution";
import { Button, Card, EmptyState, PageHeader, PageLoader, Pill, StatCard, cn } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { time } from "../lib/format";
import type { ExecutionSummary, Paged } from "../lib/types";
import { useChartTheme } from "../lib/theme";
import { useEventStream } from "../lib/useEventStream";
import { ExecutionTable } from "./Executions";

const SERIES = [
  { key: "completed", color: "emerald-400", label: "Completed" },
  { key: "rejected", color: "amber-400", label: "Rejected" },
  { key: "failed", color: "rose-400", label: "Failed" },
  { key: "waiting_approval", color: "violet-400", label: "Awaiting approval" },
  { key: "running", color: "sky-400", label: "Running" },
];

function secs(v?: number | null) {
  if (v === null || v === undefined) return "—";
  return v < 60 ? `${v.toFixed(1)}s` : `${(v / 60).toFixed(1)}m`;
}

interface FeedItem {
  id: number;
  message: string;
  level: string;
  execution_id: string;
  created_at: string;
}

function LiveFeed() {
  const [items, setItems] = useState<FeedItem[]>([]);
  useEventStream((m) => {
    if (m.event !== "execution.event") return;
    setItems((prev) => [m.data as FeedItem, ...prev].slice(0, 40));
  });
  return (
    <Card title={<span className="flex items-center gap-2"><span className="h-2 w-2 animate-pulseRing rounded-full bg-emerald-400" /> Live activity</span>} subtitle="Streaming from workers via Redis pub/sub → SSE" className="flex h-full flex-col">
      <div className="max-h-[380px] flex-1 overflow-y-auto p-2">
        {items.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500">Events appear here in real time as workflows run.</div>
        ) : (
          items.map((it) => (
            <Link key={it.id} to={`/executions/${it.execution_id}`} className="flex animate-fadeIn gap-2 rounded-md px-2 py-1.5 text-xs hover:bg-white/[0.03]">
              <span className="w-14 shrink-0 font-mono text-[10px] text-slate-500">{time(it.created_at).slice(0, 8)}</span>
              <span className={cn("h-1.5 w-1.5 shrink-0 translate-y-1.5 rounded-full", it.level === "error" ? "bg-rose-400" : it.level === "warning" ? "bg-amber-400" : it.level === "success" ? "bg-emerald-400" : "bg-sky-400")} />
              <span className="text-slate-300">{it.message}</span>
            </Link>
          ))
        )}
      </div>
    </Card>
  );
}

export default function Dashboard() {
  const ct = useChartTheme();
  const { session, can } = useAuth();
  const [open, setOpen] = useState(false);
  const overview = useQuery({ queryKey: ["analytics", "overview"], queryFn: () => api<any>("/analytics/overview?days=14"), refetchInterval: 15_000 });
  const recent = useQuery({ queryKey: ["executions", "recent"], queryFn: () => api<Paged<ExecutionSummary>>("/executions?limit=8"), refetchInterval: 10_000 });
  const d = overview.data;

  return (
    <>
      <PageHeader
        icon={<Gauge className="h-5 w-5" />}
        title={`Good to see you, ${session?.user.full_name.split(" ")[0]}`}
        subtitle={`Operational overview for ${session?.tenant?.tenant_name} · last 14 days`}
        actions={can("executions:start") && <Button variant="primary" icon={<Play className="h-4 w-4" />} onClick={() => setOpen(true)}>Run a demo scenario</Button>}
      />
      {!d ? (
        <PageLoader />
      ) : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4 xl:grid-cols-6">
            <StatCard label="Executions" value={d.totals.executions} hint={`${d.totals.active} active now`} icon={<Workflow className="h-4 w-4" />} />
            <StatCard label="Success rate" value={d.totals.success_rate === null ? "—" : `${(d.totals.success_rate * 100).toFixed(0)}%`} hint="completed / finished" icon={<CheckCircle2 className="h-4 w-4" />} tone="emerald" />
            <StatCard label="Awaiting approval" value={d.totals.pending_approvals} hint={d.approvals.avg_decision_seconds ? `avg decision ${secs(d.approvals.avg_decision_seconds)}` : "human-in-the-loop"} icon={<Hourglass className="h-4 w-4" />} tone="violet" />
            <StatCard label="p50 / p95 duration" value={<span className="text-xl">{secs(d.duration_seconds.p50)} <span className="text-slate-500">/</span> {secs(d.duration_seconds.p95)}</span>} hint="end-to-end, completed" icon={<Timer className="h-4 w-4" />} tone="cyan" />
            <StatCard label="Auto-recovered failures" value={d.totals.retries} hint={`${d.totals.worker_crashes_recovered} worker crashes survived`} icon={<RotateCw className="h-4 w-4" />} tone="amber" />
            <StatCard label="Compensations" value={d.totals.compensations} hint="saga rollbacks executed" icon={<Undo2 className="h-4 w-4" />} tone="rose" />
          </div>

          <div className="grid gap-5 xl:grid-cols-[2fr_1fr]">
            <Card title="Execution outcomes" subtitle="Daily executions by final status">
              <div className="h-72 p-4">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={(d.timeline as any[]).map((p) => ({ ...Object.fromEntries(SERIES.map((s) => [s.key, 0])), ...p }))} margin={{ left: -20, right: 8, top: 8 }}>
                    <defs>
                      {SERIES.map((s) => (
                        <linearGradient key={s.key} id={`g-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor={ct.tc(s.color)} stopOpacity={0.32} />
                          <stop offset="100%" stopColor={ct.tc(s.color)} stopOpacity={0.02} />
                        </linearGradient>
                      ))}
                    </defs>
                    <CartesianGrid stroke={ct.grid} strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="date" tick={ct.tick} tickFormatter={(v) => v.slice(5)} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={ct.tick} axisLine={false} tickLine={false} />
                    <Tooltip {...ct.tooltip} />
                    {SERIES.map((s) => (
                      <Area key={s.key} type="monotone" dataKey={s.key} name={s.label} stackId="1" stroke={ct.tc(s.color)} fill={`url(#g-${s.key})`} strokeWidth={1.5} />
                    ))}
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <LiveFeed />
          </div>

          <div className="grid gap-5 lg:grid-cols-3">
            <Card title={<span className="flex items-center gap-2"><Bot className="h-4 w-4 text-cyan-300" /> AI operations</span>} subtitle="Guarded, advisory-only model calls">
              <div className="grid grid-cols-2 gap-3 p-4 text-sm">
                <div><div className="text-xs text-slate-500">Model calls</div><div className="text-lg font-semibold text-white">{d.ai.calls}</div></div>
                <div><div className="text-xs text-slate-500">Avg confidence</div><div className="text-lg font-semibold text-white">{d.ai.avg_confidence ?? "—"}</div></div>
                <div><div className="text-xs text-slate-500">Avg latency</div><div className="text-lg font-semibold text-white">{d.ai.avg_latency_ms ? `${d.ai.avg_latency_ms} ms` : "—"}</div></div>
                <div><div className="text-xs text-slate-500">Injection attempts blocked</div><div className="text-lg font-semibold text-rose-300">{d.ai.injection_flags}</div></div>
                <div className="col-span-2 flex flex-wrap gap-1.5">
                  {Object.entries(d.ai.providers as Record<string, number>).map(([p, c]) => <Pill key={p} tone={p === "heuristic" ? "amber" : "cyan"}>{p}: {c}</Pill>)}
                  {d.ai.degraded_calls > 0 && <Pill tone="amber">{d.ai.degraded_calls} degraded → fallback</Pill>}
                </div>
              </div>
            </Card>
            <Card title={<span className="flex items-center gap-2"><Bomb className="h-4 w-4 text-amber-300" /> Failure hotspots</span>} subtitle="Steps with the most retried attempts">
              <div className="space-y-2 p-4">
                {d.failure_hotspots.length === 0 && <div className="text-sm text-slate-500">No failures — try the Chaos Lab.</div>}
                {d.failure_hotspots.map((h: any) => {
                  const max = d.failure_hotspots[0].failures;
                  return (
                    <div key={h.step_id} className="flex items-center gap-3 text-xs">
                      <span className="w-32 truncate font-mono text-slate-300">{h.step_id}</span>
                      <div className="h-2 flex-1 rounded-full bg-white/[0.05]"><div className="h-full rounded-full bg-gradient-to-r from-amber-500/70 to-rose-500/70" style={{ width: `${(h.failures / max) * 100}%` }} /></div>
                      <span className="w-6 text-right font-mono text-slate-400">{h.failures}</span>
                    </div>
                  );
                })}
              </div>
            </Card>
            <Card title={<span className="flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-indigo-300" /> Templates in use</span>} subtitle="Executions per workflow template">
              <div className="space-y-2.5 p-4">
                {d.templates.length === 0 && <div className="text-sm text-slate-500">No executions yet.</div>}
                {d.templates.map((t: any) => (
                  <div key={t.template_key} className="flex items-center justify-between text-sm">
                    <Link to={`/templates/${t.template_key}`} className="text-slate-300 hover:text-indigo-300">{t.template_name}</Link>
                    <span className="font-mono text-xs text-slate-400">{t.count}</span>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <Card title="Recent executions" action={<Link to="/executions" className="text-xs text-indigo-300 hover:underline">View all →</Link>}>
            {recent.data?.items.length ? <ExecutionTable items={recent.data.items} compact /> : (
              <EmptyState icon={<Workflow className="h-5 w-5" />} title="Nothing here yet">Click “Run a demo scenario” to start your first durable workflow.</EmptyState>
            )}
          </Card>
        </div>
      )}
      <StartExecutionModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}
