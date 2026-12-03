import {
  AlertTriangle,
  BookOpen,
  CalendarCheck,
  CheckCircle2,
  CircleDashed,
  Gauge,
  HandCoins,
  Headphones,
  MessageSquareText,
  PhoneCall,
  PhoneOff,
  Search,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  UserCheck,
  Wrench,
  XCircle,
} from "lucide-react";
import type { ReactNode } from "react";
import { DISPOSITION_META, personaGradient, prettyValue, wallClock, type AgentField, type Analysis, type LiveState, type Turn } from "../lib/agentTypes";
import { time } from "../lib/format";
import { Card, Pill, cn } from "./ui";

export function AgentAvatar({ persona, size = "md", speaking = false }: { persona?: string | null; size?: "sm" | "md" | "lg" | "xl"; speaking?: boolean }) {
  const sizes = { sm: "h-7 w-7 text-xs", md: "h-10 w-10 text-sm", lg: "h-14 w-14 text-lg", xl: "h-28 w-28 text-4xl" };
  return (
    <div className="relative shrink-0">
      {speaking && (
        <>
          <span className={cn("absolute inset-0 animate-ping rounded-full bg-gradient-to-br opacity-30", personaGradient(persona))} />
          <span className={cn("absolute -inset-2 animate-pulse rounded-full bg-gradient-to-br opacity-20 blur-md", personaGradient(persona))} />
        </>
      )}
      <div className={cn("relative flex items-center justify-center rounded-full bg-gradient-to-br font-semibold text-paper shadow-md ring-1 ring-black/5 dark:ring-white/20", personaGradient(persona), sizes[size])}>
        {(persona || "?")[0]}
      </div>
    </div>
  );
}

export function DispositionPill({ value }: { value?: string | null }) {
  if (!value) return <span className="text-xs text-slate-500">—</span>;
  const m = DISPOSITION_META[value] || { label: value.replace(/_/g, " "), tone: "slate" };
  return <Pill tone={m.tone}>{m.label}</Pill>;
}

export function SentimentPill({ value }: { value?: string | null }) {
  if (!value) return <span className="text-xs text-slate-500">—</span>;
  const tone = value === "positive" ? "emerald" : value === "negative" ? "rose" : "slate";
  const emoji = value === "positive" ? "😊" : value === "negative" ? "😟" : "😐";
  return <Pill tone={tone}>{emoji} {value}</Pill>;
}

export function ChannelIcon({ channel, className }: { channel: string; className?: string }) {
  if (channel === "web_chat") return <MessageSquareText className={cn("h-4 w-4", className)} />;
  if (channel === "phone_sim") return <PhoneCall className={cn("h-4 w-4", className)} />;
  return <Headphones className={cn("h-4 w-4", className)} />;
}

const TOOL_ICON: Record<string, ReactNode> = {
  search_knowledge: <BookOpen className="h-3.5 w-3.5" />,
  qualify_lead: <Gauge className="h-3.5 w-3.5" />,
  verify_insurance: <ShieldCheck className="h-3.5 w-3.5" />,
  check_availability: <Search className="h-3.5 w-3.5" />,
  book_appointment: <CalendarCheck className="h-3.5 w-3.5" />,
  record_promise_to_pay: <HandCoins className="h-3.5 w-3.5" />,
  send_sms: <Send className="h-3.5 w-3.5" />,
  schedule_callback: <PhoneCall className="h-3.5 w-3.5" />,
  transfer_to_human: <UserCheck className="h-3.5 w-3.5" />,
  update_contact: <Wrench className="h-3.5 w-3.5" />,
  dial: <PhoneCall className="h-3.5 w-3.5" />,
};

