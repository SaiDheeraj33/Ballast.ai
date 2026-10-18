import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, Clock, ExternalLink, Megaphone, Pause, PhoneCall, PhoneMissed, Play, Sparkles, Timer, Users } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { toast } from "sonner";
import { AgentAvatar, DispositionPill } from "../components/agents";
import { Button, Card, PageHeader, PageLoader, Pill, StatCard, StatusBadge, cn } from "../components/ui";
import { DISPOSITION_META, type Campaign, type Turn } from "../lib/agentTypes";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, dateTime } from "../lib/format";
import { useEventStream } from "../lib/useEventStream";
import { ProgressBar } from "./Campaigns";

const CONTACT_STATUS: Record<string, string> = {
  queued: "pending", dialing: "running", in_call: "running", retry_scheduled: "retrying", completed: "completed",
  no_answer: "skipped", voicemail: "skipped", skipped_dnc: "cancelled", failed: "failed", cancelled: "cancelled",
};

interface LiveCall { conversation_id: string; contact?: string; turns: Turn[]; status: string; updated: number }

export default function CampaignDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const { can } = useAuth();
  const [live, setLive] = useState<Record<string, LiveCall>>({});
  const q = useQuery({ queryKey: ["campaign", id], queryFn: () => api<Campaign>(`/campaigns/${id}`), refetchInterval: (s) => (s.state.data?.status === "running" ? 5000 : false) });

  useEventStream((m) => {
    if (m.data?.campaign_id !== id) return;
    if (m.event === "campaign.updated" || m.event === "conversation.analyzed") qc.invalidateQueries({ queryKey: ["campaign", id] });
    if (m.event === "conversation.turn") {
      setLive((prev) => {
        const cur = prev[m.data.conversation_id] ?? { conversation_id: m.data.conversation_id, turns: [], status: "active", updated: 0 };
        return { ...prev, [m.data.conversation_id]: { ...cur, turns: [...cur.turns, m.data.turn].slice(-6), updated: Date.now() } };
      });
    }
    if (m.event === "conversation.updated" && m.data.status !== "active") {
      setLive((prev) => (prev[m.data.conversation_id] ? { ...prev, [m.data.conversation_id]: { ...prev[m.data.conversation_id], status: m.data.status } } : prev));
      setTimeout(() => setLive((prev) => { const n = { ...prev }; delete n[m.data.conversation_id]; return n; }), 4000);
    }
  });

  if (q.isLoading || !q.data) return <PageLoader />;
  const c = q.data;
  const st = c.stats;
  const active = c.status === "running" || c.status === "paused";
  const byName = Object.fromEntries((c.contacts ?? []).filter((x) => x.conversation_id).map((x) => [x.conversation_id, x.name]));
  const pie = Object.entries(st.by_disposition ?? {}).map(([k, v]) => ({ name: DISPOSITION_META[k]?.label ?? k, value: v, color: DISPOSITION_META[k]?.color ?? "#64748b" }));
  const liveCalls = Object.values(live).sort((a, b) => b.updated - a.updated).slice(0, 4);

  async function control(action: "pause" | "resume" | "cancel") {
    try {
      await api(`/campaigns/${c.id}/${action}`, { method: "POST" });
      toast.success(action === "cancel" ? "Cancelling - calls in progress finish, the rest are skipped" : `Campaign ${action}d (signal sent to the workflow)`);
      qc.invalidateQueries({ queryKey: ["campaign", id] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <div>
      <PageHeader
        title={<span className="flex items-center gap-3">{c.name} <StatusBadge status={c.status === "paused" ? "waiting" : c.status === "running" ? "running" : c.status} /></span>}
        subtitle={<span className="flex items-center gap-2"><AgentAvatar persona={c.agent?.persona} size="sm" /> {c.agent?.persona} · {c.agent?.name} · started {ago(c.started_at)} by {c.created_by_label}</span>}
        icon={<Megaphone className="h-5 w-5" />}
        actions={
          <>
            {active && can("campaigns:run") && (c.status === "running"
              ? <Button icon={<Pause className="h-4 w-4" />} onClick={() => control("pause")}>Pause</Button>
              : <Button variant="success" icon={<Play className="h-4 w-4" />} onClick={() => control("resume")}>Resume</Button>)}
            {active && can("campaigns:run") && <Button variant="danger" icon={<Ban className="h-4 w-4" />} onClick={() => control("cancel")}>Cancel</Button>}
            {c.temporal_url && <a href={c.temporal_url} target="_blank" rel="noreferrer"><Button icon={<ExternalLink className="h-4 w-4" />}>Temporal</Button></a>}
          </>
        }
      />
      {st.waiting_for_window && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-sm text-amber-200">
          <Clock className="h-4 w-4" /> Outside the calling window — the workflow is sleeping on a durable timer until {dateTime(st.window_opens_at)}.
        </div>
      )}
      <Card className="mb-5 p-5">
        <div className="mb-2 flex items-center justify-between text-xs text-slate-400"><span>{st.done ?? 0} of {st.total ?? 0} contacts done</span><span>{c.live ? `${c.live.in_flight} on the line · ${c.live.queued} queued${c.live.paused ? " · paused" : ""}` : ""}</span></div>
        <ProgressBar stats={st} />
      </Card>
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-5">
        <StatCard label="Contacts" value={st.total ?? 0} icon={<Users className="h-4 w-4" />} />
        <StatCard label="Calls placed" value={st.calls_placed ?? 0} hint="incl. retries" icon={<PhoneCall className="h-4 w-4" />} tone="cyan" />
        <StatCard label="Connected" value={st.connected ?? 0} hint={st.calls_placed ? `${Math.round(((st.connected ?? 0) / st.calls_placed) * 100)}% connect rate` : undefined} icon={<PhoneMissed className="h-4 w-4" />} tone="violet" />
        <StatCard label="Goal reached" value={st.success ?? 0} hint="booked / qualified / promised" icon={<Sparkles className="h-4 w-4" />} tone="emerald" />
        <StatCard label="Avg call" value={st.avg_duration_s ? `${st.avg_duration_s}s` : "—"} icon={<Timer className="h-4 w-4" />} tone="amber" />
      </div>
      <div className="mb-5 grid gap-5 lg:grid-cols-[1fr_340px]">
        <Card title={<span className="flex items-center gap-2"><span className={cn("h-2 w-2 rounded-full", liveCalls.length ? "animate-pulseRing bg-emerald-400" : "bg-slate-600")} /> On the line now</span>} subtitle="Live transcripts streamed from the dialer workers">
          {liveCalls.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500">{active ? "Waiting for the next call to connect…" : "No live calls."}</div>
          ) : (
            <div className="grid gap-3 p-4 md:grid-cols-2">
              {liveCalls.map((lc) => (
                <Link key={lc.conversation_id} to={`/conversations/${lc.conversation_id}`} className={cn("rounded-lg border p-3 transition hover:border-white/20", lc.status === "active" ? "border-emerald-500/20 bg-emerald-500/[0.03]" : "border-white/[0.06] opacity-70")}>
                  <div className="mb-2 flex items-center justify-between text-xs"><span className="flex items-center gap-1.5 font-medium text-slate-200"><AgentAvatar persona={c.agent?.persona} size="sm" speaking={lc.status === "active"} /> {byName[lc.conversation_id] ?? "Calling…"}</span><span className="capitalize text-slate-500">{lc.status.replace("_", " ")}</span></div>
                  <div className="space-y-1">
                    {lc.turns.filter((t) => t.role !== "tool" || t.text !== "update_contact").slice(-4).map((t) => (
                      <div key={t.seq} className={cn("truncate text-[11.5px]", t.role === "agent" ? "text-slate-300" : t.role === "user" ? "text-indigo-200" : "font-mono text-[10.5px] text-cyan-300/80")}>
                        <span className="mr-1 text-slate-500">{t.role === "agent" ? c.agent?.persona : t.role === "user" ? "Customer" : "⚙"}:</span>{t.text}
                      </div>
                    ))}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </Card>
        <Card title="Outcomes">
          {pie.length ? (
            <div className="p-3">
              <ResponsiveContainer width="100%" height={180}>
                <PieChart>
                  <Pie data={pie} dataKey="value" nameKey="name" innerRadius={48} outerRadius={78} paddingAngle={2} stroke="none">
                    {pie.map((p) => <Cell key={p.name} fill={p.color} />)}
                  </Pie>
                  <Tooltip contentStyle={{ background: "#0f1529", border: "1px solid rgba(255,255,255,.1)", borderRadius: 8, fontSize: 12 }} />
                </PieChart>
              </ResponsiveContainer>
              <div className="space-y-1 px-2">
                {pie.map((p) => <div key={p.name} className="flex items-center justify-between text-xs"><span className="flex items-center gap-2 text-slate-300"><span className="h-2 w-2 rounded-full" style={{ background: p.color }} />{p.name}</span><span className="font-mono text-slate-400">{p.value}</span></div>)}
              </div>
            </div>
          ) : <div className="p-8 text-center text-sm text-slate-500">Outcomes appear as calls finish.</div>}
        </Card>
      </div>
      <Card title="Contacts">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Contact</th><th className="table-head">Persona (simulated)</th><th className="table-head">Status</th><th className="table-head">Attempts</th><th className="table-head">Outcome</th><th className="table-head">Updated</th></tr></thead>
            <tbody className="divide-y divide-white/[0.04]">
              {c.contacts?.map((x) => (
                <tr key={x.contact_id} className="hover:bg-white/[0.02]">
                  <td className="table-cell"><div className="text-slate-200">{x.name}</div><div className="font-mono text-[11px] text-slate-500">{x.phone}</div></td>
                  <td className="table-cell">{x.persona ? <Pill>{x.persona.replace(/_/g, " ")}</Pill> : "—"}</td>
                  <td className="table-cell"><StatusBadge status={CONTACT_STATUS[x.status] ?? x.status} /><span className="ml-1.5 text-[11px] text-slate-500">{x.status.replace(/_/g, " ")}{x.next_attempt_at && x.status === "retry_scheduled" ? ` · next ${ago(x.next_attempt_at)}` : ""}</span></td>
                  <td className="table-cell font-mono text-xs text-slate-400">{x.attempts}</td>
                  <td className="table-cell">{x.conversation_id ? <Link to={`/conversations/${x.conversation_id}`}><DispositionPill value={x.disposition} /></Link> : <DispositionPill value={x.disposition} />}</td>
                  <td className="table-cell text-xs text-slate-500">{ago(x.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
