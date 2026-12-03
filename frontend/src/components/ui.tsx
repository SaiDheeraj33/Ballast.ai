import clsx from "clsx";
import { Check, Copy, Loader2, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode } from "react";

export function cn(...args: Parameters<typeof clsx>) {
  return clsx(...args);
}

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";

const BUTTON_VARIANTS: Record<Variant, string> = {
  primary:
    "bg-brand-600 text-paper shadow-[0_1px_2px_rgb(16_24_40/0.12),inset_0_1px_0_rgb(255_255_255/0.14)] hover:bg-brand-700 active:bg-brand-800 dark:bg-brand-500 dark:hover:bg-brand-400 dark:active:bg-brand-500",
  secondary:
    "bg-ink-900 text-slate-200 shadow-card hover:bg-ink-800 hover:text-slate-100 dark:bg-white/[0.04] dark:hover:bg-white/[0.08]",
  ghost: "text-slate-400 hover:bg-white/[0.06] hover:text-slate-100",
  danger: "bg-rose-500/[0.08] text-rose-300 shadow-[inset_0_0_0_1px_rgb(var(--rose-500)/0.28)] hover:bg-rose-500/[0.14]",
  success: "bg-emerald-500/[0.10] text-emerald-300 shadow-[inset_0_0_0_1px_rgb(var(--emerald-500)/0.28)] hover:bg-emerald-500/[0.16]",
};

export function Button({
  variant = "secondary",
  size = "md",
  loading,
  icon,
  className,
  children,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" | "lg"; loading?: boolean; icon?: ReactNode }) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium transition-[background-color,color,box-shadow,transform] duration-150 ease-out active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:shrink-0",
        size === "sm" && "h-7 px-2.5 text-xs [&_svg]:h-3.5 [&_svg]:w-3.5",
        size === "md" && "h-9 px-3.5 text-[13px] [&_svg]:h-4 [&_svg]:w-4",
        size === "lg" && "h-11 px-5 text-sm [&_svg]:h-4 [&_svg]:w-4",
        BUTTON_VARIANTS[variant],
        className,
      )}
      disabled={loading || props.disabled}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading ? <Loader2 className="animate-spin" /> : icon}
      {children}
    </button>
  );
}

