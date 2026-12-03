import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bomb, Database, FlaskConical, RefreshCcw, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button, Card, JsonView, PageHeader, PageLoader, Pill, Tabs, cn } from "../components/ui";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";

const SERVICES: { id: string; name: string; desc: string }[] = [
  { id: "crm", name: "CRM", desc: "customers, cases" },
  { id: "kyc", name: "KYC", desc: "registry, sanctions" },
  { id: "core", name: "Core banking", desc: "accounts" },
  { id: "erp", name: "ERP", desc: "purchase orders, invoices" },
  { id: "notify", name: "Notifications", desc: "email, sms, slack" },
  { id: "payer", name: "Insurance payer", desc: "eligibility checks" },
];

const KNOBS: { key: string; label: string; help: string; max: number; step: number; unit: string }[] = [
  { key: "failure_rate", label: "Failure rate", help: "HTTP 503 before doing any work", max: 1, step: 0.05, unit: "%" },
  { key: "commit_then_fail_rate", label: "Commit-then-fail", help: "Write succeeds, response is lost (503). The hardest case: only idempotency prevents duplicates.", max: 1, step: 0.05, unit: "%" },
  { key: "timeout_rate", label: "Timeout rate", help: "Hangs past the 10s client timeout", max: 1, step: 0.05, unit: "%" },
  { key: "latency_ms", label: "Added latency", help: "Per request", max: 5000, step: 100, unit: "ms" },
];

const SYSTEMS = [
  { id: "crm_customers", label: "CRM customers" },
  { id: "accounts", label: "Bank accounts" },
  { id: "messages", label: "Notifications" },
  { id: "crm_cases", label: "Support cases" },
  { id: "invoices", label: "ERP invoices" },
];

const CRASH_TARGETS = ["*", "crm.upsert_customer", "compliance.screen_sanctions", "core.open_account", "notify.send", "erp.post_invoice", "agents.run_call", "agents.analyze"];

