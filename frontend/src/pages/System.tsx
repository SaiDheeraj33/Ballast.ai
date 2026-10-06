import { useQuery } from "@tanstack/react-query";
import { Activity, Bot, Cpu, Database, ExternalLink, Network, Server, Workflow } from "lucide-react";
import { Card, PageHeader, PageLoader, Pill } from "../components/ui";
import { api } from "../lib/api";
import { ago } from "../lib/format";

const ICONS: Record<string, any> = { api: Server, database: Database, redis: Network, temporal: Workflow, sandbox_systems: Cpu, llm: Bot };
const LABELS: Record<string, string> = { api: "API", database: "PostgreSQL", redis: "Redis", temporal: "Temporal", sandbox_systems: "Sandbox systems", llm: "LLM provider" };

export default function System() {
  const q = useQuery({ queryKey: ["system"], queryFn: () => api<any>("/system/status"), refetchInterval: 5000 });
  const d = q.data;
  return (
    <>
      <PageHeader
        icon={<Activity className="h-5 w-5" />}
        title="System health"
        subtitle="Component status and the live worker fleet polling Temporal task queues."
        actions={d && <a href={d.temporal_ui_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-2 text-sm text-slate-200 hover:bg-white/[0.08]"><ExternalLink className="h-4 w-4" /> Open Temporal UI</a>}
      />
      {!d ? <PageLoader /> : (
        <div className="space-y-5">
          <div className="grid gap-4 md:grid-cols-3 xl:grid-cols-6">
            {Object.entries(d.components as Record<string, any>).map(([k, c]) => {
              const Icon = ICONS[k] ?? Server;
              const ok = k === "llm" ? c.reachable : c.ok;
              return (
                <div key={k} className="card p-4">
                  <div className="flex items-center justify-between"><Icon className="h-4 w-4 text-slate-400" /><span className={`h-2.5 w-2.5 rounded-full ${ok ? "bg-emerald-400 shadow-[0_0_10px_rgba(52,211,153,.6)]" : "bg-amber-400"}`} /></div>
                  <div className="mt-3 text-sm font-semibold text-white">{LABELS[k] ?? k}</div>
                  <div className="mt-0.5 text-xs text-slate-500">
                    {k === "llm" ? `${c.provider} · ${c.model}${c.reachable ? "" : " (unreachable → fallback)"}` : ok ? (c.latency_ms !== undefined ? `${c.latency_ms} ms` : c.version ?? "ok") : c.error}
                  </div>
                </div>
              );
            })}
          </div>
          {d.components.llm && !d.components.llm.reachable && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-100">
              The LLM is not reachable, so AI steps run on the deterministic fallback (marked <b>degraded</b>, which lowers confidence and routes borderline cases to humans).
              Start it with <code className="kbd">docker compose --profile ollama up -d</code>.
            </div>
          )}
          <div className="grid gap-5 lg:grid-cols-3">
            {Object.entries(d.workers as Record<string, any>).map(([k, w]) => (
              <Card key={k} title={k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} subtitle={<span className="font-mono">{w.queue}</span>} action={<Pill tone={w.pollers.length ? "emerald" : "rose"}>{w.pollers.length} online</Pill>}>
                <div className="divide-y divide-white/[0.04]">
                  {w.pollers.length === 0 && <div className="p-4 text-sm text-slate-500">No workers polling. Work queues durably until one comes back.</div>}
                  {w.pollers.map((p: any) => (
                    <div key={p.identity} className="flex items-center justify-between px-4 py-2.5 text-xs">
                      <span className="flex items-center gap-2 font-mono text-slate-300"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />{p.identity}</span>
                      <span className="text-slate-500">{ago(p.last_access)}</span>
                    </div>
                  ))}
                </div>
              </Card>
            ))}
          </div>
          <Card title="Runtime configuration">
            <div className="grid gap-x-8 gap-y-2 p-4 text-sm md:grid-cols-2">
              <div className="flex justify-between"><span className="text-slate-500">LLM provider</span><span className="font-mono text-slate-200">{d.config.llm_provider}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Fallback</span><span className="font-mono text-slate-200">{d.config.llm_fallback}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Ollama model</span><span className="font-mono text-slate-200">{d.config.ollama_model ?? "—"}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">Task queues</span><span className="font-mono text-slate-200">{d.config.task_queues.main} · {d.config.task_queues.ai}</span></div>
              <div className="flex justify-between"><span className="text-slate-500">API version</span><span className="font-mono text-slate-200">{d.components.api.version} ({d.components.api.env})</span></div>
              <div className="flex justify-between"><span className="text-slate-500">API docs</span><a className="font-mono text-indigo-300 hover:underline" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a></div>
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
