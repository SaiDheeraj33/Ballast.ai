import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bot, Gauge, Headphones, Languages, PhoneCall, Sparkles, Timer, Wrench } from "lucide-react";
import { Link } from "react-router-dom";
import { AgentAvatar } from "../components/agents";
import { Card, PageHeader, PageLoader, Pill } from "../components/ui";
import type { Agent } from "../lib/agentTypes";
import { api } from "../lib/api";
import { pct } from "../lib/format";

const USE_CASE_TONE: Record<string, string> = { lead_qualification: "indigo", appointment_scheduling: "emerald", collections: "amber", support: "cyan" };

export default function Agents() {
  const q = useQuery({ queryKey: ["agents"], queryFn: () => api<{ items: Agent[] }>("/agents"), refetchInterval: 15000 });
  return (
    <div>
      <PageHeader
        title="AI Agents"
        subtitle="Voice & chat agents that talk to customers and act through allow-listed tools — the model understands, the policy acts"
        icon={<Bot className="h-5 w-5" />}
      />
      {q.isLoading ? (
        <PageLoader />
      ) : (
        <div className="grid gap-5 lg:grid-cols-3">
          {q.data?.items.map((a) => (
            <Link key={a.id} to={`/agents/${a.key}`} className="group">
              <Card className="relative h-full overflow-hidden transition group-hover:border-white/15 group-hover:bg-ink-850/80">
                <div className="pointer-events-none absolute -right-16 -top-16 h-48 w-48 rounded-full bg-gradient-to-br from-indigo-500/10 to-transparent blur-2xl" />
                <div className="p-5">
                  <div className="flex items-start gap-4">
                    <AgentAvatar persona={a.persona} size="lg" speaking={(a.stats.active ?? 0) > 0} />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <div className="text-lg font-semibold text-white">{a.persona}</div>
                        {(a.stats.active ?? 0) > 0 && <Pill tone="emerald"><span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" /> {a.stats.active} live</Pill>}
                      </div>
                      <div className="text-sm text-slate-300">{a.name}</div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        <Pill tone={USE_CASE_TONE[a.use_case] ?? "slate"}>{a.use_case_label}</Pill>
                        <Pill><Languages className="h-3 w-3" /> {a.language}</Pill>
                        <Pill>v{a.version}</Pill>
                      </div>
                    </div>
                  </div>
                  <p className="mt-4 line-clamp-3 text-sm text-slate-400">{a.description}</p>
                  <div className="mt-4 flex flex-wrap gap-1.5">
                    {a.config.tools.slice(0, 6).map((t) => <span key={t} className="inline-flex items-center gap-1 rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10.5px] text-slate-400"><Wrench className="h-2.5 w-2.5" />{t}</span>)}
                    {a.config.tools.length > 6 && <span className="text-[11px] text-slate-500">+{a.config.tools.length - 6}</span>}
                  </div>
                </div>
                <div className="grid grid-cols-3 border-t border-white/[0.06] text-center">
                  <div className="px-2 py-3"><div className="flex items-center justify-center gap-1 text-[11px] text-slate-500"><PhoneCall className="h-3 w-3" /> Calls</div><div className="mt-0.5 font-semibold text-white">{a.stats.conversations ?? 0}</div></div>
                  <div className="border-x border-white/[0.06] px-2 py-3"><div className="flex items-center justify-center gap-1 text-[11px] text-slate-500"><Gauge className="h-3 w-3" /> Success</div><div className="mt-0.5 font-semibold text-white">{a.stats.success_rate != null ? pct(a.stats.success_rate) : "—"}</div></div>
                  <div className="px-2 py-3"><div className="flex items-center justify-center gap-1 text-[11px] text-slate-500"><Timer className="h-3 w-3" /> Latency</div><div className="mt-0.5 font-semibold text-white">{a.stats.avg_latency_ms != null ? `${a.stats.avg_latency_ms} ms` : "—"}</div></div>
                </div>
                <div className="flex items-center justify-between border-t border-white/[0.06] px-5 py-3 text-sm">
                  <span className="flex items-center gap-1.5 text-indigo-300"><Headphones className="h-4 w-4" /> Talk to {a.persona}</span>
                  <ArrowRight className="h-4 w-4 text-slate-500 transition group-hover:translate-x-0.5 group-hover:text-slate-300" />
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}
      <Card className="mt-6 p-5">
        <div className="flex items-start gap-3">
          <Sparkles className="mt-0.5 h-5 w-5 shrink-0 text-violet-300" />
          <div className="text-sm text-slate-400">
            <span className="font-medium text-slate-200">How these agents stay safe in regulated industries.</span> An LLM (or deterministic NLU when the model
            is down) interprets each utterance; every extracted value is re-validated and grounded against what the caller said. A deterministic dialog
            policy decides which tool runs — qualification, insurance checks, bookings and payment promises are never model decisions. Answers come only from
            the knowledge base, with citations. Banned phrases are blocked before they are spoken, opt-outs go straight to the do-not-call list, and
            everything after hang-up runs as a durable Temporal workflow.
          </div>
        </div>
      </Card>
    </div>
  );
}
