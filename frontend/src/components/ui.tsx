import clsx from "clsx";
import { Loader2, X } from "lucide-react";
import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";

export function cn(...args: Parameters<typeof clsx>) {
  return clsx(...args);
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";

export function Button({
  variant = "secondary",
  size = "md",
  loading,
  icon,
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; loading?: boolean; icon?: ReactNode }) {
  const variants: Record<Variant, string> = {
    primary:
      "bg-gradient-to-b from-indigo-500 to-indigo-600 text-white shadow-glow hover:from-indigo-400 hover:to-indigo-500 border border-indigo-400/30",
    secondary: "bg-white/[0.04] text-slate-200 border border-white/10 hover:bg-white/[0.08]",
    ghost: "text-slate-300 hover:bg-white/[0.06] border border-transparent",
    danger: "bg-rose-500/10 text-rose-300 border border-rose-500/30 hover:bg-rose-500/20",
    success: "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-3.5 py-2 text-sm",
        variants[variant],
        className,
      )}
      disabled={loading || props.disabled}
      {...props}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : icon}
      {children}
    </button>
  );
}

export function Card({ className, children, title, action, subtitle }: {
  className?: string;
  children: ReactNode;
  title?: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={cn("card", className)}>
      {(title || action) && (
        <div className="flex items-start justify-between gap-4 border-b border-white/[0.06] px-5 py-3.5">
          <div>
            <div className="text-sm font-semibold text-slate-100">{title}</div>
            {subtitle && <div className="mt-0.5 text-xs text-slate-500">{subtitle}</div>}
          </div>
          {action}
        </div>
      )}
      {children}
    </div>
  );
}

const STATUS_STYLES: Record<string, { cls: string; dot: string; label?: string; pulse?: boolean }> = {
  pending: { cls: "text-slate-300 bg-slate-500/10 border-slate-500/20", dot: "bg-slate-400" },
  running: { cls: "text-sky-300 bg-sky-500/10 border-sky-500/25", dot: "bg-sky-400", pulse: true },
  retrying: { cls: "text-amber-300 bg-amber-500/10 border-amber-500/25", dot: "bg-amber-400", pulse: true },
  waiting: { cls: "text-violet-300 bg-violet-500/10 border-violet-500/25", dot: "bg-violet-400", pulse: true },
  waiting_approval: { cls: "text-violet-300 bg-violet-500/10 border-violet-500/25", dot: "bg-violet-400", label: "awaiting approval", pulse: true },
  compensating: { cls: "text-orange-300 bg-orange-500/10 border-orange-500/25", dot: "bg-orange-400", pulse: true },
  compensated: { cls: "text-orange-300 bg-orange-500/10 border-orange-500/25", dot: "bg-orange-400", label: "rolled back" },
  completed: { cls: "text-emerald-300 bg-emerald-500/10 border-emerald-500/25", dot: "bg-emerald-400" },
  approved: { cls: "text-emerald-300 bg-emerald-500/10 border-emerald-500/25", dot: "bg-emerald-400" },
  rejected: { cls: "text-rose-300 bg-rose-500/10 border-rose-500/25", dot: "bg-rose-400" },
  failed: { cls: "text-rose-300 bg-rose-500/10 border-rose-500/25", dot: "bg-rose-500" },
  expired: { cls: "text-slate-400 bg-slate-500/10 border-slate-500/20", dot: "bg-slate-500" },
  cancelled: { cls: "text-slate-400 bg-slate-500/10 border-slate-500/20", dot: "bg-slate-500" },
  skipped: { cls: "text-slate-500 bg-white/[0.02] border-white/10", dot: "bg-slate-600" },
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const s = STATUS_STYLES[status] || STATUS_STYLES.pending;
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium capitalize", s.cls, className)}>
      <span className={cn("h-1.5 w-1.5 rounded-full", s.dot, s.pulse && "animate-pulse")} />
      {s.label || status.replace(/_/g, " ")}
    </span>
  );
}

export function Pill({ children, tone = "slate", className }: { children: ReactNode; tone?: string; className?: string }) {
  const tones: Record<string, string> = {
    slate: "bg-white/[0.04] text-slate-300 border-white/10",
    indigo: "bg-indigo-500/10 text-indigo-300 border-indigo-500/25",
    cyan: "bg-cyan-500/10 text-cyan-300 border-cyan-500/25",
    amber: "bg-amber-500/10 text-amber-300 border-amber-500/25",
    rose: "bg-rose-500/10 text-rose-300 border-rose-500/25",
    emerald: "bg-emerald-500/10 text-emerald-300 border-emerald-500/25",
    violet: "bg-violet-500/10 text-violet-300 border-violet-500/25",
    orange: "bg-orange-500/10 text-orange-300 border-orange-500/25",
  };
  return <span className={cn("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium", tones[tone], className)}>{children}</span>;
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("h-5 w-5 animate-spin text-slate-500", className)} />;
}

