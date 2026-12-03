import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApprovalDecision, ApprovalEvidence } from "../components/ApprovalPanel";
import { Card, EmptyState, PageHeader, PageLoader, StatusBadge, cn } from "../components/ui";
import { api } from "../lib/api";
import { ago } from "../lib/format";
import type { Approval } from "../lib/types";

const FILTERS = [
  { id: "pending", label: "Pending" },
  { id: "approved,rejected,expired", label: "Decided" },
  { id: "all", label: "All" },
];

export default function Approvals() {
  const [status, setStatus] = useState("pending");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["approvals", status],
    queryFn: () => api<{ items: Approval[]; counts: Record<string, number> }>(`/approvals?status=${status}`),
    refetchInterval: 15_000,
  });
  const items = q.data?.items ?? [];
  const selected = items.find((a) => a.id === selectedId) ?? items[0];

  return (
    <>
      <PageHeader
        icon={<ShieldCheck className="h-5 w-5" />}
        title="Approvals inbox"
        subtitle="Human-in-the-loop decisions. Workflows wait durably — for minutes or days — without holding any resources."
      />
      <div className="grid gap-5 lg:grid-cols-[380px_1fr]">
        <Card>
          <div className="flex gap-1 border-b border-white/[0.06] p-2">
            {FILTERS.map((f) => (
              <button key={f.id} onClick={() => { setStatus(f.id); setSelectedId(null); }} className={cn("rounded-md px-2.5 py-1 text-xs font-medium", status === f.id ? "bg-white/10 text-white" : "text-slate-400 hover:text-slate-200")}>
                {f.label}{f.id === "pending" && q.data?.counts?.pending ? ` (${q.data.counts.pending})` : ""}
              </button>
            ))}
          </div>
          {q.isLoading ? <PageLoader /> : items.length === 0 ? (
            <EmptyState icon={<ShieldCheck className="h-5 w-5" />} title="Inbox zero">Run the “Document mismatch” or “Prompt injection” scenario to create a review task.</EmptyState>
          ) : (
            <div className="max-h-[70vh] divide-y divide-white/[0.04] overflow-y-auto">
              {items.map((a) => (
                <button key={a.id} onClick={() => setSelectedId(a.id)} className={cn("block w-full px-4 py-3 text-left transition hover:bg-white/[0.03]", selected?.id === a.id && "bg-indigo-500/[0.08] shadow-[inset_2px_0_0_rgb(var(--indigo-500))]")}>
                  <div className="flex items-center justify-between gap-2">
                    <div className="truncate text-sm font-medium text-slate-100">{a.title}</div>
                    <StatusBadge status={a.status} />
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                    <span>{a.execution?.template_name}</span>
                    <span>{ago(a.created_at)}</span>
                  </div>
                  {a.context?.risk_score !== undefined && <div className="mt-1 text-[11px] text-amber-300/90">risk score {a.context.risk_score}</div>}
                </button>
              ))}
            </div>
          )}
        </Card>
        {selected ? (
          <Card
            title={selected.title}
            subtitle={<span>Requested {ago(selected.created_at)} · required role <b>{selected.required_role}</b> · started by {selected.execution?.started_by} · <Link className="text-indigo-300 hover:underline" to={`/executions/${selected.execution_id}`}>open execution →</Link></span>}
          >
            <div className="space-y-5 p-5">
              {selected.summary && <p className="text-sm leading-relaxed text-slate-300">{selected.summary}</p>}
              <ApprovalEvidence approval={selected} />
              <div className="border-t border-white/[0.06] pt-4"><ApprovalDecision approval={selected} /></div>
            </div>
          </Card>
        ) : (
          !q.isLoading && <div />
        )}
      </div>
    </>
  );
}
