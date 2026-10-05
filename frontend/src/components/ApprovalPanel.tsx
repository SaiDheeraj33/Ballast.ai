import { useQueryClient } from "@tanstack/react-query";
import { Bot, Check, ShieldAlert, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import type { Approval } from "../lib/types";
import { Button, JsonView, Pill, StatusBadge } from "./ui";

function scoreTone(score: number) {
  if (score >= 80) return "text-rose-300 border-rose-500/30 bg-rose-500/10";
  if (score >= 30) return "text-amber-200 border-amber-500/30 bg-amber-500/10";
  return "text-emerald-300 border-emerald-500/30 bg-emerald-500/10";
}

export function ApprovalEvidence({ approval }: { approval: Approval }) {
  const ctx = approval.context || {};
  const reasons: any[] = ctx.reasons || ctx.match?.reasons?.map((r: string) => ({ message: r, points: null })) || [];
  const ai = ctx.ai_assessment || ctx.classification;
  const extraction = ctx.extraction;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 md:grid-cols-3">
        {ctx.risk_score !== undefined && (
          <div className={`rounded-lg border p-3 ${scoreTone(ctx.risk_score)}`}>
            <div className="text-[11px] uppercase tracking-wide opacity-80">Risk score</div>
            <div className="text-2xl font-semibold">{ctx.risk_score}<span className="text-sm opacity-60">/100</span></div>
          </div>
        )}
        {ai && (
          <div className="rounded-lg border border-cyan-500/25 bg-cyan-500/[0.07] p-3 md:col-span-2">
            <div className="flex items-center gap-2 text-[11px] uppercase tracking-wide text-cyan-300/80">
              <Bot className="h-3.5 w-3.5" /> AI advisory ({ai._meta?.provider} · {ai._meta?.model})
            </div>
            <div className="mt-1 text-sm text-slate-200">{ai.summary || ai.rationale}</div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {ai.recommendation && <Pill tone="cyan">recommends: {ai.recommendation}</Pill>}
              {ai.risk_level && <Pill tone="cyan">risk: {ai.risk_level}</Pill>}
              {ai.label && <Pill tone="cyan">label: {ai.label}</Pill>}
              {ai.confidence !== undefined && <Pill>confidence {Number(ai.confidence).toFixed(2)}</Pill>}
              {ai._meta?.degraded && <Pill tone="amber">degraded: fallback rules</Pill>}
            </div>
          </div>
        )}
      </div>
      {reasons.length > 0 && (
        <div>
          <div className="label">Why this needs a human</div>
          <ul className="space-y-1.5">
            {reasons.map((r, i) => (
              <li key={i} className="flex items-start gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-sm">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
                <span className="flex-1 text-slate-200">{r.message}</span>
                {r.code && <span className="font-mono text-[10.5px] text-slate-500">{r.code}</span>}
                {r.points != null && <span className="font-mono text-xs text-amber-300">+{r.points}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {extraction?.fields && (
        <div>
          <div className="label">AI-extracted document fields (grounding-checked)</div>
          <div className="overflow-hidden rounded-lg border border-white/[0.06]">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-white/[0.04]">
                {Object.entries(extraction.fields).filter(([k, v]) => k !== "line_items" && v !== null && !(Array.isArray(v) && !v.length)).map(([k, v]) => {
                  const grounded = extraction._meta?.grounding?.[k];
                  return (
                    <tr key={k}>
                      <td className="w-48 px-3 py-1.5 font-mono text-[11px] text-slate-500">{k}</td>
                      <td className="px-3 py-1.5 text-slate-200">{Array.isArray(v) ? v.join(", ") : String(v)}</td>
                      <td className="w-28 px-3 py-1.5 text-right">
                        {grounded === undefined ? null : grounded ? <Pill tone="emerald">in source</Pill> : <Pill tone="rose">not in source</Pill>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {extraction._meta?.injection_suspected && (
            <div className="mt-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
              ⚠ Prompt injection detected in the document ({extraction._meta.injection_flags?.join(", ")}). The AI output was treated as untrusted.
            </div>
          )}
        </div>
      )}
      <details className="group">
        <summary className="cursor-pointer text-xs text-slate-500 hover:text-slate-300">Full evidence payload</summary>
        <JsonView value={ctx} className="mt-2" />
      </details>
    </div>
  );
}

export function ApprovalDecision({ approval, onDone }: { approval: Approval; onDone?: () => void }) {
  const { can } = useAuth();
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const decide = async (decision: "approved" | "rejected") => {
    setBusy(decision);
    try {
      await api(`/approvals/${approval.id}/decision`, { body: { decision, comment } });
      toast.success(decision === "approved" ? "Approved — workflow resumed" : "Rejected — compensation started");
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: ["execution", approval.execution_id] });
      onDone?.();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  if (approval.status !== "pending") {
    return (
      <div className="flex items-center gap-3 text-sm text-slate-300">
        <StatusBadge status={approval.status} /> by {approval.decided_by} {ago(approval.decided_at)} {approval.comment && <span className="text-slate-500">— “{approval.comment}”</span>}
      </div>
    );
  }
  if (!can("approvals:decide")) {
    return <div className="text-sm text-slate-500">Waiting for a <b>{approval.required_role}</b>. Sign in as reviewer@acme.test to decide.</div>;
  }
  return (
    <div className="space-y-3">
      <textarea className="input min-h-[70px]" placeholder="Decision rationale (required to reject — recorded in the audit trail)" value={comment} onChange={(e) => setComment(e.target.value)} />
      <div className="flex items-center justify-between">
        <span className="text-xs text-slate-500">Expires {ago(approval.expires_at)} · segregation of duties enforced</span>
        <div className="flex gap-2">
          <Button variant="danger" loading={busy === "rejected"} disabled={!!busy} onClick={() => decide("rejected")} icon={<X className="h-4 w-4" />}>Reject</Button>
          <Button variant="success" loading={busy === "approved"} disabled={!!busy} onClick={() => decide("approved")} icon={<Check className="h-4 w-4" />}>Approve</Button>
        </div>
      </div>
    </div>
  );
}
