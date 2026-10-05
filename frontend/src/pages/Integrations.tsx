import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plug, Radio } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Card, PageHeader, PageLoader, Pill, Toggle, cn } from "../components/ui";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import type { Integration } from "../lib/types";

export default function Integrations() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["integrations"], queryFn: () => api<{ items: Integration[] }>("/integrations") });
  const [testing, setTesting] = useState<string | null>(null);
  const [rotating, setRotating] = useState<string | null>(null);
  const [newKey, setNewKey] = useState("");
  const writable = can("integrations:write");

  const patch = async (i: Integration, body: Record<string, unknown>, msg: string) => {
    try {
      await api(`/integrations/${i.id}`, { method: "PATCH", body });
      qc.invalidateQueries({ queryKey: ["integrations"] });
      toast.success(msg);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <>
      <PageHeader
        icon={<Plug className="h-5 w-5" />}
        title="Integrations & tool permissions"
        subtitle="Per-tenant external systems. Workers can only call actions on this allow-list — disable one and running workflows fail fast with ActionNotAuthorized."
      />
      {q.isLoading ? <PageLoader /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          {q.data?.items.map((i) => (
            <Card key={i.id} className={cn(!i.enabled && "opacity-70")}>
              <div className="p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 text-sm font-semibold text-white">{i.name}</div>
                    <div className="mt-0.5 font-mono text-[11px] text-slate-500">{i.key} · {i.base_url}</div>
                  </div>
                  <Toggle checked={i.enabled} disabled={!writable} onChange={(v) => patch(i, { enabled: v }, v ? `${i.name} enabled` : `${i.name} disabled`)} />
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                  {i.last_health_ok === null ? <Pill>not tested</Pill> : i.last_health_ok ? <Pill tone="emerald">healthy {ago(i.last_health_at)}</Pill> : <Pill tone="rose">unreachable {ago(i.last_health_at)}</Pill>}
                  <Pill tone={i.has_credentials ? "indigo" : "amber"}><KeyRound className="h-3 w-3" /> {i.has_credentials ? "credentials encrypted (Fernet)" : "no credentials"}</Pill>
                  <Pill>timeout {i.config?.timeout_s ?? 10}s</Pill>
                </div>
                <div className="mt-4">
                  <div className="label">Allowed actions</div>
                  <div className="space-y-1.5">
                    {i.available_actions.map((a) => {
                      const on = i.allowed_actions.includes(a);
                      return (
                        <div key={a} className="flex items-center justify-between rounded-md bg-white/[0.02] px-2.5 py-1.5">
                          <span className="font-mono text-xs text-slate-300">{a}</span>
                          <Toggle
                            checked={on}
                            disabled={!writable}
                            onChange={(v) =>
                              patch(i, { allowed_actions: v ? [...i.allowed_actions, a] : i.allowed_actions.filter((x) => x !== a) }, `${a} ${v ? "authorised" : "revoked"}`)
                            }
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button size="sm" icon={<Radio className="h-3.5 w-3.5" />} loading={testing === i.id} onClick={async () => {
                    setTesting(i.id);
                    try {
                      const r = await api<{ ok: boolean; latency_ms: number; error: string }>(`/integrations/${i.id}/test`, { method: "POST" });
                      r.ok ? toast.success(`${i.name}: healthy in ${r.latency_ms} ms`) : toast.error(`${i.name}: ${r.error}`);
                      qc.invalidateQueries({ queryKey: ["integrations"] });
                    } finally {
                      setTesting(null);
                    }
                  }}>Test connection</Button>
                  {writable && (rotating === i.id ? (
                    <div className="flex flex-1 gap-2">
                      <input className="input py-1 text-xs" type="password" placeholder="New API key (write-only)" value={newKey} onChange={(e) => setNewKey(e.target.value)} />
                      <Button size="sm" variant="primary" onClick={async () => { await patch(i, { api_key: newKey }, "Credentials rotated"); setRotating(null); setNewKey(""); }}>Save</Button>
                    </div>
                  ) : (
                    <Button size="sm" variant="ghost" icon={<KeyRound className="h-3.5 w-3.5" />} onClick={() => setRotating(i.id)}>Rotate credentials</Button>
                  ))}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
