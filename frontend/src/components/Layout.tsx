import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bot,
  Boxes,
  CalendarDays,
  ChevronsUpDown,
  Contact,
  FileCode2,
  FlaskConical,
  Gauge,
  KeyRound,
  LogOut,
  Megaphone,
  MessagesSquare,
  Plug,
  ScrollText,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useEventStream } from "../lib/useEventStream";
import { cn } from "./ui";

const NAV: { section: string; items: { to: string; label: string; icon: any; end?: boolean; badge?: boolean; perm?: string }[] }[] = [
  {
    section: "Conversational AI",
    items: [
      { to: "/agents", label: "AI Agents", icon: Bot },
      { to: "/conversations", label: "Conversations", icon: MessagesSquare },
      { to: "/campaigns", label: "Campaigns", icon: Megaphone },
      { to: "/contacts", label: "Contacts & Pipeline", icon: Contact },
      { to: "/calendar", label: "Calendar", icon: CalendarDays },
      { to: "/insights", label: "Insights", icon: BarChart3 },
    ],
  },
  {
    section: "Orchestration",
    items: [
      { to: "/", label: "Dashboard", icon: Gauge, end: true },
      { to: "/executions", label: "Executions", icon: Workflow },
      { to: "/approvals", label: "Approvals", icon: ShieldCheck, badge: true },
      { to: "/templates", label: "Templates", icon: FileCode2 },
    ],
  },
  {
    section: "Platform",
    items: [
      { to: "/integrations", label: "Integrations", icon: Plug },
      { to: "/chaos", label: "Chaos Lab", icon: FlaskConical },
      { to: "/audit", label: "Audit Trail", icon: ScrollText, perm: "audit:read" },
      { to: "/settings", label: "Members & Keys", icon: KeyRound },
      { to: "/system", label: "System Health", icon: Activity },
    ],
  },
];

export function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-cyan-400 shadow-glow">
        <Boxes className="h-4.5 w-4.5 text-white" size={18} />
      </div>
      <div className="leading-tight">
        <div className="text-[15px] font-semibold tracking-tight text-white">Ballast</div>
        <div className="text-[10px] font-medium uppercase tracking-[0.18em] text-indigo-300/80">AI Agents · Workflows</div>
      </div>
    </div>
  );
}

function TenantSwitcher() {
  const { session, switchTenant } = useAuth();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  if (!session) return null;
  return (
    <div className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2.5 rounded-lg border border-white/[0.07] bg-white/[0.03] px-2.5 py-2 text-left hover:bg-white/[0.06]"
      >
        <div className="flex h-7 w-7 items-center justify-center rounded-md bg-gradient-to-br from-violet-500/40 to-indigo-500/40 text-xs font-bold text-white">
          {session.tenant?.tenant_name?.[0] ?? "?"}
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium text-slate-100">{session.tenant?.tenant_name}</div>
          <div className="text-[11px] capitalize text-slate-500">{session.role}</div>
        </div>
        <ChevronsUpDown className="h-4 w-4 text-slate-500" />
      </button>
      {open && (
        <div className="absolute left-0 right-0 z-30 mt-1 animate-fadeIn rounded-lg border border-white/10 bg-ink-850 p-1 shadow-xl">
          <div className="px-2 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">Organisations</div>
          {session.memberships.map((m) => (
            <button
              key={m.tenant_id}
              onClick={async () => {
                setOpen(false);
                if (m.tenant_id === session.tenant?.tenant_id) return;
                try {
                  await switchTenant(m.tenant_id);
                  navigate("/");
                  toast.success(`Switched to ${m.tenant_name}`);
                } catch (e) {
                  toast.error(errorMessage(e));
                }
              }}
              className={cn(
                "flex w-full items-center justify-between rounded-md px-2 py-1.5 text-sm hover:bg-white/[0.06]",
                m.tenant_id === session.tenant?.tenant_id ? "text-white" : "text-slate-300",
              )}
            >
              {m.tenant_name}
              <span className="text-[11px] capitalize text-slate-500">{m.role}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Layout() {
  const { session, logout, can } = useAuth();
  const qc = useQueryClient();
  const pending = useQuery({
    queryKey: ["approvals", "pending-count"],
    queryFn: () => api<{ counts: Record<string, number> }>("/approvals?status=pending&limit=1"),
    refetchInterval: 30_000,
  });
  const connected = useEventStream((m) => {
    if (m.event === "approval.created" || m.event === "approval.updated") {
      qc.invalidateQueries({ queryKey: ["approvals"] });
    }
    if (m.event === "approval.created") toast.message("Approval requested", { description: m.data.title });
    if (m.event === "execution.updated" || m.event === "execution.created") {
      qc.invalidateQueries({ queryKey: ["executions"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
      qc.invalidateQueries({ queryKey: ["execution", m.data.execution_id] });
    }
  });
  const pendingCount = pending.data?.counts?.pending ?? 0;

  return (
    <div className="flex h-full">
      <aside className="fixed inset-y-0 left-0 z-20 flex w-64 flex-col border-r border-white/[0.06] bg-ink-950/80 backdrop-blur-xl">
        <div className="px-5 pb-4 pt-5">
          <Logo />
        </div>
        <div className="px-3">
          <TenantSwitcher />
        </div>
        <nav className="mt-4 flex-1 space-y-4 overflow-y-auto px-3 pb-2">
          {NAV.map((group) => (
            <div key={group.section}>
              <div className="mb-1 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600">{group.section}</div>
              <div className="space-y-0.5">
                {group.items.filter((n) => !n.perm || can(n.perm)).map((n) => (
                  <NavLink
                    key={n.to}
                    to={n.to}
                    end={n.end}
                    className={({ isActive }) =>
                      cn(
                        "group flex items-center gap-3 rounded-lg px-3 py-1.5 text-sm font-medium transition",
                        isActive
                          ? "bg-gradient-to-r from-indigo-500/20 to-transparent text-white shadow-[inset_2px_0_0_#818cf8]"
                          : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200",
                      )
                    }
                  >
                    <n.icon className="h-4 w-4" />
                    <span className="flex-1">{n.label}</span>
                    {n.badge && pendingCount > 0 && (
                      <span className="rounded-full bg-violet-500/25 px-1.5 text-[11px] font-semibold text-violet-200">{pendingCount}</span>
                    )}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="border-t border-white/[0.06] p-3">
          <div className="mb-2 flex items-center gap-2 px-2 text-[11px] text-slate-500">
            <span className={cn("h-2 w-2 rounded-full", connected ? "bg-emerald-400 animate-pulseRing" : "bg-slate-600")} />
            {connected ? "Live updates connected" : "Connecting live updates…"}
          </div>
          <div className="flex items-center gap-2.5 rounded-lg px-2 py-1.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-white/10 text-xs font-semibold text-white">
              {session?.user.full_name.split(" ").map((p) => p[0]).join("").slice(0, 2)}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm text-slate-200">{session?.user.full_name}</div>
              <div className="truncate text-[11px] text-slate-500">{session?.user.email}</div>
            </div>
            <button onClick={() => logout()} title="Sign out" className="rounded-md p-1.5 text-slate-500 hover:bg-white/10 hover:text-white">
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>
      <main className="ml-64 min-h-full flex-1">
        <div className="mx-auto max-w-[1400px] px-8 py-7">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
