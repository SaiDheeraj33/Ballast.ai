import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Megaphone, Plus, Rocket } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { AgentAvatar } from "../components/agents";
import { Button, Card, EmptyState, Modal, PageHeader, PageLoader, StatusBadge, Toggle } from "../components/ui";
import type { Agent, Campaign, Contact } from "../lib/agentTypes";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import { useEventStream } from "../lib/useEventStream";

const SEGMENT_FOR_AGENT: Record<string, string> = { "loan-qualifier": "loan-leads", "clinic-front-desk": "patients", "emi-reminder": "emi-due" };
const CAMPAIGN_STATUS: Record<string, string> = { running: "running", paused: "waiting", completed: "completed", cancelled: "cancelled", draft: "pending", failed: "failed" };

export function ProgressBar({ stats }: { stats: Campaign["stats"] }) {
  const total = stats.total || 0;
  const by = stats.by_status || {};
  const parts = [
    { k: "completed", c: "bg-emerald-400" },
    { k: "no_answer", c: "bg-slate-500" },
    { k: "voicemail", c: "bg-slate-600" },
    { k: "in_call", c: "bg-sky-400 animate-pulse" },
    { k: "dialing", c: "bg-sky-300 animate-pulse" },
    { k: "retry_scheduled", c: "bg-amber-400" },
    { k: "skipped_dnc", c: "bg-rose-400/60" },
    { k: "failed", c: "bg-rose-500" },
    { k: "cancelled", c: "bg-slate-700" },
  ];
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
      {total > 0 && parts.map((p) => (by[p.k] ? <div key={p.k} className={p.c} style={{ width: `${(by[p.k] / total) * 100}%` }} title={`${p.k}: ${by[p.k]}`} /> : null))}
    </div>
  );
}