function toolSummary(t: Turn): string {
  const d = t.data || {};
  const r = d.result || {};
  switch (t.text) {
    case "dial":
      return `Dialling ${d.args?.to ?? ""} · attempt ${d.args?.attempt ?? 1} → ${String(r.outcome ?? "").replace("_", " ")}`;
    case "search_knowledge":
      return r.hits?.length ? `Knowledge: “${r.hits[0].heading}” (score ${r.hits[0].score})` : "Knowledge: no grounded answer";
    case "qualify_lead":
      return r.qualified ? `Policy: qualified (${(r.checks_passed || []).join(", ")})` : `Policy: not qualified — ${(r.reasons || [])[0] ?? ""}`;
    case "verify_insurance":
      return d.ok ? (r.eligible ? `Eligible · ${r.plan} · co-pay ₹${r.copay}` : `Not eligible (${r.reason ?? "inactive"})`) : `Payer unavailable: ${d.error}`;
    case "check_availability":
      return `${(r.slots || []).length} slot(s) with ${r.resource ?? ""}`;
    case "book_appointment":
      return r.booked ? `Booked ${wallClock(r.slot, { weekday: true })}${r.replayed ? " (idempotent replay)" : ""}` : `Slot taken — re-offering`;
    case "record_promise_to_pay":
      return r.recorded ? `PTP ₹${Number(r.amount).toLocaleString("en-IN")} on ${r.date}${r.partial ? " (partial)" : ""}` : `Rejected by policy: ${r.reason}`;
    case "send_sms":
      return r.sent ? `SMS sent${r.replayed ? " (replayed)" : ""}` : `SMS skipped: ${r.reason ?? d.error}`;
    case "schedule_callback":
      return `Callback ${r.due_at ? wallClock(r.due_at, { weekday: true }) : ""}`;
    case "transfer_to_human":
      return `Hand-off → ${r.queue ?? "human"}`;
    case "update_contact":
      return r.dnc ? "CRM: added to do-not-call list" : "CRM updated";
    default:
      return d.ok ? "ok" : d.error ?? "failed";
  }
}

