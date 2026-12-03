import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, CalendarCheck, Columns3, Contact as ContactIcon, Mail, MessageSquare, PhoneCall, Plus, Rows3, Upload, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { DispositionPill, SentimentPill } from "../components/agents";
import { Button, Card, Modal, PageHeader, PageLoader, Pill, Tabs, Toggle, cn } from "../components/ui";
import { prettyValue, type Agent, type Contact, type ContactDetail } from "../lib/agentTypes";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, agoShort } from "../lib/format";
import { useEventStream } from "../lib/useEventStream";

const STAGE_META: Record<string, { label: string; tone: string; bar: string }> = {
  new: { label: "New", tone: "slate", bar: "bg-slate-400" },
  contacted: { label: "Contacted", tone: "cyan", bar: "bg-cyan-400" },
  qualified: { label: "Qualified", tone: "indigo", bar: "bg-indigo-400" },
  appointment: { label: "Appointment", tone: "violet", bar: "bg-violet-400" },
  won: { label: "Won", tone: "emerald", bar: "bg-emerald-400" },
  lost: { label: "Lost", tone: "rose", bar: "bg-rose-400" },
};
const AGENT_FOR_SEGMENT: Record<string, string> = { "loan-leads": "loan-qualifier", patients: "clinic-front-desk", "emi-due": "emi-reminder" };

function Score({ value }: { value: number }) {
  const color = value >= 70 ? "bg-emerald-400" : value >= 40 ? "bg-amber-400" : "bg-slate-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-10 overflow-hidden rounded-full bg-white/[0.08]"><div className={cn("h-full", color)} style={{ width: `${value}%` }} /></div>
      <span className="font-mono text-xs text-slate-400">{value}</span>
    </div>
  );
}

