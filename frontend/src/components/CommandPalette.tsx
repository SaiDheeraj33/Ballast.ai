import { ArrowRight, CornerDownLeft, LogOut, Moon, PhoneCall, Search, Sun, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { NAV } from "./Layout";
import { cn } from "./ui";

type Command = { id: string; group: string; label: string; hint?: string; icon: LucideIcon; keywords?: string; run: () => void };

function score(cmd: Command, q: string) {
  if (!q) return 1;
  const hay = `${cmd.label} ${cmd.keywords ?? ""} ${cmd.group}`.toLowerCase();
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  let s = 0;
  for (const w of words) {
    const i = hay.indexOf(w);
    if (i < 0) return 0;
    s += i === 0 ? 3 : cmd.label.toLowerCase().includes(w) ? 2 : 1;
  }
  return s;
}

export function CommandPalette({ open, onClose, pendingCount }: { open: boolean; onClose: () => void; pendingCount: number }) {
  const navigate = useNavigate();
  const { can, logout } = useAuth();
  const { resolved, toggle } = useTheme();
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  const commands = useMemo<Command[]>(() => {
    const go = (to: string) => () => navigate(to);
    const pages: Command[] = NAV.flatMap((g) =>
      g.items
        .filter((i) => !i.perm || can(i.perm))
        .map((i) => ({
          id: `page:${i.to}`,
          group: "Go to",
          label: i.label,
          hint: i.badge && pendingCount ? `${pendingCount} waiting` : g.section,
          icon: i.icon,
          keywords: i.keywords,
          run: go(i.to),
        })),
    );
    const actions: Command[] = [
      { id: "talk:maya", group: "Actions", label: "Talk to Maya — clinic front desk", icon: PhoneCall, keywords: "voice call chat agent playground", run: go("/agents/clinic-front-desk") },
      { id: "talk:aarav", group: "Actions", label: "Talk to Aarav — loan qualifier", icon: PhoneCall, keywords: "voice call chat agent lending", run: go("/agents/loan-qualifier") },
      { id: "talk:kabir", group: "Actions", label: "Talk to Kabir — EMI reminders", icon: PhoneCall, keywords: "voice call collections", run: go("/agents/emi-reminder") },
      { id: "theme", group: "Preferences", label: resolved === "dark" ? "Switch to light theme" : "Switch to dark theme", icon: resolved === "dark" ? Sun : Moon, keywords: "appearance mode dark light", run: toggle },
      { id: "logout", group: "Preferences", label: "Sign out", icon: LogOut, keywords: "logout exit", run: () => logout() },
    ];
    return [...pages, ...actions];
  }, [navigate, can, pendingCount, resolved, toggle, logout]);

  const results = useMemo(
    () =>
      commands
        .map((c) => ({ c, s: score(c, q) }))
        .filter((r) => r.s > 0)
        .sort((a, b) => (q ? b.s - a.s : 0))
        .map((r) => r.c),
    [commands, q],
  );

  useEffect(() => {
    if (open) {
      setQ("");
      setActive(0);
      requestAnimationFrame(() => input.current?.focus());
    }
  }, [open]);
  useEffect(() => setActive(0), [q]);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  if (!open) return null;

  const run = (c?: Command) => {
    if (!c) return;
    onClose();
    c.run();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => Math.min(a + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => Math.max(a - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      run(results[active]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  let lastGroup = "";
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-ink-950/50 p-4 pt-[12vh] backdrop-blur-[3px] dark:bg-black/60" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="w-full max-w-xl animate-scaleIn overflow-hidden rounded-xl bg-ink-850 shadow-overlay"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={onKey}
      >
        <div className="flex items-center gap-3 border-b border-white/[0.07] px-4">
          <Search className="h-4 w-4 shrink-0 text-slate-500" />
          <input
            ref={input}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search pages and actions…"
            className="h-12 flex-1 bg-transparent text-[14px] text-slate-100 outline-none placeholder:text-slate-600 focus-visible:outline-none"
            role="combobox"
            aria-expanded="true"
            aria-controls="cmdk-list"
            aria-activedescendant={results[active] ? `cmdk-${results[active].id}` : undefined}
          />
          <span className="kbd">esc</span>
        </div>
        <div ref={list} id="cmdk-list" role="listbox" className="max-h-[52vh] overflow-y-auto p-1.5">
          {results.length === 0 && <div className="px-3 py-10 text-center text-[13px] text-slate-500">No matches for “{q}”.</div>}
          {results.map((c, i) => {
            const header = c.group !== lastGroup ? c.group : null;
            lastGroup = c.group;
            return (
              <div key={c.id}>
                {header && <div className="eyebrow px-2.5 pb-1 pt-2.5">{header}</div>}
                <div
                  id={`cmdk-${c.id}`}
                  data-index={i}
                  role="option"
                  aria-selected={i === active}
                  onMouseMove={() => setActive(i)}
                  onClick={() => run(c)}
                  className={cn(
                    "flex h-10 cursor-pointer items-center gap-3 rounded-lg px-2.5 text-[13.5px]",
                    i === active ? "bg-white/[0.07] text-slate-50" : "text-slate-300",
                  )}
                >
                  <c.icon className={cn("h-4 w-4 shrink-0", i === active ? "text-indigo-500 dark:text-indigo-400" : "text-slate-500")} />
                  <span className="flex-1 truncate">{c.label}</span>
                  {c.hint && <span className="truncate text-xs text-slate-500">{c.hint}</span>}
                  {i === active ? <CornerDownLeft className="h-3.5 w-3.5 text-slate-500" /> : <ArrowRight className="h-3.5 w-3.5 text-transparent" />}
                </div>
              </div>
            );
          })}
        </div>
        <div className="flex items-center gap-4 border-t border-white/[0.07] bg-ink-950/50 px-4 py-2 text-[11px] text-slate-500">
          <span className="flex items-center gap-1"><span className="kbd">↑</span><span className="kbd">↓</span> navigate</span>
          <span className="flex items-center gap-1"><span className="kbd">↵</span> open</span>
          <span className="ml-auto flex items-center gap-1"><span className="kbd">⌘</span><span className="kbd">K</span> toggle</span>
        </div>
      </div>
    </div>
  );
}