export function PageLoader() {
  return (
    <div className="flex h-64 items-center justify-center">
      <Spinner className="h-6 w-6" />
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && <div className="mb-3 rounded-xl border border-white/10 bg-white/[0.03] p-3 text-slate-400">{icon}</div>}
      <div className="text-sm font-medium text-slate-200">{title}</div>
      {children && <div className="mt-1 max-w-md text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions, icon }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="flex items-center gap-3">
        {icon && <div className="rounded-xl border border-indigo-400/20 bg-indigo-500/10 p-2.5 text-indigo-300">{icon}</div>}
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white">{title}</h1>
          {subtitle && <p className="mt-0.5 text-sm text-slate-400">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Modal({ open, onClose, title, children, width = "max-w-2xl", footer }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  width?: string;
  footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4 pt-[6vh] backdrop-blur-sm" onMouseDown={onClose}>
      <div className={cn("card w-full animate-fadeIn border-white/10 bg-ink-900", width)} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-white/[0.06] px-5 py-3.5">
          <div className="text-sm font-semibold text-white">{title}</div>
          <button onClick={onClose} className="rounded-md p-1 text-slate-400 hover:bg-white/10 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="max-h-[75vh] overflow-y-auto p-5">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-white/[0.06] px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="flex gap-1 rounded-lg border border-white/[0.06] bg-ink-950/60 p-1">
      {tabs.map((t) => (
        <button
          key={t.id}
          onClick={() => onChange(t.id)}
          className={cn(
            "rounded-md px-3 py-1.5 text-xs font-medium transition",
            value === t.id ? "bg-white/10 text-white shadow" : "text-slate-400 hover:text-slate-200",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function JsonView({ value, className, maxHeight = "max-h-96" }: { value: unknown; className?: string; maxHeight?: string }) {
  const text = JSON.stringify(value, null, 2) ?? "null";
  const html = text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g, (m) => {
      let cls = "text-amber-200"; // number
      if (/^"/.test(m)) cls = /:$/.test(m) ? "text-indigo-300" : "text-emerald-200";
      else if (/true|false/.test(m)) cls = "text-cyan-300";
      else if (/null/.test(m)) cls = "text-slate-500";
      return `<span class="${cls}">${m}</span>`;
    });
  return (
    <pre
      className={cn("overflow-auto rounded-lg border border-white/[0.06] bg-ink-950/80 p-3 font-mono text-[11.5px] leading-relaxed text-slate-300", maxHeight, className)}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

export function StatCard({ label, value, hint, icon, tone = "indigo" }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: string }) {
  const tones: Record<string, string> = {
    indigo: "from-indigo-500/20 text-indigo-300",
    emerald: "from-emerald-500/20 text-emerald-300",
    violet: "from-violet-500/20 text-violet-300",
    amber: "from-amber-500/20 text-amber-300",
    cyan: "from-cyan-500/20 text-cyan-300",
    rose: "from-rose-500/20 text-rose-300",
  };
  return (
    <div className="card relative overflow-hidden p-4">
      <div className={cn("pointer-events-none absolute -right-6 -top-6 h-24 w-24 rounded-full bg-gradient-to-br to-transparent blur-2xl", tones[tone])} />
      <div className="flex items-center justify-between">
        <div className="text-xs font-medium text-slate-400">{label}</div>
        {icon && <div className={cn("opacity-80", tones[tone].split(" ")[1])}>{icon}</div>}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight text-white">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function CopyText({ text, display }: { text: string; display?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      title="Copy"
      onClick={() => {
        navigator.clipboard?.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 1200);
      }}
      className="font-mono text-xs text-slate-400 hover:text-slate-200"
    >
      {copied ? "copied" : display ?? text}
    </button>
  );
}

export function Toggle({ checked, onChange, disabled }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative h-5 w-9 rounded-full border transition disabled:opacity-50",
        checked ? "border-emerald-400/40 bg-emerald-500/60" : "border-white/10 bg-white/10",
      )}
    >
      <span className={cn("absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-all", checked ? "left-[18px]" : "left-0.5")} />
    </button>
  );
}