export function Transcript({ turns, persona, interim, thinking }: { turns: Turn[]; persona?: string | null; interim?: string; thinking?: boolean }) {
  return (
    <div className="space-y-3">
      {turns.map((t) => {
        if (t.role === "tool") {
          const ok = t.data?.ok !== false;
          return (
            <div key={t.seq} className="flex animate-fadeIn justify-center">
              <div className={cn("flex items-center gap-2 rounded-full border px-3 py-1 text-[11px]", ok ? "border-cyan-500/20 bg-cyan-500/[0.06] text-cyan-200" : "border-amber-500/25 bg-amber-500/[0.07] text-amber-200")}>
                {TOOL_ICON[t.text] ?? <Wrench className="h-3.5 w-3.5" />}
                <span className="font-mono text-[10px] opacity-70">{t.text}</span>
                <span>{toolSummary(t)}</span>
                {t.data?.latency_ms ? <span className="opacity-50">{t.data.latency_ms} ms</span> : null}
              </div>
            </div>
          );
        }
        const agent = t.role === "agent";
        const flags: string[] = t.data?.flags || [];
        return (
          <div key={t.seq} className={cn("flex animate-fadeIn gap-2.5", agent ? "" : "flex-row-reverse")}>
            {agent ? <AgentAvatar persona={persona} size="sm" /> : <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white/10 text-[11px] text-slate-300">You</div>}
            <div className={cn("max-w-[78%]", agent ? "" : "text-right")}>
              <div className={cn("inline-block rounded-2xl px-3.5 py-2 text-left text-[13.5px] leading-relaxed", agent ? "rounded-tl-sm border border-white/[0.07] bg-white/[0.04] text-slate-100" : "rounded-tr-sm bg-brand-600 text-paper dark:bg-brand-500")}>
                {t.text}
              </div>
              <div className={cn("mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-500", agent ? "" : "justify-end")}>
                <span className="font-mono">{time(t.created_at).slice(0, 8)}</span>
                {agent && t.data?.latency_ms !== undefined && <span>· {t.data.latency_ms} ms</span>}
                {agent && t.data?.understanding?.engine && (
                  <span className={cn(t.data.understanding.degraded ? "text-amber-400" : "text-slate-500")}>
                    · {t.data.understanding.engine === "llm+validator" ? `${t.data.understanding.model} + validator` : "deterministic NLU"}{t.data.understanding.degraded ? " (degraded)" : ""}
                  </span>
                )}
                {(t.data?.citations || []).map((c: any) => (
                  <span key={c.chunk_id} className="inline-flex items-center gap-1 rounded border border-white/10 bg-white/[0.03] px-1.5 py-px text-slate-400" title={`matched: ${(c.matched || []).join(", ")}`}>
                    <BookOpen className="h-2.5 w-2.5" /> {c.heading}
                  </span>
                ))}
                {!agent && (t.data?.flags || []).includes("prompt_injection") && (
                  <span className="inline-flex items-center gap-1 text-rose-300"><ShieldAlert className="h-3 w-3" /> injection attempt</span>
                )}
                {flags.includes("compliance_blocked") && <span className="inline-flex items-center gap-1 text-amber-300"><ShieldAlert className="h-3 w-3" /> compliance guard</span>}
                {!agent && t.data?.captured && Object.keys(t.data.captured).length > 0 && (
                  <span className="text-emerald-400/80">captured: {Object.keys(t.data.captured).join(", ")}</span>
                )}
              </div>
            </div>
          </div>
        );
      })}
      {interim && (
        <div className="flex flex-row-reverse gap-2.5 opacity-70">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-white/10 text-[11px] text-slate-300">You</div>
          <div className="inline-block rounded-2xl rounded-tr-sm border border-dashed border-indigo-400/40 px-3.5 py-2 text-[13.5px] italic text-indigo-100">{interim}…</div>
        </div>
      )}
      {thinking && (
        <div className="flex gap-2.5">
          <AgentAvatar persona={persona} size="sm" />
          <div className="flex items-center gap-1 rounded-2xl rounded-tl-sm border border-white/[0.07] bg-white/[0.04] px-4 py-3">
            {[0, 1, 2].map((i) => <span key={i} className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-400" style={{ animationDelay: `${i * 0.15}s` }} />)}
          </div>
        </div>
      )}
    </div>
  );
}

export function LiveFields({ fields, live }: { fields: AgentField[]; live?: LiveState }) {
  const collected = live?.collected || {};
  const asking = live?.asking;
  const visible = fields.filter((f) => !f.only_if || collected[f.only_if.field] !== undefined);
  const done = visible.filter((f) => collected[f.key] !== undefined).length;
  return (
    <Card title="Live slot filling" subtitle={`${done}/${visible.length} captured · phase: ${live?.phase ?? "—"}`}>
      <div className="divide-y divide-white/[0.04]">
        {visible.map((f) => {
          const has = collected[f.key] !== undefined;
          const isAsking = asking === f.key;
          return (
            <div key={f.key} className={cn("flex items-center gap-3 px-4 py-2.5", isAsking && "bg-indigo-500/[0.07]")}>
              {has ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" /> : isAsking ? <span className="h-4 w-4 shrink-0 animate-pulse rounded-full border-2 border-indigo-400" /> : <CircleDashed className="h-4 w-4 shrink-0 text-slate-600" />}
              <div className="min-w-0 flex-1">
                <div className="text-xs text-slate-400">{f.label} <span className="text-[10px] text-slate-600">· {f.type}</span></div>
                <div className={cn("truncate text-sm", has ? "text-slate-100" : "text-slate-600")}>{has ? prettyValue(collected[f.key]) : isAsking ? "asking now…" : "pending"}</div>
              </div>
            </div>
          );
        })}
      </div>
      <div className="space-y-2 border-t border-white/[0.06] p-4 text-xs">
        {live?.check && (
          <div className="flex items-center gap-2">
            {live.check.qualified === false || live.check.eligible === false ? <XCircle className="h-4 w-4 text-amber-400" /> : <ShieldCheck className="h-4 w-4 text-emerald-400" />}
            <span className="text-slate-300">
              {live.check.type === "qualify_lead" ? (live.check.qualified ? `Qualified by policy (score ${live.check.score})` : `Not qualified: ${(live.check.reasons || [])[0]}`) : live.check.self_pay ? "Self pay" : live.check.eligible ? `Insurance verified · ${live.check.plan}` : live.check.eligible === false ? "Coverage not confirmed" : "Insurance check pending"}
            </span>
          </div>
        )}
        {live?.appointment && <div className="flex items-center gap-2 text-emerald-300"><CalendarCheck className="h-4 w-4" /> Booked {prettyValue(live.appointment.slot)} · {live.appointment.resource}</div>}
        {live?.promise && <div className="flex items-center gap-2 text-emerald-300"><HandCoins className="h-4 w-4" /> Promise to pay ₹{Number(live.promise.amount).toLocaleString("en-IN")} on {live.promise.date}</div>}
        {(live?.flags?.injection?.length ?? 0) > 0 && <div className="flex items-center gap-2 text-rose-300"><ShieldAlert className="h-4 w-4" /> Injection refused: {live?.flags.injection.join(", ")}</div>}
        {live?.flags?.opted_out && <div className="flex items-center gap-2 text-rose-300"><PhoneOff className="h-4 w-4" /> Opted out → do-not-call</div>}
        {live?.flags?.transferred && <div className="flex items-center gap-2 text-violet-300"><UserCheck className="h-4 w-4" /> Handed off to a human</div>}
      </div>
    </Card>
  );
}

function ScoreRing({ value, label, color }: { value: number; label: string; color: string }) {
  const r = 26;
  const c = 2 * Math.PI * r;
  return (
    <div className="flex flex-col items-center">
      <svg width="68" height="68" className="-rotate-90">
        <circle cx="34" cy="34" r={r} strokeWidth="6" fill="none" className="stroke-white/[0.07]" />
        <circle cx="34" cy="34" r={r} strokeWidth="6" fill="none" strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - Math.max(0, Math.min(100, value)) / 100)} className={cn("transition-all duration-700", color)} />
      </svg>
      <div className="-mt-[46px] mb-[18px] text-lg font-semibold text-white">{Math.round(value)}</div>
      <div className="text-[11px] text-slate-400">{label}</div>
    </div>
  );
}

export function AnalysisPanel({ analysis }: { analysis: Analysis }) {
  const ins = analysis.insights;
  const meta = analysis._meta || {};
  return (
    <div className="space-y-4">
      <Card
        title={<span className="flex items-center gap-2"><Sparkles className="h-4 w-4 text-violet-300" /> Post-call analysis</span>}
        subtitle={<>Facts computed deterministically · narrative by {meta.provider === "heuristic" ? "deterministic fallback" : `${meta.provider ?? "—"} ${meta.model ?? ""}`}{meta.degraded ? " (degraded)" : ""}</>}
      >
        <div className="flex flex-wrap items-center gap-6 border-b border-white/[0.06] px-5 py-4">
          <ScoreRing value={analysis.qa.score} label="QA score" color={analysis.qa.score >= 80 ? "stroke-emerald-400" : analysis.qa.score >= 60 ? "stroke-amber-400" : "stroke-rose-400"} />
          <ScoreRing value={analysis.lead_score} label="Lead score" color="stroke-indigo-400" />
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs text-slate-400">Outcome <DispositionPill value={analysis.disposition} /></div>
            <div className="flex items-center gap-2 text-xs text-slate-400">Sentiment <SentimentPill value={ins.sentiment} /> <span className="font-mono text-[11px] text-slate-500">{ins.sentiment_score?.toFixed?.(2)}</span></div>
          </div>
        </div>
        <div className="space-y-4 p-5">
          <p className="text-sm leading-relaxed text-slate-200">{ins.summary}</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <div className="label">Action items</div>
              {ins.action_items.length ? <ul className="space-y-1 text-sm text-slate-300">{ins.action_items.map((a) => <li key={a} className="flex gap-2"><span className="text-indigo-400">→</span>{a}</li>)}</ul> : <div className="text-sm text-slate-500">None</div>}
            </div>
            <div>
              <div className="label">Objections</div>
              {ins.objections.length ? <ul className="space-y-1 text-sm text-slate-300">{ins.objections.map((a) => <li key={a} className="flex gap-2"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />{a}</li>)}</ul> : <div className="text-sm text-slate-500">None raised</div>}
            </div>
          </div>
        </div>
      </Card>
      <Card title="QA scorecard" subtitle="The rubric a QA team applies to human agents — computed, not model-judged">
        <div className="divide-y divide-white/[0.04]">
          {analysis.qa.checks.map((c) => (
            <div key={c.id} className="flex items-center gap-3 px-5 py-2.5 text-sm">
              {c.passed ? <CheckCircle2 className="h-4 w-4 text-emerald-400" /> : <XCircle className="h-4 w-4 text-rose-400" />}
              <span className="flex-1 text-slate-300">{c.label}</span>
              {c.detail && <span className="text-xs text-slate-500">{c.detail}</span>}
              <span className="w-10 text-right font-mono text-xs text-slate-500">{c.passed ? c.weight : 0}/{c.weight}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
