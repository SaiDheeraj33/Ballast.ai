import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Play, Search, Workflow } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { StartExecutionModal } from "../components/StartExecution";
import { Button, Card, EmptyState, PageHeader, PageLoader, StatusBadge, cn } from "../components/ui";
import { api } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago, duration, shortId } from "../lib/format";
import type { ExecutionSummary, Paged } from "../lib/types";

const FILTERS = [
  { id: "", label: "All" },
  { id: "active", label: "Active" },
  { id: "waiting_approval", label: "Awaiting approval" },
  { id: "completed", label: "Completed" },
  { id: "rejected", label: "Rejected" },
  { id: "failed", label: "Failed" },
  { id: "cancelled", label: "Cancelled" },
];

export function ExecutionTable({ items, compact }: { items: ExecutionSummary[]; compact?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-white/[0.06]">
          <tr>
            <th className="table-head">Execution</th>
            <th className="table-head">Template</th>
            <th className="table-head">Status</th>
            <th className="table-head">Progress</th>
            {!compact && <th className="table-head">Started by</th>}
            <th className="table-head">Duration</th>
            <th className="table-head text-right">Created</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.04]">
          {items.map((e) => {
            const pct = e.progress && e.progress.total ? (e.progress.done / e.progress.total) * 100 : 0;
            return (
              <tr key={e.id} className="group transition hover:bg-white/[0.02]">
                <td className="table-cell">
                  <Link to={`/executions/${e.id}`} className="block">
                    <div className="font-medium text-slate-100 group-hover:text-indigo-300">{e.business_key || "—"}</div>
                    <div className="font-mono text-[11px] text-slate-500">{shortId(e.id)}{e.retry_of_id && " · retry"}</div>
                  </Link>
                </td>
                <td className="table-cell">
                  <div className="text-slate-300">{e.template_name}</div>
                  <div className="text-[11px] text-slate-500">v{e.template_version}</div>
                </td>
                <td className="table-cell"><StatusBadge status={e.status} /></td>
                <td className="table-cell w-40">
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
                      <div
                        className={cn(
                          "h-full rounded-full transition-all",
                          e.status === "failed" || e.status === "rejected" ? "bg-rose-500/70" : e.status === "completed" ? "bg-emerald-500/80" : "bg-indigo-500",
                        )}
                        style={{ width: `${e.status === "completed" ? 100 : pct}%` }}
                      />
                    </div>
                    <span className="w-10 text-right font-mono text-[11px] text-slate-500">{e.progress ? `${e.progress.done}/${e.progress.total}` : ""}</span>
                  </div>
                  {e.current_step && <div className="mt-0.5 truncate font-mono text-[10.5px] text-slate-500">{e.current_step}</div>}
                </td>
                {!compact && <td className="table-cell text-slate-400">{e.started_by}</td>}
                <td className="table-cell font-mono text-xs text-slate-400">{e.completed_at ? duration(e.duration_ms) : "…"}</td>
                <td className="table-cell whitespace-nowrap text-right text-xs text-slate-500" title={e.created_at ?? undefined}>{ago(e.created_at)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function Executions() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState(false);
  const { can } = useAuth();
  const limit = 20;
  const query = useQuery({
    queryKey: ["executions", status, q, page],
    queryFn: () =>
      api<Paged<ExecutionSummary>>(`/executions?limit=${limit}&offset=${page * limit}${status ? `&status=${status}` : ""}${q ? `&q=${encodeURIComponent(q)}` : ""}`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });

  return (
    <>
      <PageHeader
        icon={<Workflow className="h-5 w-5" />}
        title="Executions"
        subtitle="Every workflow run, its live progress and complete history."
        actions={can("executions:start") && <Button variant="primary" icon={<Play className="h-4 w-4" />} onClick={() => setOpen(true)}>Start execution</Button>}
      />
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-4 py-3">
          <div className="flex flex-wrap gap-1">
            {FILTERS.map((f) => (
              <button
                key={f.id}
                onClick={() => { setParams(f.id ? { status: f.id } : {}); setPage(0); }}
                className={cn("rounded-md px-2.5 py-1 text-xs font-medium", status === f.id ? "bg-white/10 text-white" : "text-slate-400 hover:text-slate-200")}
              >
                {f.label}
              </button>
            ))}
          </div>
          <div className="relative w-64">
            <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-slate-500" />
            <input className="input pl-8" placeholder="Search business key or workflow id" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
          </div>
        </div>
        {query.isLoading ? (
          <PageLoader />
        ) : query.data && query.data.items.length ? (
          <>
            <ExecutionTable items={query.data.items} />
            <div className="flex items-center justify-between border-t border-white/[0.06] px-4 py-3 text-xs text-slate-500">
              <span>{query.data.total} executions</span>
              <div className="flex gap-2">
                <Button size="sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>Previous</Button>
                <Button size="sm" disabled={(page + 1) * limit >= query.data.total} onClick={() => setPage((p) => p + 1)}>Next</Button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState icon={<Workflow className="h-5 w-5" />} title="No executions yet">
            Start one of the demo scenarios to see durable orchestration in action.
          </EmptyState>
        )}
      </Card>
      <StartExecutionModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}
