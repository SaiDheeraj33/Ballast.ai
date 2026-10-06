import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus, Trash2, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, CopyText, Modal, PageHeader, PageLoader, Pill, Tabs } from "../components/ui";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";

const ROLES = ["admin", "developer", "operator", "reviewer", "viewer"];
const ROLE_TONE: Record<string, string> = { admin: "rose", developer: "cyan", operator: "indigo", reviewer: "violet", viewer: "slate" };

function Members() {
  const { can, session } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["members"], queryFn: () => api<{ items: any[]; roles: Record<string, string> }>("/members") });
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ email: "", full_name: "", role: "operator", temporary_password: "" });
  const writable = can("members:write");

  const invite = async () => {
    try {
      await api("/members", { body: form });
      toast.success(`${form.email} added`);
      setOpen(false);
      setForm({ email: "", full_name: "", role: "operator", temporary_password: "" });
      qc.invalidateQueries({ queryKey: ["members"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  if (q.isLoading) return <PageLoader />;
  return (
    <div className="grid gap-5 xl:grid-cols-[1.6fr_1fr]">
      <Card title="Members" subtitle={`People with access to ${session?.tenant?.tenant_name}`} action={writable && <Button size="sm" variant="primary" icon={<UserPlus className="h-3.5 w-3.5" />} onClick={() => setOpen(true)}>Add member</Button>}>
        <table className="w-full">
          <thead className="border-b border-white/[0.06]"><tr><th className="table-head">User</th><th className="table-head">Role</th><th className="table-head">Last login</th><th className="table-head" /></tr></thead>
          <tbody className="divide-y divide-white/[0.04]">
            {q.data?.items.map((m) => (
              <tr key={m.membership_id}>
                <td className="table-cell"><div className="text-slate-100">{m.full_name}</div><div className="text-xs text-slate-500">{m.email}</div></td>
                <td className="table-cell">
                  {writable ? (
                    <select className="input w-36 py-1 text-xs" value={m.role} onChange={async (e) => {
                      try { await api(`/members/${m.membership_id}`, { method: "PATCH", body: { role: e.target.value } }); toast.success("Role updated — effective immediately"); qc.invalidateQueries({ queryKey: ["members"] }); }
                      catch (err) { toast.error(errorMessage(err)); }
                    }}>
                      {ROLES.map((r) => <option key={r}>{r}</option>)}
                    </select>
                  ) : <Pill tone={ROLE_TONE[m.role]}>{m.role}</Pill>}
                </td>
                <td className="table-cell text-xs text-slate-500">{ago(m.last_login_at)}</td>
                <td className="table-cell text-right">
                  {writable && m.email !== session?.user.email && (
                    <button className="rounded p-1 text-slate-500 hover:bg-rose-500/10 hover:text-rose-300" onClick={async () => {
                      try { await api(`/members/${m.membership_id}`, { method: "DELETE" }); toast.success("Member removed"); qc.invalidateQueries({ queryKey: ["members"] }); }
                      catch (err) { toast.error(errorMessage(err)); }
                    }}><Trash2 className="h-4 w-4" /></button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card title="Roles" subtitle="Least-privilege permission sets, checked on every request">
        <div className="space-y-3 p-4">
          {Object.entries(q.data?.roles ?? {}).map(([r, d]) => (
            <div key={r}><Pill tone={ROLE_TONE[r]}>{r}</Pill><div className="mt-1 text-xs text-slate-400">{d}</div></div>
          ))}
        </div>
      </Card>
      <Modal open={open} onClose={() => setOpen(false)} title="Add member" width="max-w-md" footer={<Button variant="primary" onClick={invite}>Add member</Button>}>
        <div className="space-y-3">
          <div><label className="label">Email</label><input className="input" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
          <div><label className="label">Full name</label><input className="input" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
          <div><label className="label">Role</label><select className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></div>
          <div><label className="label">Temporary password (min 10 chars)</label><input className="input" type="password" value={form.temporary_password} onChange={(e) => setForm({ ...form, temporary_password: e.target.value })} /></div>
        </div>
      </Modal>
    </div>
  );
}

function ApiKeys() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["api-keys"], queryFn: () => api<{ items: any[] }>("/api-keys"), enabled: can("apikeys:write") });
  const [name, setName] = useState("");
  const [role, setRole] = useState("operator");
  const [created, setCreated] = useState<string | null>(null);

  if (!can("apikeys:write")) return <div className="text-sm text-slate-500">Only admins can manage API keys.</div>;
  return (
    <div className="space-y-5">
      <Card title="Create API key" subtitle="For machine-to-machine access (e.g. your backend starting workflows). Stored as a SHA-256 hash; shown once.">
        <div className="flex flex-wrap items-end gap-3 p-4">
          <div className="flex-1"><label className="label">Name</label><input className="input" placeholder="e.g. onboarding-portal" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div><label className="label">Role</label><select className="input" value={role} onChange={(e) => setRole(e.target.value)}>{ROLES.filter((r) => r !== "admin").map((r) => <option key={r}>{r}</option>)}</select></div>
          <Button variant="primary" icon={<Plus className="h-4 w-4" />} onClick={async () => {
            try {
              const r = await api<{ key: string }>("/api-keys", { body: { name, role, expires_in_days: 90 } });
              setCreated(r.key); setName(""); qc.invalidateQueries({ queryKey: ["api-keys"] });
            } catch (e) { toast.error(errorMessage(e)); }
          }}>Create</Button>
        </div>
        {created && (
          <div className="mx-4 mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
            <div className="text-amber-200">Copy this key now — it will never be shown again.</div>
            <div className="mt-2 break-all rounded bg-ink-950 p-2"><CopyText text={created} /></div>
            <pre className="mt-2 overflow-x-auto rounded bg-ink-950 p-2 font-mono text-[11px] text-slate-400">{`curl -X POST ${location.origin}/api/v1/executions \\
  -H "Authorization: Bearer ${created.slice(0, 16)}…" \\
  -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" \\
  -d '{"template_key":"support-triage","input":{...}}'`}</pre>
          </div>
        )}
      </Card>
      <Card title="Keys">
        <table className="w-full">
          <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Name</th><th className="table-head">Prefix</th><th className="table-head">Role</th><th className="table-head">Last used</th><th className="table-head">Expires</th><th className="table-head" /></tr></thead>
          <tbody className="divide-y divide-white/[0.04]">
            {q.data?.items.length === 0 && <tr><td colSpan={6} className="p-6 text-center text-sm text-slate-500">No API keys yet.</td></tr>}
            {q.data?.items.map((k) => (
              <tr key={k.id} className={k.revoked_at ? "opacity-50" : ""}>
                <td className="table-cell text-slate-200">{k.name}</td>
                <td className="table-cell font-mono text-xs text-slate-400">{k.prefix}</td>
                <td className="table-cell"><Pill tone={ROLE_TONE[k.role]}>{k.role}</Pill></td>
                <td className="table-cell text-xs text-slate-500">{ago(k.last_used_at)}</td>
                <td className="table-cell text-xs text-slate-500">{k.revoked_at ? "revoked" : ago(k.expires_at)}</td>
                <td className="table-cell text-right">{!k.revoked_at && <Button size="sm" variant="danger" onClick={async () => { await api(`/api-keys/${k.id}`, { method: "DELETE" }); qc.invalidateQueries({ queryKey: ["api-keys"] }); toast.success("Key revoked"); }}>Revoke</Button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

export default function Settings() {
  const [tab, setTab] = useState<"members" | "keys">("members");
  return (
    <>
      <PageHeader icon={<Users className="h-5 w-5" />} title="Members & API keys" subtitle="Tenant-scoped identity and access management." actions={<Tabs value={tab} onChange={setTab} tabs={[{ id: "members", label: <span className="flex items-center gap-1.5"><Users className="h-3.5 w-3.5" /> Members</span> }, { id: "keys", label: <span className="flex items-center gap-1.5"><KeyRound className="h-3.5 w-3.5" /> API keys</span> }]} />} />
      {tab === "members" ? <Members /> : <ApiKeys />}
    </>
  );
}