/** Square icon-only button with an accessible label and a 32px hit area. */
export function IconButton({ label, className, children, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex h-8 w-8 items-center justify-center rounded-md text-slate-500 transition-colors duration-150 hover:bg-white/[0.06] hover:text-slate-100 disabled:opacity-40 [&_svg]:h-4 [&_svg]:w-4",
        className,
      )}
      {...props}
    >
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
    <section className={cn("card", className)}>
      {(title || action) && (
        <header className="flex items-start justify-between gap-4 border-b border-white/[0.06] px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="text-[13.5px] font-semibold tracking-[-0.005em] text-slate-100">{title}</h2>
            {subtitle && <div className="mt-0.5 text-xs text-slate-500">{subtitle}</div>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

const STATUS_STYLES: Record<string, { cls: string; dot: string; label?: string; pulse?: boolean }> = {
  pending: { cls: "text-slate-300 bg-slate-500/10", dot: "bg-slate-400" },
  running: { cls: "text-sky-300 bg-sky-500/10", dot: "bg-sky-400", pulse: true },
  retrying: { cls: "text-amber-300 bg-amber-500/10", dot: "bg-amber-400", pulse: true },
  waiting: { cls: "text-violet-300 bg-violet-500/10", dot: "bg-violet-400", pulse: true },
  waiting_approval: { cls: "text-orange-300 bg-orange-500/10", dot: "bg-orange-400", label: "awaiting approval", pulse: true },
  compensating: { cls: "text-orange-300 bg-orange-500/10", dot: "bg-orange-400", pulse: true },
  compensated: { cls: "text-orange-300 bg-orange-500/10", dot: "bg-orange-400", label: "rolled back" },
  completed: { cls: "text-emerald-300 bg-emerald-500/10", dot: "bg-emerald-400" },
  approved: { cls: "text-emerald-300 bg-emerald-500/10", dot: "bg-emerald-400" },
  rejected: { cls: "text-rose-300 bg-rose-500/10", dot: "bg-rose-400" },
  failed: { cls: "text-rose-300 bg-rose-500/10", dot: "bg-rose-500" },
  expired: { cls: "text-slate-400 bg-slate-500/10", dot: "bg-slate-500" },
  cancelled: { cls: "text-slate-400 bg-slate-500/10", dot: "bg-slate-500" },
  skipped: { cls: "text-slate-500 bg-white/[0.03]", dot: "bg-slate-600" },
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const s = STATUS_STYLES[status] || STATUS_STYLES.pending;
  return (
    <span className={cn("inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-full px-2 text-[11px] font-medium capitalize", s.cls, className)}>
      <span className="relative flex h-1.5 w-1.5">
        {s.pulse && <span className={cn("absolute inset-0 animate-ping rounded-full opacity-60", s.dot)} />}
        <span className={cn("relative h-1.5 w-1.5 rounded-full", s.dot)} />
      </span>
      {s.label || status.replace(/_/g, " ")}
    </span>
  );
}

const PILL_TONES: Record<string, string> = {
  slate: "bg-white/[0.05] text-slate-400 ring-white/[0.08]",
  indigo: "bg-indigo-500/10 text-indigo-300 ring-indigo-500/20",
  cyan: "bg-cyan-500/10 text-cyan-300 ring-cyan-500/20",
  amber: "bg-amber-500/10 text-amber-300 ring-amber-500/20",
  rose: "bg-rose-500/10 text-rose-300 ring-rose-500/20",
  emerald: "bg-emerald-500/10 text-emerald-300 ring-emerald-500/20",
  violet: "bg-violet-500/10 text-violet-300 ring-violet-500/20",
  orange: "bg-orange-500/10 text-orange-300 ring-orange-500/20",
  sky: "bg-sky-500/10 text-sky-300 ring-sky-500/20",
};

export function Pill({ children, tone = "slate", className }: { children: ReactNode; tone?: string; className?: string }) {
  return (
    <span className={cn("inline-flex h-5 items-center gap-1 whitespace-nowrap rounded px-1.5 text-[11px] font-medium ring-1 ring-inset [&_svg]:h-3 [&_svg]:w-3", PILL_TONES[tone] ?? PILL_TONES.slate, className)}>
      {children}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("h-5 w-5 animate-spin text-slate-500", className)} aria-label="Loading" />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("skeleton", className)} aria-hidden />;
}

/** Content-shaped placeholder: header, a metric row and a table, instead of a lone spinner. */
export function PageLoader() {
  return (
    <div className="animate-fadeIn space-y-6" role="status" aria-label="Loading">
      <div className="flex items-end justify-between">
        <div className="space-y-2">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-6 w-56" />
        </div>
        <Skeleton className="h-9 w-32" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="card space-y-3 p-4">
            <Skeleton className="h-3 w-20" />
            <Skeleton className="h-7 w-16" />
          </div>
        ))}
      </div>
      <div className="card space-y-3 p-5">
        {[0, 1, 2, 3, 4].map((i) => (
          <Skeleton key={i} className="h-4" />
        ))}
      </div>
    </div>
  );
}

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && (
        <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-ink-950 text-slate-500 shadow-card [&_svg]:h-5 [&_svg]:w-5">
          {icon}
        </div>
      )}
      <div className="text-sm font-semibold text-slate-200">{title}</div>
      {children && <div className="mt-1 max-w-sm text-[13px] leading-relaxed text-slate-500">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions, icon, eyebrow }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; icon?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <div className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div className="flex min-w-0 items-start gap-3.5">
        {icon && (
          <div className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-ink-900 text-indigo-400 shadow-card [&_svg]:h-[18px] [&_svg]:w-[18px]">
            {icon}
          </div>
        )}
        <div className="min-w-0">
          {eyebrow && <div className="eyebrow mb-1">{eyebrow}</div>}
          <h1 className="text-[22px] font-semibold leading-tight tracking-[-0.02em] text-slate-50">{title}</h1>
          {subtitle && <p className="mt-1 max-w-3xl text-[13.5px] text-slate-500">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function Modal({ open, onClose, title, children, width = "max-w-2xl", footer }: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  width?: string;
  footer?: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    const first = panel.current?.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? panel.current)?.focus();
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key !== "Tab" || !panel.current) return;
      const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (!items.length) return;
      const [a, z] = [items[0], items[items.length - 1]];
      if (e.shiftKey && document.activeElement === a) {
        e.preventDefault();
        z.focus();
      } else if (!e.shiftKey && document.activeElement === z) {
        e.preventDefault();
        a.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      previous?.focus?.();
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink-950/60 p-4 pt-[8vh] backdrop-blur-[3px] dark:bg-black/60" onMouseDown={onClose}>
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={cn("w-full animate-scaleIn rounded-xl bg-ink-850 shadow-overlay outline-none", width)}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/[0.07] px-5 py-3.5">
          <h2 id={titleId} className="text-sm font-semibold text-slate-50">{title}</h2>
          <IconButton label="Close dialog" onClick={onClose} className="-mr-1.5 h-7 w-7">
            <X />
          </IconButton>
        </div>
        <div className="max-h-[72vh] overflow-y-auto p-5">{children}</div>
        {footer && <div className="flex justify-end gap-2 rounded-b-xl border-t border-white/[0.07] bg-ink-950/50 px-5 py-3">{footer}</div>}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (v: T) => void; label?: string }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, i: number) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const n = (i + d + tabs.length) % tabs.length;
    onChange(tabs[n].id);
    refs.current[n]?.focus();
  };
  return (
    <div role="tablist" aria-label={label} className="inline-flex max-w-full gap-0.5 overflow-x-auto rounded-lg bg-white/[0.05] p-[3px] [scrollbar-width:none]">
      {tabs.map((t, i) => {
        const active = value === t.id;
        return (
          <button
            key={t.id}
            ref={(el) => (refs.current[i] = el)}
            role="tab"
            type="button"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            onKeyDown={(e) => onKey(e, i)}
            onClick={() => onChange(t.id)}
            className={cn(
              "h-7 whitespace-nowrap rounded-md px-3 text-xs font-medium transition-[background-color,color,box-shadow] duration-150",
              active ? "bg-ink-900 text-slate-50 shadow-card dark:bg-white/[0.10]" : "text-slate-500 hover:text-slate-200",
            )}
          >
            {t.label}
          </button>
        );
      })}
    </div>
  );
}

