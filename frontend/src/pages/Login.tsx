import { ArrowRight, CalendarCheck, Check, Moon, ShieldCheck, Sun } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Logo } from "../components/Layout";
import { Button, cn, IconButton } from "../components/ui";
import { errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";

const DEMO_ACCOUNTS = [
  { email: "admin@acme.test", role: "Admin", org: "Acme Fintech", hint: "Everything, incl. members & keys" },
  { email: "ops@acme.test", role: "Operator", org: "Acme Fintech", hint: "Runs calls and workflows" },
  { email: "reviewer@acme.test", role: "Reviewer", org: "Acme Fintech", hint: "Decides compliance approvals" },
  { email: "dev@acme.test", role: "Developer", org: "Acme Fintech", hint: "Agents, templates, chaos" },
  { email: "admin@globex.test", role: "Admin", org: "Globex Bank", hint: "A second, isolated tenant" },
  { email: "consultant@demo.test", role: "Multi-tenant", org: "Acme + Globex", hint: "Switch organisations" },
];

const STEPS = [
  { label: "verify_insurance", detail: "Star Health · eligible", done: true },
  { label: "book_appointment", detail: "Dr. Rao · Thu 11:30", done: true },
  { label: "post_call.analyze", detail: "sentiment positive · QA 100", done: true },
  { label: "follow_up.email", detail: "queued, idempotent", done: false },
];

/** The signature visual: one live call, and the durable workflow it drives underneath. */
function LiveCallPreview() {
  return (
    <div className="card w-full max-w-[440px] overflow-hidden" aria-hidden>
      <div className="flex items-center gap-3 border-b border-white/[0.06] px-4 py-3">
        <div className="relative">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-gradient-to-br from-emerald-400 to-teal-500 text-sm font-semibold text-paper">M</div>
          <span className="absolute -bottom-0.5 -right-0.5 h-3 w-3 rounded-full bg-signal-500 ring-2 ring-ink-900" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[13px] font-semibold text-slate-100">Maya · CityCare front desk</div>
          <div className="font-mono text-[11px] text-slate-500">inbound · 02:14</div>
        </div>
        <div className="flex h-6 items-end gap-[3px]">
          {[0.5, 0.9, 0.6, 1, 0.7, 0.4, 0.8].map((h, i) => (
            <span key={i} className="w-[3px] origin-bottom animate-wave rounded-full bg-signal-500" style={{ height: `${h * 100}%`, animationDelay: `${i * 0.12}s` }} />
          ))}
        </div>
      </div>
      <div className="space-y-2.5 px-4 py-3.5 text-[12.5px] leading-relaxed">
        <div className="max-w-[85%] rounded-xl rounded-tl-sm bg-white/[0.05] px-3 py-2 text-slate-300">
          You're covered by Star Health. The earliest dermatology slot is Thursday at 11:30 with Dr. Rao. Shall I book it?
        </div>
        <div className="ml-auto max-w-[60%] rounded-xl rounded-tr-sm bg-brand-600 px-3 py-2 text-paper dark:bg-brand-500">Yes, the first one please.</div>
      </div>
      <div className="border-t border-white/[0.06] bg-ink-950/60 px-4 py-3">
        <div className="eyebrow mb-2">Durable workflow · postcall-7f3a</div>
        <ol className="relative space-y-2 pl-5">
          <span className="absolute bottom-1.5 left-[6px] top-1.5 w-px bg-white/[0.1]" />
          {STEPS.map((s) => (
            <li key={s.label} className="relative flex items-center justify-between gap-3">
              <span className={cn("absolute -left-5 flex h-[13px] w-[13px] items-center justify-center rounded-full", s.done ? "bg-emerald-500" : "bg-ink-900 ring-2 ring-signal-500")}>
                {s.done && <Check className="h-2.5 w-2.5 text-paper" strokeWidth={3} />}
              </span>
              <span className="font-mono text-[11.5px] text-slate-200">{s.label}</span>
              <span className="truncate text-[11px] text-slate-500">{s.detail}</span>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}

export default function Login() {
  const { login } = useAuth();
  const { resolved, toggle } = useTheme();
  const [email, setEmail] = useState("admin@acme.test");
  const [password, setPassword] = useState("Demo@12345");
  const [loading, setLoading] = useState(false);

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setLoading(true);
    try {
      await login(email, password);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="grid min-h-full lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden border-r border-white/[0.06] bg-ink-900/40 lg:flex lg:flex-col lg:p-12 xl:p-16">
        {/* faint chart-paper grid */}
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.5] [mask-image:radial-gradient(ellipse_at_30%_40%,black,transparent_75%)]"
          style={{
            backgroundImage: "linear-gradient(rgb(var(--white) / 0.05) 1px, transparent 1px), linear-gradient(90deg, rgb(var(--white) / 0.05) 1px, transparent 1px)",
            backgroundSize: "32px 32px",
          }}
        />
        <div className="relative">
          <Logo />
        </div>
        <div className="relative mt-auto">
          <div className="eyebrow mb-4 flex items-center gap-2">
            <span className="h-px w-6 bg-signal-500" /> Voice agents on a durable engine
          </div>
          <h1 className="max-w-lg text-[40px] font-semibold leading-[1.08] tracking-[-0.03em] text-slate-50 xl:text-[44px]">
            AI agents that talk to customers — and never drop the work.
          </h1>
          <p className="mt-4 max-w-md text-[15px] leading-relaxed text-slate-400">
            Every booking, payment promise and follow-up runs as a fault-tolerant workflow. Crash a worker mid-call and it picks up exactly where it left off.
          </p>
          <div className="mt-10">
            <LiveCallPreview />
          </div>
          <div className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-[12.5px] text-slate-500">
            <span className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5 text-emerald-500" /> Tenant-isolated · audited</span>
            <span className="flex items-center gap-1.5"><CalendarCheck className="h-3.5 w-3.5 text-emerald-500" /> Exactly-once side effects</span>
          </div>
        </div>
      </section>

      <section className="relative flex items-center justify-center p-6 sm:p-12">
        <IconButton label={resolved === "dark" ? "Switch to light theme" : "Switch to dark theme"} onClick={toggle} className="absolute right-4 top-4">
          {resolved === "dark" ? <Sun /> : <Moon />}
        </IconButton>
        <div className="w-full max-w-[420px]">
          <div className="mb-10 lg:hidden">
            <Logo />
          </div>
          <h2 className="text-[26px] font-semibold tracking-[-0.025em] text-slate-50">Sign in to Ballast</h2>
          <p className="mt-1.5 text-[13.5px] text-slate-500">Pick a demo account below — the password is pre-filled.</p>
          <form onSubmit={submit} className="mt-7 space-y-4">
            <div>
              <label htmlFor="email" className="label">Email</label>
              <input id="email" className="input h-10" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" inputMode="email" required />
            </div>
            <div>
              <label htmlFor="password" className="label">Password</label>
              <input id="password" className="input h-10" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
            </div>
            <Button variant="primary" size="lg" className="w-full" loading={loading} type="submit">
              Sign in <ArrowRight />
            </Button>
          </form>

          <div className="mt-9">
            <div className="mb-2.5 flex items-center gap-3">
              <span className="label !mb-0">Demo accounts</span>
              <span className="h-px flex-1 bg-white/[0.07]" />
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Demo accounts">
              {DEMO_ACCOUNTS.map((a) => {
                const selected = email === a.email;
                return (
                  <button
                    key={a.email}
                    type="button"
                    role="radio"
                    aria-checked={selected}
                    onClick={() => {
                      setEmail(a.email);
                      setPassword("Demo@12345");
                    }}
                    className={cn(
                      "rounded-lg p-3 text-left transition-[box-shadow,background-color] duration-150",
                      selected
                        ? "bg-indigo-500/[0.06] shadow-[inset_0_0_0_1.5px_rgb(var(--indigo-500))]"
                        : "bg-ink-900 shadow-card hover:shadow-raised dark:bg-white/[0.03]",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[12.5px] font-semibold text-slate-100">{a.role}</span>
                      <span className="truncate text-[10.5px] text-slate-500">{a.org}</span>
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[11px] text-slate-400">{a.email}</div>
                    <div className="mt-1 text-[11px] leading-snug text-slate-500">{a.hint}</div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