function ServiceCard({ id, name, desc, cfg, writable }: { id: string; name: string; desc: string; cfg: any; writable: boolean }) {
  const qc = useQueryClient();
  const [local, setLocal] = useState(cfg);
  useEffect(() => setLocal(cfg), [cfg]);
  const apply = async (patch: Record<string, number>) => {
    try {
      await api(`/sandbox/chaos/${id}`, { method: "PUT", body: patch });
      qc.invalidateQueries({ queryKey: ["chaos"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const hot = local.failure_rate > 0 || local.commit_then_fail_rate > 0 || local.timeout_rate > 0 || local.latency_ms > 0 || local.fail_next > 0;
  return (
    <div className={cn("card p-4", hot && "border-rose-500/30 shadow-[0_0_0_1px_rgb(var(--rose-500)/.25)]")}>
      <div className="flex items-center justify-between">
        <div><div className="text-sm font-semibold text-white">{name}</div><div className="text-[11px] text-slate-500">{desc}</div></div>
        {hot ? <Pill tone="rose">faults active</Pill> : <Pill tone="emerald">healthy</Pill>}
      </div>
      <div className="mt-4 space-y-3">
        {KNOBS.map((k) => (
          <div key={k.key} title={k.help}>
            <div className="flex justify-between text-[11px]"><span className="text-slate-400">{k.label}</span><span className="font-mono text-slate-200">{k.unit === "%" ? `${Math.round(local[k.key] * 100)}%` : `${local[k.key]} ms`}</span></div>
            <input
              type="range" min={0} max={k.max} step={k.step} value={local[k.key]} disabled={!writable}
              onChange={(e) => setLocal({ ...local, [k.key]: Number(e.target.value) })}
              onMouseUp={() => apply({ [k.key]: local[k.key] })}
              onKeyUp={() => apply({ [k.key]: local[k.key] })}
              className="w-full accent-rose-400"
            />
          </div>
        ))}
        <div className="flex items-center justify-between">
          <span className="text-[11px] text-slate-400">Fail next N calls: <b className="font-mono text-slate-200">{local.fail_next}</b></span>
          <div className="flex gap-1">
            {[1, 3, 5].map((n) => <Button key={n} size="sm" disabled={!writable} onClick={() => apply({ fail_next: n })}>{n}</Button>)}
            <Button size="sm" variant="ghost" disabled={!writable} onClick={() => apply({ failure_rate: 0, commit_then_fail_rate: 0, timeout_rate: 0, latency_ms: 0, fail_next: 0 })}>reset</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function ChaosLab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const writable = can("sandbox:write");
  const [system, setSystem] = useState("crm_customers");
  const [crashTarget, setCrashTarget] = useState("core.open_account");
  const chaos = useQuery({ queryKey: ["chaos"], queryFn: () => api<{ services: Record<string, any>; armed_crash: string | null }>("/sandbox/chaos"), refetchInterval: 4000 });
  const records = useQuery({ queryKey: ["sandbox", system], queryFn: () => api<{ items: any[]; count: number; duplicate_idempotency_keys: number }>(`/sandbox/systems/${system}`), refetchInterval: 4000 });

  return (
    <>
      <PageHeader
        icon={<FlaskConical className="h-5 w-5" />}
        title="Chaos Lab"
        subtitle="Break things on purpose. Inject faults into external systems or hard-kill a worker mid-activity, then watch workflows recover."
        actions={writable && <Button variant="danger" icon={<RefreshCcw className="h-4 w-4" />} onClick={async () => { await api("/sandbox/chaos", { method: "DELETE" }); qc.invalidateQueries({ queryKey: ["chaos"] }); toast.success("All faults cleared"); }}>Reset all faults</Button>}
      />
      {!writable && <div className="mb-4 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2 text-sm text-amber-200">Read-only: fault injection requires the developer or admin role.</div>}
      {!chaos.data ? <PageLoader /> : (
        <div className="space-y-5">
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
            {SERVICES.map((s) => <ServiceCard key={s.id} {...s} cfg={chaos.data.services[s.id]} writable={writable} />)}
          </div>

          <div className="grid gap-5 xl:grid-cols-[1fr_1.6fr]">
            <Card title={<span className="flex items-center gap-2"><Bomb className="h-4 w-4 text-rose-300" /> Worker crash</span>} subtitle="The next worker to start a matching activity calls os._exit(137) — no cleanup, like an OOM kill.">
              <div className="space-y-4 p-5">
                <div>
                  <label className="label">Crash when starting activity</label>
                  <select className="input" value={crashTarget} onChange={(e) => setCrashTarget(e.target.value)}>
                    {CRASH_TARGETS.map((t) => <option key={t} value={t}>{t === "*" ? "any activity" : t}</option>)}
                  </select>
                </div>
                <Button variant="danger" className="w-full" disabled={!writable} icon={<Bomb className="h-4 w-4" />} onClick={async () => {
                  try {
                    await api("/sandbox/chaos/crash-worker", { body: { action: crashTarget } });
                    qc.invalidateQueries({ queryKey: ["chaos"] });
                    toast.warning("Crash armed — start an execution to trigger it");
                  } catch (e) { toast.error(errorMessage(e)); }
                }}>Arm worker crash</Button>
                {chaos.data.armed_crash && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">Armed: next <code className="kbd">{chaos.data.armed_crash}</code> activity will kill its worker.</div>}
                <div className="rounded-lg bg-white/[0.02] p-3 text-xs leading-relaxed text-slate-400">
                  <b className="text-slate-200">What happens:</b> the container dies mid-activity → Docker restarts it → Temporal notices the activity's start-to-close timeout expired and reschedules it on a healthy worker → workflow state is rebuilt from event history. Completed steps never re-run.
                </div>
              </div>
            </Card>

            <Card
              title={<span className="flex items-center gap-2"><Database className="h-4 w-4 text-emerald-300" /> External systems — proof of exactly-once</span>}
              subtitle="Records in the sandbox systems for this tenant. Retries carry the same Idempotency-Key, so duplicates should always be 0."
              action={<Tabs value={system} onChange={setSystem} tabs={SYSTEMS.map((s) => ({ id: s.id, label: s.label }))} />}
            >
              <div className="p-4">
                {records.data && (
                  <div className="mb-3 flex gap-2">
                    <Pill>{records.data.count} records</Pill>
                    <Pill tone={records.data.duplicate_idempotency_keys ? "rose" : "emerald"}><ShieldCheck className="h-3 w-3" /> {records.data.duplicate_idempotency_keys} duplicate side effects</Pill>
                  </div>
                )}
                <div className="max-h-[420px] overflow-y-auto rounded-lg border border-white/[0.06]">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-ink-900"><tr><th className="table-head">ID</th><th className="table-head">Summary</th><th className="table-head">Status</th><th className="table-head">Idempotency key</th><th className="table-head text-right">Created</th></tr></thead>
                    <tbody className="divide-y divide-white/[0.04]">
                      {records.data?.items.map((r) => (
                        <tr key={r.id}>
                          <td className="px-4 py-2 font-mono text-slate-300">{r.id}</td>
                          <td className="max-w-[220px] truncate px-4 py-2 text-slate-300">{r.company_name || r.subject || r.to || r.vendor_name || "—"}</td>
                          <td className="px-4 py-2"><Pill tone={["archived", "closed", "void"].includes(r.status) ? "amber" : "emerald"}>{r.status}</Pill></td>
                          <td className="max-w-[200px] truncate px-4 py-2 font-mono text-[10.5px] text-slate-500">{r.idempotency_key}</td>
                          <td className="px-4 py-2 text-right text-slate-500">{ago(r.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {records.data?.items.length === 0 && <div className="p-6 text-center text-slate-500">No records yet.</div>}
                </div>
                {records.error && <JsonView value={{ error: errorMessage(records.error) }} />}
              </div>
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
