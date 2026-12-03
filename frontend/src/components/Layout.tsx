import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  CalendarDays,
  ChevronRight,
  ChevronsUpDown,
  Contact,
  FileCode2,
  FlaskConical,
  Gauge,
  KeyRound,
  LogOut,
  Megaphone,
  Menu,
  MessagesSquare,
  Monitor,
  Moon,
  Plug,
  ScrollText,
  Search,
  ShieldCheck,
  Sun,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTheme, type ThemePref } from "../lib/theme";
import { useEventStream } from "../lib/useEventStream";
import { CommandPalette } from "./CommandPalette";
import { cn, IconButton } from "./ui";

export type NavItem = { to: string; label: string; icon: LucideIcon; end?: boolean; badge?: boolean; perm?: string; keywords?: string };

export const NAV: { section: string; items: NavItem[] }[] = [
  {
    section: "Conversational AI",
    items: [
      { to: "/agents", label: "AI Agents", icon: Bot, keywords: "voice chat playground persona" },
      { to: "/conversations", label: "Conversations", icon: MessagesSquare, keywords: "calls transcripts" },
      { to: "/campaigns", label: "Campaigns", icon: Megaphone, keywords: "outbound dialer" },
      { to: "/contacts", label: "Contacts & Pipeline", icon: Contact, keywords: "crm leads" },
      { to: "/calendar", label: "Calendar", icon: CalendarDays, keywords: "appointments bookings" },
      { to: "/insights", label: "Insights", icon: BarChart3, keywords: "analytics sentiment" },
    ],
  },
  {
    section: "Orchestration",
    items: [
      { to: "/", label: "Overview", icon: Gauge, end: true, keywords: "dashboard home" },
      { to: "/executions", label: "Executions", icon: Workflow, keywords: "runs workflows" },
      { to: "/approvals", label: "Approvals", icon: ShieldCheck, badge: true, keywords: "review human" },
      { to: "/templates", label: "Templates", icon: FileCode2, keywords: "workflow definitions" },
    ],
  },
  {
    section: "Platform",
    items: [
      { to: "/integrations", label: "Integrations", icon: Plug, keywords: "connectors health" },
      { to: "/chaos", label: "Chaos Lab", icon: FlaskConical, keywords: "fault injection" },
      { to: "/audit", label: "Audit Trail", icon: ScrollText, perm: "audit:read", keywords: "log hash chain" },
      { to: "/settings", label: "Members & Keys", icon: KeyRound, keywords: "users api keys settings" },
      { to: "/system", label: "System Health", icon: Activity, keywords: "status workers" },
    ],
  },
];

const ALL_ITEMS = NAV.flatMap((g) => g.items);

