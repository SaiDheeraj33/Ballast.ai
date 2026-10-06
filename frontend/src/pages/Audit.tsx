import { useQuery } from "@tanstack/react-query";
import { Link2, ScrollText, ShieldCheck, ShieldX } from "lucide-react";
import { Fragment, useState } from "react";
import { toast } from "sonner";
import { Button, Card, JsonView, PageHeader, PageLoader, Pill } from "../components/ui";
import { api } from "../lib/api";
import { dateTime } from "../lib/format";

const ACTION_TONE: Record<string, string> = { approval: "violet", execution: "indigo", auth: "slate", sandbox: "rose", template: "cyan", integration: "emerald", member: "amber", apikey: "amber" };

export default function Audit() {
  const [filter, setFilter] = useState("");
  const [expanded, setExpanded] = useState<number | null>(null);
  const q = useQuery({ queryKey: ["audit", filter], queryFn: () => api<{ items: any[]; total: number }>(`/audit?limit=100${filter ? `&action=${filter}` : ""}`) });
  const [verify, setVerify] = useState<{ valid: boolean; checked: number; broken_at_id?: number } | null>(null);

  return (
    <>
      <PageHeader
        icon={<ScrollText className="h-5 w-5" />}
        title="Audit trail"
        subtitle="Append-only and hash-chained per tenant: editing or deleting any past entry breaks the chain."
        actions={
          <Button variant="primary" icon={<Link2 className="h-4 w-4" />} onClick={async () => {
            const r = await api<any>("/audit/verify");
            setVerify(r);
            r.valid ? toast.success(`Chain intact â€” ${r.checked} entries verified`) : toast.error(`Chain broken at entry ${r.broken_at_id}`);
          }}>Verify integrity</Button>
        }
      />
      {verify && (
        <div className={`mb-4 flex items-center gap-2 rounded-lg border px-4 py-2.5 text-sm ${verify.valid ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200" : "border-rose-500/30 bg-rose-500/10 text-rose-200"}`}>
          {verify.valid ? <ShieldCheck className="h-4 w-4" /> : <ShieldX className="h-4 w-4" />}
          {verify.valid ? `Hash chain verified: ${verify.checked} entries, no tampering detected.` : `Tampering detected at entry #${verify.broken_at_id}.`}
        </div>
      )}
      <Card>
        <div className="flex flex-wrap gap-1 border-b border-white/[0.06] p-2">
          {["", "execution", "approval", "template", "integration", "sandbox", "auth", "member"].map((f) => (
            <button key={f} onClick={() => setFilter(f)} className={`rounded-md px-2.5 py-1 text-xs font-medium ${filter === f ? "bg-white/10 text-white" : "text-slate-400 hover:text-slate-200"}`}>{f || "all"}</button>
          ))}
          <span className="ml-auto self-center pr-2 text-xs text-slate-500">{q.data?.total ?? 0} entries</span>
        </div>
        {q.isLoading ? <PageLoader /> : (
          <table className="w-full">
            <thead className="border-b border-white/[0.06]"><tr><th className="table-head">Time</th><th className="table-head">Actor</th><th className="table-head">Action</th><th className="table-head">Resource</th><th className="table-head">Hash</th></tr></thead>
            <tbody className="divide-y divide-white/[0.04]">
              {q.data?.items.map((a) => (
                <Fragment key={a.id}>
                  <tr className="cursor-pointer hover:bg-white/[0.02]" onClick={() => setExpanded(expanded === a.id ? null : a.id)}>
                    <td className="table-cell whitespace-nowrap font-mono text-xs text-slate-500">{dateTime(a.created_at)}</td>
                    <td className="table-cell text-slate-300">{a.actor}<div className="text-[10.5px] text-slate-500">{a.actor_type}{a.ip && ` Â· ${a.ip}`}</div></td>
                    <td className="table-cell"><Pill tone={ACTION_TONE[a.action.split(".")[0]] ?? "slate"}>{a.action}</Pill></td>
                    <td className="table-cell font-mono text-[11px] text-slate-400">{a.resource_type}{a.resource_id && `:${a.resource_id.slice(0, 8)}`}</td>
                    <td className="table-cell font-mono text-[10.5px] text-slate-500">{a.hash.slice(0, 12)}â€¦ â† {a.prev_hash.slice(0, 6)}</td>
                  </tr>
                  {expanded === a.id && (
                    <tr><td colSpan={5} className="bg-ink-950/50 px-4 py-3"><JsonView value={{ details: a.details, request_id: a.request_id, hash: a.hash, prev_hash: a.prev_hash }} /></td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