function NewCampaign({ open, onClose }: { open: boolean; onClose: () => void }) {
  const navigate = useNavigate();
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => api<{ items: Agent[] }>("/agents"), enabled: open });
  const contacts = useQuery({ queryKey: ["contacts", "all"], queryFn: () => api<{ items: Contact[]; segments: string[] }>("/contacts?limit=500"), enabled: open });
  const [agentKey, setAgentKey] = useState("loan-qualifier");
  const [segment, setSegment] = useState("loan-leads");
  const [name, setName] = useState("Business loan leads - follow-up");
  const [s, setS] = useState({ concurrency: 3, max_attempts: 2, retry_delay_s: 30, pace_s: 0.6, respect_calling_hours: false, window_start_hour: 9, window_end_hour: 21 });
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (SEGMENT_FOR_AGENT[agentKey]) setSegment(SEGMENT_FOR_AGENT[agentKey]);
    const a = agents.data?.items.find((x) => x.key === agentKey);
    if (a) setName(`${a.name} - ${new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short" })}`);
  }, [agentKey, agents.data]);
  const audience = contacts.data?.items.filter((c) => !segment || c.segment === segment) ?? [];
  const dnc = audience.filter((c) => c.dnc).length;

  async function launch() {
    setBusy(true);
    try {
      const c = await api<Campaign>("/campaigns", { body: { name, agent_id: agentKey, segment: segment || null, stages: segment ? [] : ["new", "contacted", "qualified"], settings: s } });
      toast.success("Campaign launched — the dialer is a durable Temporal workflow");
      onClose();
      navigate(`/campaigns/${c.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="New outbound campaign" footer={<Button variant="primary" loading={busy} icon={<Rocket className="h-4 w-4" />} onClick={launch} disabled={!audience.length}>Launch {audience.length - dnc} calls</Button>}>
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <div className="col-span-2"><label className="label">Name</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div><label className="label">Agent</label>
            <select className="input" value={agentKey} onChange={(e) => setAgentKey(e.target.value)}>
              {agents.data?.items.map((a) => <option key={a.id} value={a.key}>{a.persona} — {a.name}</option>)}
            </select>
          </div>
          <div><label className="label">Audience (segment)</label>
            <select className="input" value={segment} onChange={(e) => setSegment(e.target.value)}>
              <option value="">All open contacts</option>
              {contacts.data?.segments.map((sg) => <option key={sg}>{sg}</option>)}
            </select>
          </div>
        </div>
        <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3 text-xs text-slate-400">
          {audience.length} contacts{dnc ? ` · ${dnc} on the do-not-call list will be skipped` : ""}. Each contact gets its own <span className="font-mono text-slate-300">CallWorkflow</span> — retries for no-answer use durable timers, and a worker crash mid-call redials cleanly without duplicating bookings or SMS.
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div><label className="label">Concurrent calls ({s.concurrency})</label><input type="range" min={1} max={10} value={s.concurrency} onChange={(e) => setS({ ...s, concurrency: Number(e.target.value) })} className="w-full accent-indigo-400" /></div>
          <div><label className="label">Attempts per contact ({s.max_attempts})</label><input type="range" min={1} max={5} value={s.max_attempts} onChange={(e) => setS({ ...s, max_attempts: Number(e.target.value) })} className="w-full accent-indigo-400" /></div>
          <div><label className="label">Retry no-answer after (s)</label><input type="number" className="input" value={s.retry_delay_s} onChange={(e) => setS({ ...s, retry_delay_s: Number(e.target.value) })} /></div>
          <div><label className="label">Simulated speaking pace (s / turn)</label><input type="number" step={0.1} className="input" value={s.pace_s} onChange={(e) => setS({ ...s, pace_s: Number(e.target.value) })} /></div>
          <label className="col-span-2 flex items-center gap-2 text-xs text-slate-300">
            <Toggle checked={s.respect_calling_hours} onChange={(v) => setS({ ...s, respect_calling_hours: v })} /> Only call between
            <input type="number" className="input !w-16 !py-1" value={s.window_start_hour} onChange={(e) => setS({ ...s, window_start_hour: Number(e.target.value) })} />:00 and
            <input type="number" className="input !w-16 !py-1" value={s.window_end_hour} onChange={(e) => setS({ ...s, window_end_hour: Number(e.target.value) })} />:00 local time (e.g. TRAI 9 AM-9 PM)
          </label>
        </div>
        <p className="text-[11px] text-slate-500">Calls are placed to simulated customers whose personas (busy, opts out, tries prompt injection, never answers…) make every edge case observable — no telephony bill.</p>
      </div>
    </Modal>
  );
}

export default function Campaigns() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["campaigns"], queryFn: () => api<{ items: Campaign[] }>("/campaigns") });
  useEventStream((m) => {
    if (m.event === "campaign.updated") qc.invalidateQueries({ queryKey: ["campaigns"] });
  });
  return (
    <div>
      <PageHeader
        title="Campaigns"
        subtitle="Outbound AI calling at scale — bounded concurrency, retries, calling windows, pause / resume, all durable"
        icon={<Megaphone className="h-5 w-5" />}
        actions={can("campaigns:run") && <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setOpen(true)}>New campaign</Button>}
      />
      <Card>
        {q.isLoading ? <PageLoader /> : !q.data?.items.length ? (
          <EmptyState icon={<Megaphone className="h-5 w-5" />} title="No campaigns yet">Launch one to watch an AI agent work through a contact list in real time.</EmptyState>
        ) : (
          <table className="w-full">
            <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Campaign</th><th className="table-head">Agent</th><th className="table-head">Status</th><th className="table-head w-64">Progress</th><th className="table-head">Success</th><th className="table-head">Created</th></tr></thead>
            <tbody className="divide-y divide-white/[0.04]">
              {q.data.items.map((c) => (
                <tr key={c.id} className="cursor-pointer hover:bg-white/[0.02]" onClick={() => navigate(`/campaigns/${c.id}`)}>
                  <td className="table-cell"><div className="text-slate-200">{c.name}</div><div className="text-[11px] text-slate-500">by {c.created_by_label}{c.settings?.kind === "single_call" ? " · single call" : ""}</div></td>
                  <td className="table-cell"><div className="flex items-center gap-2"><AgentAvatar persona={c.agent?.persona} size="sm" speaking={c.status === "running"} /><span className="text-sm text-slate-300">{c.agent?.persona}</span></div></td>
                  <td className="table-cell"><StatusBadge status={CAMPAIGN_STATUS[c.status] ?? c.status} /> <span className="text-[11px] capitalize text-slate-500">{c.status === "paused" ? "paused" : ""}</span></td>
                  <td className="table-cell"><ProgressBar stats={c.stats} /><div className="mt-1 text-[11px] text-slate-500">{c.stats.done ?? 0}/{c.stats.total ?? 0} done{c.stats.in_progress ? ` · ${c.stats.in_progress} on call` : ""}</div></td>
                  <td className="table-cell font-semibold text-emerald-300">{c.stats.success ?? 0}</td>
                  <td className="table-cell whitespace-nowrap text-xs text-slate-500">{ago(c.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <NewCampaign open={open} onClose={() => setOpen(false)} />
    </div>
  );
}