function Drawer({ id, onClose }: { id: string; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["contact", id], queryFn: () => api<ContactDetail>(`/contacts/${id}`) });
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => api<{ items: Agent[] }>("/agents") });
  const [agentKey, setAgentKey] = useState("");
  useEffect(() => {
    if (q.data) setAgentKey(AGENT_FOR_SEGMENT[q.data.segment ?? ""] ?? agents.data?.items[0]?.key ?? "");
  }, [q.data, agents.data]);
  useEventStream((m) => {
    if (m.event === "conversation.analyzed" || m.event === "contact.updated") qc.invalidateQueries({ queryKey: ["contact", id] });
  });
  const c = q.data;

  async function patch(body: Record<string, any>) {
    try {
      await api(`/contacts/${id}`, { method: "PATCH", body });
      qc.invalidateQueries({ queryKey: ["contact", id] });
      qc.invalidateQueries({ queryKey: ["contacts"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function callNow() {
    try {
      const r = await api<{ campaign_id: string }>(`/contacts/${id}/call`, { body: { agent_id: agentKey } });
      toast.success("AI call started");
      navigate(`/campaigns/${r.campaign_id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/40 backdrop-blur-[2px]" onMouseDown={onClose}>
      <div className="h-full w-full max-w-xl animate-fadeIn overflow-y-auto border-l border-white/10 bg-ink-900" onMouseDown={(e) => e.stopPropagation()}>
        {!c ? <PageLoader /> : (
          <>
            <div className="flex items-start justify-between border-b border-white/[0.06] p-5">
              <div>
                <div className="text-lg font-semibold text-white">{c.name}</div>
                <div className="mt-0.5 text-sm text-slate-400">{c.company ?? c.segment ?? ""}</div>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <Pill tone={STAGE_META[c.stage]?.tone}>{STAGE_META[c.stage]?.label ?? c.stage}</Pill>
                  {c.dnc && <Pill tone="rose"><Ban className="h-3 w-3" /> Do not call</Pill>}
                  {c.persona && <Pill>persona: {c.persona.replace(/_/g, " ")}</Pill>}
                  {c.tags.map((t) => <Pill key={t}>{t}</Pill>)}
                </div>
              </div>
              <button onClick={onClose} className="rounded-md p-1 text-slate-400 hover:bg-white/10"><X className="h-4 w-4" /></button>
            </div>
            <div className="space-y-5 p-5">
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div className="flex items-center gap-2 text-slate-300"><PhoneCall className="h-4 w-4 text-slate-500" /> {c.phone}</div>
                <div className="flex items-center gap-2 truncate text-slate-300"><Mail className="h-4 w-4 text-slate-500" /> {c.email ?? "—"}</div>
                <div><div className="label">Lead score</div><Score value={c.score} /></div>
                <div><div className="label">Stage</div>
                  <select className="input !py-1 text-xs" value={c.stage} disabled={!can("contacts:write")} onChange={(e) => patch({ stage: e.target.value })}>
                    {Object.entries(STAGE_META).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                  </select>
                </div>
              </div>
              {c.next_action && (
                <div className="rounded-lg border border-indigo-400/20 bg-indigo-500/[0.06] p-3 text-sm">
                  <div className="label !mb-1">Next action</div>
                  <div className="text-slate-200">{c.next_action.type === "callback" ? `Call back ${prettyValue(c.next_action.due_at)}` : `Human follow-up · ${c.next_action.queue}`}</div>
                  <div className="text-xs text-slate-500">{String(c.next_action.reason ?? "").replace(/_/g, " ")}</div>
                </div>
              )}
              {can("campaigns:run") && (
                <div className="flex gap-2">
                  <select className="input" value={agentKey} onChange={(e) => setAgentKey(e.target.value)}>
                    {agents.data?.items.map((a) => <option key={a.id} value={a.key}>{a.persona} — {a.name}</option>)}
                  </select>
                  <Button variant="primary" icon={<PhoneCall className="h-4 w-4" />} disabled={c.dnc || !agentKey} onClick={callNow}>Call now with AI</Button>
                </div>
              )}
              {can("contacts:write") && <label className="flex items-center gap-2 text-xs text-slate-400"><Toggle checked={c.dnc} onChange={(v) => patch({ dnc: v })} /> Do-not-call (campaigns skip this contact)</label>}
              {Object.keys(c.collected).length > 0 && (
                <div>
                  <div className="label">Captured by AI agents</div>
                  <div className="divide-y divide-white/[0.04] rounded-lg border border-white/[0.06]">
                    {Object.entries(c.collected).map(([k, v]) => <div key={k} className="flex justify-between px-3 py-1.5 text-xs"><span className="text-slate-400">{k.replace(/_/g, " ")}</span><span className="text-slate-200">{prettyValue(v)}</span></div>)}
                  </div>
                </div>
              )}
              {c.appointments.length > 0 && (
                <div>
                  <div className="label">Appointments</div>
                  {c.appointments.map((a) => <div key={a.id} className="flex items-center gap-2 py-1 text-sm text-slate-300"><CalendarCheck className="h-4 w-4 text-emerald-400" /> {prettyValue(a.starts_at)} · {a.resource} <Pill tone={a.status === "booked" ? "emerald" : "slate"}>{a.status}</Pill></div>)}
                </div>
              )}
              <div>
                <div className="label">Conversations</div>
                {c.conversations.length ? c.conversations.map((cv) => (
                  <Link key={cv.id} to={`/conversations/${cv.id}`} className="mb-2 block rounded-lg border border-white/[0.06] p-3 hover:border-white/15">
                    <div className="flex items-center justify-between text-xs"><span className="text-slate-300">{cv.agent} · {cv.channel.replace("_", " ")}</span><span className="text-slate-500">{ago(cv.started_at)}</span></div>
                    <div className="mt-1.5 flex gap-1.5"><DispositionPill value={cv.disposition ?? (cv.status !== "completed" ? cv.status : null)} /><SentimentPill value={cv.sentiment} /></div>
                    {cv.summary && <div className="mt-1.5 line-clamp-2 text-xs text-slate-400">{cv.summary}</div>}
                  </Link>
                )) : <div className="text-sm text-slate-500">No conversations yet.</div>}
              </div>
              <div>
                <div className="label">Timeline</div>
                <div className="relative space-y-3 border-l border-white/10 pl-4">
                  {c.timeline.map((t) => (
                    <div key={t.id} className="relative">
                      <span className={cn("absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-ink-900", t.type.startsWith("call") ? "bg-sky-400" : t.type.startsWith("appointment") ? "bg-emerald-400" : t.type.startsWith("compliance") ? "bg-rose-400" : t.type.startsWith("workflow") ? "bg-violet-400" : "bg-slate-500")} />
                      <div className="text-sm text-slate-200">{t.title}</div>
                      {t.data?.summary && <div className="text-xs text-slate-500">{t.data.summary}</div>}
                      <div className="text-[11px] text-slate-600">{ago(t.created_at)}{t.data?.execution_id ? <> · <Link className="text-indigo-300" to={`/executions/${t.data.execution_id}`}>workflow</Link></> : null}</div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function Pipeline({ items, onOpen }: { items: Contact[]; onOpen: (id: string) => void }) {
  const qc = useQueryClient();
  const { can } = useAuth();
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  async function move(id: string, stage: string) {
    const c = items.find((x) => x.id === id);
    if (!c || c.stage === stage) return;
    qc.setQueriesData({ queryKey: ["contacts"] }, (old: any) => old?.items ? { ...old, items: old.items.map((x: Contact) => (x.id === id ? { ...x, stage } : x)) } : old);
    try {
      await api(`/contacts/${id}`, { method: "PATCH", body: { stage } });
    } catch (e) {
      toast.error(errorMessage(e));
    }
    qc.invalidateQueries({ queryKey: ["contacts"] });
  }
  return (
    <div className="grid grid-flow-col gap-3 overflow-x-auto pb-2 lg:grid-flow-row lg:grid-cols-6">
      {Object.entries(STAGE_META).map(([stage, meta]) => {
        const col = items.filter((c) => c.stage === stage);
        return (
          <div
            key={stage}
            onDragOver={(e) => { if (can("contacts:write")) { e.preventDefault(); setOver(stage); } }}
            onDragLeave={() => setOver(null)}
            onDrop={() => { if (dragging) move(dragging, stage); setDragging(null); setOver(null); }}
            className={cn("min-w-[200px] rounded-xl border lg:min-w-0 bg-ink-900/50 p-2 transition", over === stage ? "border-indigo-400/50 bg-indigo-500/[0.06]" : "border-white/[0.06]")}
          >
            <div className="mb-2 flex items-center justify-between px-1.5 pt-1">
              <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-300"><span className={cn("h-2 w-2 rounded-full", meta.bar)} />{meta.label}</span>
              <span className="text-xs text-slate-500">{col.length}</span>
            </div>
            <div className="space-y-2">
              {col.map((c) => (
                <div key={c.id} draggable={can("contacts:write")} onDragStart={() => setDragging(c.id)} onClick={() => onOpen(c.id)} className="cursor-pointer rounded-lg border border-white/[0.07] bg-ink-850 p-2.5 shadow-sm transition hover:border-white/20">
                  <div className="flex items-center justify-between"><span className="truncate text-sm text-slate-100">{c.name}</span>{c.dnc && <Ban className="h-3.5 w-3.5 text-rose-400" />}</div>
                  <div className="truncate text-[11px] text-slate-500">{c.company ?? c.segment}</div>
                  <div className="mt-2 flex items-center justify-between gap-2"><Score value={c.score} />{c.last_contacted_at && <span className="shrink-0 whitespace-nowrap font-mono text-[10px] text-slate-500" title={ago(c.last_contacted_at)}>{agoShort(c.last_contacted_at)}</span>}</div>
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function Contacts() {
  const qc = useQueryClient();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const [view, setView] = useState<"table" | "pipeline">("pipeline");
  const [search, setSearch] = useState("");
  const [segment, setSegment] = useState("");
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [form, setForm] = useState({ name: "", phone: "", email: "", company: "", segment: "" });
  const [file, setFile] = useState<File | null>(null);
  const q = useQuery({ queryKey: ["contacts", search, segment], queryFn: () => api<{ items: Contact[]; segments: string[] }>(`/contacts?limit=500${search ? `&q=${encodeURIComponent(search)}` : ""}${segment ? `&segment=${segment}` : ""}`) });
  useEventStream((m) => {
    if (m.event === "conversation.analyzed" || m.event === "contact.updated") qc.invalidateQueries({ queryKey: ["contacts"] });
  });
  const open = params.get("open");
  const items = q.data?.items ?? [];
  const stats = useMemo(() => ({ total: items.length, hot: items.filter((c) => c.score >= 70).length, dnc: items.filter((c) => c.dnc).length }), [items]);

  async function create() {
    try {
      await api("/contacts", { body: { ...form, email: form.email || null, company: form.company || null, segment: form.segment || null } });
      toast.success("Contact created");
      setCreating(false);
      setForm({ name: "", phone: "", email: "", company: "", segment: "" });
      qc.invalidateQueries({ queryKey: ["contacts"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }
  async function importCsv() {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await api<{ created: number; skipped_duplicates: number; errors: any[] }>("/contacts/import", { form: fd, method: "POST" });
      toast.success(`Imported ${r.created}, skipped ${r.skipped_duplicates} duplicates${r.errors.length ? `, ${r.errors.length} invalid rows` : ""}`);
      setImporting(false);
      qc.invalidateQueries({ queryKey: ["contacts"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <div>
      <PageHeader
        title="Contacts & Pipeline"
        subtitle={`AI-native CRM — agents write back every call · ${stats.total} contacts · ${stats.hot} hot · ${stats.dnc} do-not-call`}
        icon={<ContactIcon className="h-5 w-5" />}
        actions={
          <>
            <Tabs value={view} onChange={setView} tabs={[{ id: "pipeline", label: <span className="flex items-center gap-1"><Columns3 className="h-3.5 w-3.5" /> Pipeline</span> }, { id: "table", label: <span className="flex items-center gap-1"><Rows3 className="h-3.5 w-3.5" /> Table</span> }]} />
            {can("contacts:write") && <Button icon={<Upload className="h-4 w-4" />} onClick={() => setImporting(true)}>Import CSV</Button>}
            {can("contacts:write") && <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setCreating(true)}>Add contact</Button>}
          </>
        }
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <input className="input !w-72" placeholder="Search name, phone, email, company…" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select className="input !w-auto" value={segment} onChange={(e) => setSegment(e.target.value)}>
          <option value="">All segments</option>
          {q.data?.segments.map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      {q.isLoading ? <PageLoader /> : view === "pipeline" ? (
        <Pipeline items={items} onOpen={(id) => setParams({ open: id })} />
      ) : (
        <Card>
          <table className="w-full">
            <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Name</th><th className="table-head">Phone</th><th className="table-head">Segment</th><th className="table-head">Stage</th><th className="table-head">Score</th><th className="table-head">Next action</th><th className="table-head">Last contacted</th></tr></thead>
            <tbody className="divide-y divide-white/[0.04]">
              {items.map((c) => (
                <tr key={c.id} className="cursor-pointer hover:bg-white/[0.02]" onClick={() => setParams({ open: c.id })}>
                  <td className="table-cell"><div className="flex items-center gap-2 text-slate-200">{c.name}{c.dnc && <Ban className="h-3.5 w-3.5 text-rose-400" />}</div><div className="text-[11px] text-slate-500">{c.company ?? c.email ?? ""}</div></td>
                  <td className="table-cell font-mono text-xs text-slate-400">{c.phone}</td>
                  <td className="table-cell text-xs text-slate-400">{c.segment ?? "—"}</td>
                  <td className="table-cell"><Pill tone={STAGE_META[c.stage]?.tone}>{STAGE_META[c.stage]?.label ?? c.stage}</Pill></td>
                  <td className="table-cell"><Score value={c.score} /></td>
                  <td className="table-cell text-xs text-slate-400">{c.next_action ? (c.next_action.type === "callback" ? <span className="flex items-center gap-1"><PhoneCall className="h-3 w-3" /> callback</span> : <span className="flex items-center gap-1"><MessageSquare className="h-3 w-3" /> human</span>) : "—"}</td>
                  <td className="table-cell text-xs text-slate-500">{ago(c.last_contacted_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {open && <Drawer id={open} onClose={() => setParams({})} />}
      <Modal open={creating} onClose={() => setCreating(false)} title="Add contact" footer={<Button variant="primary" onClick={create} disabled={form.name.length < 2 || form.phone.length < 8}>Create</Button>}>
        <div className="grid grid-cols-2 gap-3">
          {(["name", "phone", "email", "company", "segment"] as const).map((k) => (
            <div key={k} className={k === "name" ? "col-span-2" : ""}><label className="label">{k}</label><input className="input" value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} placeholder={k === "phone" ? "+919000000000" : ""} /></div>
          ))}
        </div>
      </Modal>
      <Modal open={importing} onClose={() => setImporting(false)} title="Import contacts from CSV" footer={<Button variant="primary" onClick={importCsv} disabled={!file}>Import</Button>}>
        <div className="space-y-3 text-sm text-slate-400">
          <p>Columns: <code className="kbd">name</code> <code className="kbd">phone</code> <code className="kbd">email</code> <code className="kbd">company</code> <code className="kbd">segment</code> <code className="kbd">tags</code> (semicolon-separated). Rows are validated one by one; duplicates (same phone) are skipped.</p>
          <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-xs" />
        </div>
      </Modal>
    </div>
  );
}
