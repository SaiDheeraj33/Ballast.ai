import { useQuery, useQueryClient } from "@tanstack/react-query";
import { addDays, format, isSameDay, startOfWeek } from "date-fns";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Button, Card, Modal, PageHeader, PageLoader, Pill, cn } from "../components/ui";
import type { Appointment } from "../lib/agentTypes";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useEventStream } from "../lib/useEventStream";

const HOURS = Array.from({ length: 11 }, (_, i) => 8 + i); // 08:00 - 18:00
const PALETTE = ["bg-indigo-500/25 border-indigo-400/40 text-indigo-100", "bg-emerald-500/20 border-emerald-400/40 text-emerald-100", "bg-amber-500/20 border-amber-400/40 text-amber-100", "bg-rose-500/20 border-rose-400/40 text-rose-100", "bg-cyan-500/20 border-cyan-400/40 text-cyan-100", "bg-violet-500/20 border-violet-400/40 text-violet-100"];
const ROW = 56; // px per hour

export default function Calendar() {
  const qc = useQueryClient();
  const { can } = useAuth();
  const [week, setWeek] = useState(() => startOfWeek(new Date(), { weekStartsOn: 1 }));
  const [sel, setSel] = useState<Appointment | null>(null);
  const q = useQuery({ queryKey: ["appointments", week.toISOString()], queryFn: () => api<{ items: Appointment[]; resources: string[] }>(`/appointments?start=${encodeURIComponent(week.toISOString())}&days=7`) });
  useEventStream((m) => {
    if (m.event === "conversation.turn" && m.data.turn?.text === "book_appointment") qc.invalidateQueries({ queryKey: ["appointments"] });
  });
  const days = Array.from({ length: 7 }, (_, i) => addDays(week, i));
  const resources = q.data?.resources ?? [];
  const color = (r: string) => PALETTE[Math.max(0, resources.indexOf(r)) % PALETTE.length];

  async function cancel(a: Appointment) {
    try {
      await api(`/appointments/${a.id}/cancel`, { method: "POST" });
      toast.success("Appointment cancelled - the slot is free again");
      setSel(null);
      qc.invalidateQueries({ queryKey: ["appointments"] });
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  return (
    <div>
      <PageHeader
        title="Calendar"
        subtitle="Slots booked by AI agents — double-booking is impossible (partial unique index), retries replay instead of re-booking"
        icon={<CalendarDays className="h-5 w-5" />}
        actions={
          <div className="flex items-center gap-2">
            <Button size="sm" icon={<ChevronLeft className="h-4 w-4" />} onClick={() => setWeek(addDays(week, -7))} />
            <Button size="sm" onClick={() => setWeek(startOfWeek(new Date(), { weekStartsOn: 1 }))}>This week</Button>
            <Button size="sm" icon={<ChevronRight className="h-4 w-4" />} onClick={() => setWeek(addDays(week, 7))} />
            <span className="ml-2 text-sm text-slate-300">{format(week, "d MMM")} – {format(addDays(week, 6), "d MMM yyyy")}</span>
          </div>
        }
      />
      <div className="mb-3 flex flex-wrap gap-2">{resources.map((r) => <span key={r} className={cn("rounded-md border px-2 py-0.5 text-[11px]", color(r))}>{r}</span>)}</div>
      <Card className="overflow-x-auto">
        {q.isLoading ? <PageLoader /> : (
          <div className="min-w-[900px]">
            <div className="grid grid-cols-[56px_repeat(7,1fr)] border-b border-white/[0.06]">
              <div />
              {days.map((d) => (
                <div key={d.toISOString()} className={cn("px-2 py-2.5 text-center text-xs", isSameDay(d, new Date()) ? "text-indigo-300" : "text-slate-400")}>
                  <div className="font-semibold uppercase tracking-wide">{format(d, "EEE")}</div>
                  <div className={cn("mx-auto mt-0.5 flex h-6 w-6 items-center justify-center rounded-full text-sm", isSameDay(d, new Date()) && "bg-brand-600 font-semibold text-paper")}>{format(d, "d")}</div>
                </div>
              ))}
            </div>
            <div className="relative grid grid-cols-[56px_repeat(7,1fr)]">
              <div>{HOURS.map((h) => <div key={h} style={{ height: ROW }} className="pr-2 pt-1 text-right text-[10px] text-slate-600">{String(h).padStart(2, "0")}:00</div>)}</div>
              {days.map((d) => (
                <div key={d.toISOString()} className={cn("relative border-l border-white/[0.04]", d.getDay() === 0 && "bg-white/[0.015]")}>
                  {HOURS.map((h) => <div key={h} style={{ height: ROW }} className={cn("border-b border-white/[0.04]", h === 13 && "bg-white/[0.02]")} />)}
                  {q.data?.items.filter((a) => isSameDay(new Date(a.starts_at), d)).map((a) => {
                    const s = new Date(a.starts_at);
                    const e = new Date(a.ends_at);
                    const top = (s.getHours() + s.getMinutes() / 60 - HOURS[0]) * ROW;
                    const height = Math.max(22, ((e.getTime() - s.getTime()) / 3_600_000) * ROW - 2);
                    if (top < 0 || top > HOURS.length * ROW) return null;
                    return (
                      <button key={a.id} onClick={() => setSel(a)} style={{ top, height }} className={cn("absolute inset-x-1 overflow-hidden rounded-md border px-1.5 py-0.5 text-left text-[10.5px] leading-tight transition hover:brightness-125", color(a.resource), a.status !== "booked" && "line-through opacity-40")}>
                        <div className="font-semibold">{format(s, "HH:mm")} {a.contact?.name ?? "Walk-in"}</div>
                        <div className="truncate opacity-80">{a.resource}</div>
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        )}
      </Card>
      <Modal open={!!sel} onClose={() => setSel(null)} title="Appointment" footer={sel && sel.status === "booked" && can("contacts:write") && <Button variant="danger" onClick={() => cancel(sel)}>Cancel appointment</Button>}>
        {sel && (
          <div className="space-y-2 text-sm">
            <div className="text-lg font-semibold text-white">{format(new Date(sel.starts_at), "EEEE d MMMM, HH:mm")}–{format(new Date(sel.ends_at), "HH:mm")}</div>
            <div className="text-slate-300">{sel.service} with {sel.resource}</div>
            <div className="text-slate-400">{sel.contact ? `${sel.contact.name} · ${sel.contact.phone}` : "Anonymous web caller"}</div>
            <Pill tone={sel.status === "booked" ? "emerald" : "slate"}>{sel.status}</Pill>
            {sel.notes && <div className="text-xs text-slate-500">{sel.notes}</div>}
            {sel.conversation_id && <div><Link className="text-indigo-300 hover:underline" to={`/conversations/${sel.conversation_id}`}>Open the conversation that booked it →</Link></div>}
          </div>
        )}
      </Modal>
    </div>
  );
}