export function JsonView({ value, className, maxHeight = "max-h-96" }: { value: unknown; className?: string; maxHeight?: string }) {
  const text = JSON.stringify(value, null, 2) ?? "null";
  const html = text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g, (m) => {
      let cls = "text-amber-300"; // number
      if (/^"/.test(m)) cls = /:$/.test(m) ? "text-indigo-300" : "text-emerald-300";
      else if (/true|false/.test(m)) cls = "text-cyan-300";
      else if (/null/.test(m)) cls = "text-slate-500";
      return `<span class="${cls}">${m}</span>`;
    });
  return (
    <pre
      className={cn("overflow-auto rounded-lg bg-ink-950 p-3 font-mono text-[11.5px] leading-relaxed text-slate-300 ring-1 ring-inset ring-white/[0.06]", maxHeight, className)}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

const STAT_TONES: Record<string, string> = {
  indigo: "text-indigo-400 bg-indigo-500/10",
  emerald: "text-emerald-400 bg-emerald-500/10",
  violet: "text-violet-400 bg-violet-500/10",
  amber: "text-amber-400 bg-amber-500/10",
  cyan: "text-cyan-400 bg-cyan-500/10",
  rose: "text-rose-400 bg-rose-500/10",
  orange: "text-orange-400 bg-orange-500/10",
  sky: "text-sky-400 bg-sky-500/10",
};

export function StatCard({ label, value, hint, icon, tone = "indigo" }: { label: string; value: ReactNode; hint?: ReactNode; icon?: ReactNode; tone?: string }) {
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="truncate text-[12px] font-medium text-slate-500" title={label}>{label}</div>
        {icon && <div className={cn("flex h-7 w-7 items-center justify-center rounded-md [&_svg]:h-3.5 [&_svg]:w-3.5", STAT_TONES[tone] ?? STAT_TONES.indigo)}>{icon}</div>}
      </div>
      <div className="mt-2 font-mono text-[26px] font-medium leading-none tracking-[-0.03em] text-slate-50">{value}</div>
      {hint && <div className="mt-2 text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function CopyText({ text, display }: { text: string; display?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      title="Copy to clipboard"
      aria-label={`Copy ${display ?? text}`}
      onClick={() => {
        navigator.clipboard?.writeText(text);
        setCopied(true);
        setTimeout(() => setCopied(false), 1200);
      }}
      className="group inline-flex items-center gap-1 rounded font-mono text-xs text-slate-400 hover:text-slate-100"
    >
      {copied ? <span className="text-emerald-400">copied</span> : display ?? text}
      {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3 opacity-0 transition-opacity group-hover:opacity-60" />}
    </button>
  );
}

export function Toggle({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label?: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors duration-150 disabled:opacity-50",
        checked ? "bg-emerald-500" : "bg-white/[0.14]",
      )}
    >
      <span
        className={cn(
          "absolute left-0.5 h-4 w-4 rounded-full bg-paper shadow-[0_1px_2px_rgb(16_24_40/0.25)] transition-transform duration-200 ease-premium",
          checked && "translate-x-4",
        )}
      />
    </button>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}
