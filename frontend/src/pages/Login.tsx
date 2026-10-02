import { ArrowRight, Bot, RotateCcw, ShieldCheck, Zap } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Logo } from "../components/Layout";
import { Button, cn } from "../components/ui";
import { errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";

const DEMO_ACCOUNTS = [
  { email: "admin@acme.test", role: "Admin", org: "Acme Fintech", hint: "Everything, incl. members & API keys" },
  { email: "ops@acme.test", role: "Operator", org: "Acme Fintech", hint: "Starts & monitors workflows" },
  { email: "reviewer@acme.test", role: "Reviewer", org: "Acme Fintech", hint: "Decides compliance approvals" },
  { email: "dev@acme.test", role: "Developer", org: "Acme Fintech", hint: "Templates, integrations, chaos" },
  { email: "admin@globex.test", role: "Admin", org: "Globex Bank", hint: "A second, fully isolated tenant" },
  { email: "consultant@demo.test", role: "Multi-tenant", org: "Acme + Globex", hint: "Switch organisations" },
];

const FEATURES = [
  { icon: RotateCcw, title: "Durable execution", text: "Temporal-backed workflows survive worker crashes, timeouts and outages." },
  { icon: Zap, title: "Exactly-once side effects", text: "Idempotency keys and saga compensation keep downstream systems consistent." },
  { icon: Bot, title: "Controlled AI", text: "Local LLMs with schema validation, grounding checks and injection defense." },
  { icon: ShieldCheck, title: "Human-in-the-loop", text: "Role-gated approvals, segregation of duties and a tamper-evident audit log." },
];

export default function Login() {
  const { login } = useAuth();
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
    <div className="grid min-h-full lg:grid-cols-[1.1fr_1fr]">
      <div className="relative hidden overflow-hidden border-r border-white/[0.06] p-12 lg:flex lg:flex-col">
        <div className="pointer-events-none absolute -left-32 top-20 h-96 w-96 rounded-full bg-indigo-600/20 blur-3xl" />
        <div className="pointer-events-none absolute bottom-0 right-0 h-80 w-80 rounded-full bg-cyan-500/10 blur-3xl" />
        <Logo />
        <div className="relative mt-auto max-w-xl">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-indigo-400/20 bg-indigo-500/10 px-3 py-1 text-xs text-indigo-200">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" /> Multi-tenant · Fault-tolerant · AI-assisted
          </div>
          <h1 className="text-4xl font-semibold leading-tight tracking-tight text-white">
            Business processes that <span className="bg-gradient-to-r from-indigo-300 to-cyan-300 bg-clip-text text-transparent">never lose their place.</span>
          </h1>
          <p className="mt-4 text-base text-slate-400">
            Orchestrate onboarding, KYC, invoice approval and support triage across CRMs, registries, ledgers and AI models —
            with automatic retries, rollbacks and full execution history.
          </p>
          <div className="mt-10 grid grid-cols-2 gap-4">
            {FEATURES.map((f) => (
              <div key={f.title} className="card p-4">
                <f.icon className="h-5 w-5 text-indigo-300" />
                <div className="mt-2 text-sm font-semibold text-white">{f.title}</div>
                <div className="mt-1 text-xs leading-relaxed text-slate-400">{f.text}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-center p-6 sm:p-12">
        <div className="w-full max-w-md">
          <div className="mb-8 lg:hidden">
            <Logo />
          </div>
          <h2 className="text-2xl font-semibold tracking-tight text-white">Sign in</h2>
          <p className="mt-1 text-sm text-slate-400">Use a demo account below — password is pre-filled.</p>
          <form onSubmit={submit} className="mt-6 space-y-4">
            <div>
              <label className="label">Email</label>
              <input className="input" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />
            </div>
            <div>
              <label className="label">Password</label>
              <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
            </div>
            <Button variant="primary" className="w-full" loading={loading} type="submit">
              Sign in <ArrowRight className="h-4 w-4" />
            </Button>
          </form>
          <div className="mt-8">
            <div className="label">Demo accounts</div>
            <div className="grid grid-cols-2 gap-2">
              {DEMO_ACCOUNTS.map((a) => (
                <button
                  key={a.email}
                  onClick={() => {
                    setEmail(a.email);
                    setPassword("Demo@12345");
                  }}
                  className={cn(
                    "rounded-lg border p-2.5 text-left transition",
                    email === a.email ? "border-indigo-400/50 bg-indigo-500/10" : "border-white/[0.07] bg-white/[0.02] hover:bg-white/[0.05]",
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-white">{a.role}</span>
                    <span className="text-[10px] text-slate-500">{a.org}</span>
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[10.5px] text-slate-400">{a.email}</div>
                  <div className="mt-1 text-[10.5px] leading-snug text-slate-500">{a.hint}</div>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
