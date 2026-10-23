import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Award, Gauge, PhoneCall, ShieldAlert, Smile, Timer, TrendingUp } from "lucide-react";
import { useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AgentAvatar } from "../components/agents";
import { Card, EmptyState, PageHeader, PageLoader, StatCard, Tabs } from "../components/ui";
import { DISPOSITION_META } from "../lib/agentTypes";
import { api } from "../lib/api";
import { pct } from "../lib/format";
import { useEventStream } from "../lib/useEventStream";

interface InsightsData {
  window_days: number;
  totals: Record<string, number | null>;
  by_disposition: Record<string, number>;
  by_sentiment: Record<string, number>;
  by_channel: Record<string, number>;
  daily: { date: string; conversations: number; success: number }[];
  agents: { id: string; name: string; persona: string; conversations: number; success: number; success_rate: number | null; avg_qa_score: number | null; avg_latency_ms: number | null }[];
  funnel: { contacts: number; reached: number; success: number; stages: Record<string, number> };
}

const TOOLTIP = { background: "#0f1529", border: "1px solid rgba(255,255,255,.1)", borderRadius: 8, fontSize: 12 };
const SENT_COLORS: Record<string, string> = { positive: "#34d399", neutral: "#94a3b8", negative: "#fb7185" };

export default function Insights() {
  const qc = useQueryClient();
  const [days, setDays] = useState<"7" | "14" | "30">("14");
  const q = useQuery({ queryKey: ["insights", days], queryFn: () => api<InsightsData>(`/insights?days=${days}`) });
  useEventStream((m) => {
    if (m.event === "conversation.analyzed") qc.invalidateQueries({ queryKey: ["insights"] });
  });
  const d = q.data;
  const t = d?.totals ?? {};
  const disp = Object.entries(d?.by_disposition ?? {}).map(([k, v]) => ({ key: k, name: DISPOSITION_META[k]?.label ?? k, value: v, color: DISPOSITION_META[k]?.color ?? "#64748b" })).sort((a, b) => b.value - a.value);
  const sent = Object.entries(d?.by_sentiment ?? {}).map(([k, v]) => ({ name: k, value: v, color: SENT_COLORS[k] ?? "#64748b" }));
  const funnel = d ? [
    { label: "Contacts in CRM", value: d.funnel.contacts, color: "bg-slate-400" },
    { label: "Conversations connected", value: d.funnel.reached, color: "bg-sky-400" },
    { label: "Goal reached", value: d.funnel.success, color: "bg-emerald-400" },
  ] : [];
  const fmax = Math.max(1, ...funnel.map((f) => f.value));

  return (
    <div>
      <PageHeader
        title="Conversation Insights"
        subtitle="Connect rate, outcomes, sentiment, QA and latency across every AI agent"
        icon={<Activity className="h-5 w-5" />}
        actions={<Tabs value={days} onChange={setDays} tabs={[{ id: "7", label: "7 days" }, { id: "14", label: "14 days" }, { id: "30", label: "30 days" }]} />}
      />
      {q.isLoading || !d ? <PageLoader /> : !t.conversations ? (
        <Card><EmptyState icon={<PhoneCall className="h-5 w-5" />} title="No conversations in this window">Talk to an agent or launch a campaign — insights update live.</EmptyState></Card>
      ) : (
        <>
          <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4 xl:grid-cols-7">
            <StatCard label="Conversations" value={t.conversations} icon={<PhoneCall className="h-4 w-4" />} />
            <StatCard label="Connect rate" value={pct(t.connect_rate)} hint={`${t.connected} connected`} icon={<TrendingUp className="h-4 w-4" />} tone="cyan" />
            <StatCard label="Goal conversion" value={pct(t.success_rate)} hint={`${t.success} booked / qualified / promised`} icon={<Award className="h-4 w-4" />} tone="emerald" />
            <StatCard label="Avg QA score" value={t.avg_qa_score ?? "—"} hint="deterministic rubric" icon={<Gauge className="h-4 w-4" />} tone="violet" />
            <StatCard label="Avg latency" value={t.avg_latency_ms != null ? `${t.avg_latency_ms} ms` : "—"} hint={`p95 ${t.p95_latency_ms ?? "—"} ms`} icon={<Timer className="h-4 w-4" />} tone="amber" />
            <StatCard label="Avg duration" value={t.avg_duration_s != null ? `${t.avg_duration_s}s` : "—"} icon={<Smile className="h-4 w-4" />} tone="indigo" />
            <StatCard label="Injection attempts" value={t.injection_attempts ?? 0} hint="all refused" icon={<ShieldAlert className="h-4 w-4" />} tone="rose" />
          </div>
          <div className="mb-5 grid gap-5 lg:grid-cols-[2fr_1fr]">
            <Card title="Volume & conversions">
              <div className="h-64 p-3">
                <ResponsiveContainer>
                  <AreaChart data={d.daily}>
                    <defs>
                      <linearGradient id="gv" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#818cf8" stopOpacity={0.4} /><stop offset="100%" stopColor="#818cf8" stopOpacity={0} /></linearGradient>
                      <linearGradient id="gs" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#34d399" stopOpacity={0.4} /><stop offset="100%" stopColor="#34d399" stopOpacity={0} /></linearGradient>
                    </defs>
                    <CartesianGrid stroke="rgba(255,255,255,.04)" vertical={false} />
                    <XAxis dataKey="date" tick={{ fill: "#64748b", fontSize: 11 }} tickLine={false} axisLine={false} />
                    <YAxis tick={{ fill: "#64748b", fontSize: 11 }} tickLine={false} axisLine={false} allowDecimals={false} width={30} />
                    <Tooltip contentStyle={TOOLTIP} />
                    <Area type="monotone" dataKey="conversations" name="Conversations" stroke="#818cf8" fill="url(#gv)" strokeWidth={2} />
                    <Area type="monotone" dataKey="success" name="Goal reached" stroke="#34d399" fill="url(#gs)" strokeWidth={2} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Sentiment">
              <div className="h-64 p-3">
                <ResponsiveContainer>
                  <PieChart>
                    <Pie data={sent} dataKey="value" nameKey="name" innerRadius={55} outerRadius={85} paddingAngle={2} stroke="none">{sent.map((s) => <Cell key={s.name} fill={s.color} />)}</Pie>
                    <Tooltip contentStyle={TOOLTIP} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>
          <div className="mb-5 grid gap-5 lg:grid-cols-2">
            <Card title="Outcomes">
              <div className="p-3" style={{ height: Math.max(180, disp.length * 34) }}>
                <ResponsiveContainer>
                  <BarChart data={disp} layout="vertical" margin={{ left: 20 }}>
                    <XAxis type="number" hide allowDecimals={false} />
                    <YAxis type="category" dataKey="name" width={140} tick={{ fill: "#94a3b8", fontSize: 11 }} tickLine={false} axisLine={false} />
                    <Tooltip contentStyle={TOOLTIP} cursor={{ fill: "rgba(255,255,255,.03)" }} />
                    <Bar dataKey="value" radius={[0, 4, 4, 0]}>{disp.map((x) => <Cell key={x.key} fill={x.color} />)}</Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Funnel" subtitle="From CRM to outcome">
              <div className="space-y-4 p-5">
                {funnel.map((f) => (
                  <div key={f.label}>
                    <div className="mb-1 flex justify-between text-xs"><span className="text-slate-300">{f.label}</span><span className="font-mono text-slate-400">{f.value}</span></div>
                    <div className="h-3 overflow-hidden rounded-full bg-white/[0.05]"><div className={`h-full ${f.color} transition-all duration-700`} style={{ width: `${(f.value / fmax) * 100}%` }} /></div>
                  </div>
                ))}
                <div className="flex flex-wrap gap-2 pt-2 text-[11px] text-slate-500">{Object.entries(d.funnel.stages).map(([k, v]) => <span key={k} className="rounded border border-white/10 px-1.5 py-0.5">{k}: {v}</span>)}</div>
              </div>
            </Card>
          </div>
          <Card title="Agent leaderboard">
            <table className="w-full">
              <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Agent</th><th className="table-head">Conversations</th><th className="table-head">Goal reached</th><th className="table-head">Conversion</th><th className="table-head">Avg QA</th><th className="table-head">Avg latency</th></tr></thead>
              <tbody className="divide-y divide-white/[0.04]">
                {d.agents.map((a) => (
                  <tr key={a.id}>
                    <td className="table-cell"><div className="flex items-center gap-2.5"><AgentAvatar persona={a.persona} size="sm" /><div><div className="text-slate-200">{a.persona}</div><div className="text-[11px] text-slate-500">{a.name}</div></div></div></td>
                    <td className="table-cell font-mono text-sm text-slate-300">{a.conversations}</td>
                    <td className="table-cell font-mono text-sm text-emerald-300">{a.success}</td>
                    <td className="table-cell text-sm text-slate-300">{pct(a.success_rate)}</td>
                    <td className="table-cell text-sm text-slate-300">{a.avg_qa_score ?? "—"}</td>
                    <td className="table-cell text-sm text-slate-300">{a.avg_latency_ms != null ? `${a.avg_latency_ms} ms` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
