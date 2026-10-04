import { AlertTriangle, Bomb, CheckCircle2, CircleDot, Info, RotateCcw, ShieldAlert, Undo2, XCircle } from "lucide-react";
import type { ExecutionEvent } from "../lib/types";
import { time } from "../lib/format";
import { cn } from "./ui";

function iconFor(ev: ExecutionEvent) {
  if (ev.type === "worker.crashed") return <Bomb className="h-3.5 w-3.5 text-rose-400" />;
  if (ev.type.startsWith("compensation")) return <Undo2 className="h-3.5 w-3.5 text-orange-300" />;
  if (ev.type === "activity.retrying" || ev.type === "activity.attempt_failed")
    return <RotateCcw className={cn("h-3.5 w-3.5", ev.level === "error" ? "text-rose-400" : "text-amber-300")} />;
  if (ev.type.startsWith("approval")) return <ShieldAlert className="h-3.5 w-3.5 text-violet-300" />;
  switch (ev.level) {
    case "success":
      return <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />;
    case "warning":
      return <AlertTriangle className="h-3.5 w-3.5 text-amber-300" />;
    case "error":
      return <XCircle className="h-3.5 w-3.5 text-rose-400" />;
    default:
      return ev.type.endsWith("started") ? <CircleDot className="h-3.5 w-3.5 text-sky-300" /> : <Info className="h-3.5 w-3.5 text-slate-400" />;
  }
}

export function Timeline({ events, onSelectStep }: { events: ExecutionEvent[]; onSelectStep?: (id: string) => void }) {
  if (!events.length) return <div className="p-6 text-center text-sm text-slate-500">Waiting for the first event…</div>;
  return (
    <ol className="relative space-y-0.5 p-3">
      {events.map((ev) => (
        <li
          key={ev.id}
          className={cn(
            "group flex animate-fadeIn items-start gap-3 rounded-lg px-2.5 py-1.5 hover:bg-white/[0.03]",
            ev.type === "worker.crashed" && "bg-rose-500/[0.06]",
          )}
        >
          <span className="mt-[3px] w-[86px] shrink-0 font-mono text-[10.5px] text-slate-500">{time(ev.created_at)}</span>
          <span className="mt-0.5">{iconFor(ev)}</span>
          <div className="min-w-0 flex-1">
            <div className={cn("text-[12.5px] leading-snug", ev.level === "error" ? "text-rose-200" : ev.level === "warning" ? "text-amber-100" : "text-slate-200")}>
              {ev.message}
            </div>
            <div className="mt-0.5 flex items-center gap-2 font-mono text-[10px] text-slate-500">
              <span>{ev.type}</span>
              {ev.step_id && (
                <button onClick={() => onSelectStep?.(ev.step_id!)} className="rounded bg-white/[0.05] px-1 text-slate-400 hover:text-indigo-300">
                  {ev.step_id}
                </button>
              )}
              {ev.data?.duration_ms !== undefined && <span>{ev.data.duration_ms} ms</span>}
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