/** Brand mark: a hull line over a weighted keel — the ballast that keeps the ship upright. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <rect width="32" height="32" rx="8" className="fill-brand-600 dark:fill-brand-500" />
      <path d="M6.5 10.5h19l-3.4 6.6a1.6 1.6 0 0 1-1.42.87h-9.36a1.6 1.6 0 0 1-1.42-.87z" fill="#fff" />
      <path d="M16 18v3" stroke="#fff" strokeOpacity=".6" strokeWidth="1.8" strokeLinecap="round" />
      <circle cx="16" cy="23.6" r="2.6" fill="#fff" />
    </svg>
  );
}

export function Logo({ compact }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark className="h-8 w-8 shrink-0" />
      {!compact && (
        <div className="leading-tight">
          <div className="text-[15px] font-semibold tracking-[-0.01em] text-slate-50">Ballast</div>
          <div className="font-mono text-[9.5px] font-medium uppercase tracking-[0.16em] text-slate-500">Agents · Workflows</div>
        </div>
      )}
    </div>
  );
}

function useOutside(ref: React.RefObject<HTMLElement>, onOut: () => void, active: boolean) {
  useEffect(() => {
    if (!active) return;
    const h = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && onOut();
    const k = (e: KeyboardEvent) => e.key === "Escape" && onOut();
    document.addEventListener("mousedown", h);
    document.addEventListener("keydown", k);
    return () => {
      document.removeEventListener("mousedown", h);
      document.removeEventListener("keydown", k);
    };
  }, [ref, onOut, active]);
}

function TenantSwitcher() {
  const { session, switchTenant } = useAuth();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  useOutside(ref, () => setOpen(false), open);
  if (!session) return null;
  const multi = session.memberships.length > 1;
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => multi && setOpen((o) => !o)}
        aria-haspopup={multi ? "menu" : undefined}
        aria-expanded={multi ? open : undefined}
        className={cn("flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition-colors", multi && "hover:bg-white/[0.05]")}
      >
        <div className="flex h-7 w-7 items-center justify-center rounded-md bg-ink-900 font-mono text-[11px] font-semibold text-slate-200 shadow-card">
          {session.tenant?.tenant_name?.slice(0, 2).toUpperCase() ?? "?"}
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium text-slate-100">{session.tenant?.tenant_name}</div>
          <div className="text-[11px] capitalize text-slate-500">{session.role}</div>
        </div>
        {multi && <ChevronsUpDown className="h-3.5 w-3.5 text-slate-500" />}
      </button>
      {open && (
        <div role="menu" className="absolute left-0 right-0 z-30 mt-1 animate-fadeIn rounded-lg bg-ink-850 p-1 shadow-overlay">
          <div className="eyebrow px-2 py-1.5">Organisations</div>
          {session.memberships.map((m) => (
            <button
              key={m.tenant_id}
              role="menuitem"
              type="button"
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
                "flex w-full items-center justify-between rounded-md px-2 py-1.5 text-[13px] hover:bg-white/[0.06]",
                m.tenant_id === session.tenant?.tenant_id ? "font-medium text-slate-50" : "text-slate-300",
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

function Sidebar({ pendingCount, onNavigate }: { pendingCount: number; onNavigate?: () => void }) {
  const { can } = useAuth();
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center px-4">
        <Link to="/" onClick={onNavigate} aria-label="Ballast home">
          <Logo />
        </Link>
      </div>
      <div className="px-2.5">
        <TenantSwitcher />
      </div>
      <nav aria-label="Main" className="mt-3 flex-1 space-y-5 overflow-y-auto px-2.5 pb-4">
        {NAV.map((group) => (
          <div key={group.section}>
            <div className="mb-1 px-2.5 font-mono text-[10px] font-medium uppercase tracking-[0.14em] text-slate-600">{group.section}</div>
            <ul className="space-y-px">
              {group.items.filter((n) => !n.perm || can(n.perm)).map((n) => (
                <li key={n.to}>
                  <NavLink
                    to={n.to}
                    end={n.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        "group flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] font-medium transition-[background-color,color,box-shadow] duration-150",
                        isActive
                          ? "bg-ink-900 text-slate-50 shadow-card dark:bg-white/[0.07] dark:shadow-none"
                          : "text-slate-400 hover:bg-white/[0.045] hover:text-slate-100",
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <n.icon className={cn("h-4 w-4 shrink-0 transition-colors", isActive ? "text-indigo-500 dark:text-indigo-400" : "text-slate-500 group-hover:text-slate-300")} />
                        <span className="flex-1 truncate">{n.label}</span>
                        {n.badge && pendingCount > 0 && (
                          <span className="min-w-[1.25rem] rounded-full bg-signal-600 px-1.5 text-center font-mono text-[10.5px] font-semibold leading-[18px] text-paper">{pendingCount}</span>
                        )}
                      </>
                    )}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </div>
  );
}

const THEME_OPTIONS: { id: ThemePref; label: string; icon: LucideIcon }[] = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

function UserMenu() {
  const { session, logout } = useAuth();
  const { pref, setPref } = useTheme();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useOutside(ref, () => setOpen(false), open);
  const initials = session?.user.full_name.split(" ").map((p) => p[0]).join("").slice(0, 2);
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Account menu"
        className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-brand-500 to-brand-700 text-[11px] font-semibold text-paper ring-2 ring-ink-950 transition hover:brightness-110"
      >
        {initials}
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-40 mt-2 w-64 animate-fadeIn rounded-xl bg-ink-850 p-1.5 shadow-overlay">
          <div className="px-2.5 py-2">
            <div className="truncate text-[13px] font-medium text-slate-50">{session?.user.full_name}</div>
            <div className="truncate text-xs text-slate-500">{session?.user.email}</div>
          </div>
          <div className="my-1 border-t border-white/[0.07]" />
          <div className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium text-slate-500">Theme</div>
          <div className="mx-1.5 mb-1.5 grid grid-cols-3 gap-0.5 rounded-lg bg-white/[0.05] p-[3px]" role="radiogroup" aria-label="Theme">
            {THEME_OPTIONS.map((o) => (
              <button
                key={o.id}
                type="button"
                role="radio"
                aria-checked={pref === o.id}
                onClick={() => setPref(o.id)}
                className={cn(
                  "flex h-7 items-center justify-center gap-1.5 rounded-md text-xs font-medium transition",
                  pref === o.id ? "bg-ink-900 text-slate-50 shadow-card dark:bg-white/[0.1]" : "text-slate-500 hover:text-slate-200",
                )}
              >
                <o.icon className="h-3.5 w-3.5" /> {o.label}
              </button>
            ))}
          </div>
          <div className="my-1 border-t border-white/[0.07]" />
          <button
            type="button"
            role="menuitem"
            onClick={() => logout()}
            className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-[13px] text-slate-300 hover:bg-white/[0.06] hover:text-slate-50"
          >
            <LogOut className="h-4 w-4 text-slate-500" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}

function Breadcrumbs() {
  const { pathname } = useLocation();
  const parts = pathname.split("/").filter(Boolean);
  const root = parts.length ? ALL_ITEMS.find((i) => i.to === `/${parts[0]}`) : ALL_ITEMS.find((i) => i.to === "/");
  if (!root) return null;
  return (
    <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px]">
      <root.icon className="h-4 w-4 shrink-0 text-slate-500" />
      {parts.length > 1 ? (
        <Link to={root.to} className="shrink-0 text-slate-500 hover:text-slate-200">{root.label}</Link>
      ) : (
        <span className="font-medium text-slate-100">{root.label}</span>
      )}
      {parts.length > 1 && (
        <>
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-600" />
          <span className="truncate font-mono text-xs font-medium text-slate-200" title={parts[1]}>
            {/^[0-9a-f-]{32,36}$/i.test(parts[1]) ? `${parts[1].slice(0, 8)}…` : parts[1]}
          </span>
        </>
      )}
    </nav>
  );
}

export function Layout() {
  const qc = useQueryClient();
  const { resolved, toggle } = useTheme();
  const navigate = useNavigate();
  const location = useLocation();
  const [drawer, setDrawer] = useState(false);
  const [palette, setPalette] = useState(false);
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

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => setDrawer(false), [location.pathname]);
  useEffect(() => {
    document.querySelector("main")?.scrollTo?.({ top: 0 });
    window.scrollTo({ top: 0 });
  }, [location.pathname]);

  const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

  return (
    <div className="min-h-full">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[60] focus:rounded-md focus:bg-ink-900 focus:px-3 focus:py-2 focus:text-sm focus:shadow-overlay">
        Skip to content
      </a>

      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[248px] border-r border-white/[0.06] lg:block">
        <Sidebar pendingCount={pendingCount} />
      </aside>

      {drawer && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 animate-fadeIn bg-ink-950/60 backdrop-blur-[2px] dark:bg-black/60" onClick={() => setDrawer(false)} />
          <div className="absolute inset-y-0 left-0 w-[272px] animate-fadeIn bg-ink-950 shadow-overlay">
            <IconButton label="Close navigation" onClick={() => setDrawer(false)} className="absolute right-2 top-3">
              <X />
            </IconButton>
            <Sidebar pendingCount={pendingCount} onNavigate={() => setDrawer(false)} />
          </div>
        </div>
      )}

      <div className="lg:pl-[248px]">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-white/[0.06] bg-ink-950/75 px-4 backdrop-blur-xl backdrop-saturate-150 sm:px-6 lg:px-8">
          <IconButton label="Open navigation" onClick={() => setDrawer(true)} className="-ml-1.5 lg:hidden">
            <Menu />
          </IconButton>
          <div className="min-w-0 flex-1">
            <Breadcrumbs />
          </div>

          <button
            type="button"
            onClick={() => setPalette(true)}
            className="hidden h-8 w-64 items-center gap-2 rounded-md bg-ink-900 px-2.5 text-[13px] text-slate-500 shadow-card transition hover:text-slate-300 md:flex dark:bg-white/[0.04]"
          >
            <Search className="h-3.5 w-3.5" />
            <span className="flex-1 text-left">Search or jump to…</span>
            <span className="kbd">{isMac ? "⌘" : "Ctrl"}</span>
            <span className="kbd">K</span>
          </button>
          <IconButton label="Search" onClick={() => setPalette(true)} className="md:hidden">
            <Search />
          </IconButton>

          <div
            className="hidden items-center gap-1.5 rounded-full px-2 py-1 text-[11px] font-medium text-slate-500 sm:flex"
            role="status"
            title={connected ? "Receiving live updates" : "Reconnecting to live updates"}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full", connected ? "animate-pulseRing bg-emerald-500" : "bg-amber-500")} />
            {connected ? "Live" : "Reconnecting"}
          </div>

          <button
            type="button"
            onClick={() => navigate("/approvals")}
            aria-label={pendingCount ? `${pendingCount} approvals waiting` : "Approvals"}
            title={pendingCount ? `${pendingCount} approvals waiting` : "No approvals waiting"}
            className="relative inline-flex h-8 w-8 items-center justify-center rounded-md text-slate-500 transition-colors hover:bg-white/[0.06] hover:text-slate-100"
          >
            <Bell className="h-4 w-4" />
            {pendingCount > 0 && <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-signal-500 ring-2 ring-ink-950" />}
          </button>
          <IconButton label={resolved === "dark" ? "Switch to light theme" : "Switch to dark theme"} onClick={toggle}>
            {resolved === "dark" ? <Sun /> : <Moon />}
          </IconButton>
          <UserMenu />
        </header>

        <main id="main" tabIndex={-1} className="outline-none">
          <div key={location.pathname} className="mx-auto max-w-[1360px] animate-fadeIn px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <Outlet />
          </div>
        </main>
      </div>

      <CommandPalette open={palette} onClose={() => setPalette(false)} pendingCount={pendingCount} />
    </div>
  );
}
