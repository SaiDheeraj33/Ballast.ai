import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, Bot, CheckCircle2, Play, Plug, Save, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { toast } from "sonner";
import { StartExecutionModal } from "../components/StartExecution";
import { WorkflowGraph } from "../components/WorkflowGraph";
import { Button, Card, JsonView, PageLoader, Pill, Tabs, Toggle } from "../components/ui";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ago } from "../lib/format";
import type { ActionSpec, Template, TemplateDefinition } from "../lib/types";

export default function TemplateDetail() {
  const { key = "" } = useParams();
  const { can } = useAuth();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["template", key], queryFn: () => api<Template>(`/templates/${key}`) });
  const actions = useQuery({ queryKey: ["actions"], queryFn: () => api<{ items: ActionSpec[] }>("/actions") });
  const [tab, setTab] = useState<"graph" | "editor" | "actions">("graph");
  const [draft, setDraft] = useState("");
  const [changelog, setChangelog] = useState("");
  const [validation, setValidation] = useState<{ valid: boolean; errors: { path: string; message: string }[] } | null>(null);
  const [saving, setSaving] = useState(false);
  const [startOpen, setStartOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  useEffect(() => {
    if (q.data?.definition) setDraft(JSON.stringify(q.data.definition, null, 2));
  }, [q.data?.definition]);

  const parsed = useMemo<{ def?: TemplateDefinition; error?: string }>(() => {
    try {
      return { def: JSON.parse(draft) };
    } catch (e) {
      return { error: (e as Error).message };
    }
  }, [draft]);

  // live server-side validation (debounced)
  useEffect(() => {
    if (tab !== "editor" || !parsed.def) return;
    const t = setTimeout(() => {
      api<{ valid: boolean; errors: any[] }>("/templates/validate", { body: { definition: parsed.def } })
        .then(setValidation)
        .catch(() => undefined);
    }, 400);
    return () => clearTimeout(t);
  }, [draft, tab, parsed.def]);

  if (q.isLoading || !q.data) return <PageLoader />;
  const t = q.data;
  const def = t.definition!;
  const step = def.steps.find((s) => s.id === selected);
  const dirty = draft !== JSON.stringify(def, null, 2);

  const publish = async () => {
    if (!parsed.def) return;
    setSaving(true);
    try {
      const res = await api<Template>(`/templates/${key}/versions`, { body: { definition: parsed.def, changelog } });
      toast.success(`Published v${res.current_version}. Running executions keep their pinned version.`);
      setChangelog("");
      qc.invalidateQueries({ queryKey: ["template", key] });
      qc.invalidateQueries({ queryKey: ["templates"] });
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  const toggleActive = async (v: boolean) => {
    try {
      await api(`/templates/${key}`, { method: "PATCH", body: { is_active: v } });
      qc.invalidateQueries({ queryKey: ["template", key] });
      toast.success(v ? "Template activated" : "Template deactivated — new executions are blocked");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <Link to="/templates" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-300"><ArrowLeft className="h-3.5 w-3.5" /> Templates</Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-semibold text-white">{t.name}</h1>
            <p className="mt-1 max-w-3xl text-sm text-slate-400">{t.description}</p>
            <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
              <Pill tone="indigo">v{t.current_version}</Pill><span className="font-mono">{t.key}</span>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <span className="flex items-center gap-2 text-xs text-slate-400">Active <Toggle checked={t.is_active} onChange={toggleActive} disabled={!can("templates:write")} /></span>
            {can("executions:start") && <Button variant="primary" icon={<Play className="h-4 w-4" />} onClick={() => setStartOpen(true)} disabled={!t.is_active}>Start</Button>}
          </div>
        </div>
      </div>

      <Tabs value={tab} onChange={setTab} tabs={[{ id: "graph", label: "Visual" }, { id: "editor", label: "Definition editor" }, { id: "actions", label: "Action catalog" }]} />

      {tab === "graph" && (
        <div className="grid gap-5 xl:grid-cols-[1.4fr_1fr]">
          <Card title="Step graph" subtitle="Click a step to see its definition"><div className="p-3"><WorkflowGraph specs={def.steps} selected={selected} onSelect={setSelected} height={640} /></div></Card>
          <div className="space-y-5">
            <Card title={step ? step.name : "Configuration"} subtitle={step ? `${step.type}${step.action ? " · " + step.action : ""}` : "Template-level config available to expressions as config.*"}>
              <div className="p-4"><JsonView value={step ?? def.config} maxHeight="max-h-80" /></div>
            </Card>
            <Card title="Versions">
              <div className="divide-y divide-white/[0.04]">
                {t.versions?.map((v) => (
                  <div key={v.version} className="flex items-center justify-between px-4 py-2.5 text-sm">
                    <div><span className="font-mono text-indigo-300">v{v.version}</span> <span className="ml-2 text-slate-300">{v.changelog}</span></div>
                    <span className="text-xs text-slate-500">{v.step_count} steps · {ago(v.created_at)}</span>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        </div>
      )}

      {tab === "editor" && (
        <div className="grid gap-5 xl:grid-cols-[1.5fr_1fr]">
          <Card title="definition.json" subtitle="Expressions start with “=” — e.g. =steps.risk_policy.output.decision == 'review'">
            <textarea
              spellCheck={false}
              className="h-[640px] w-full resize-none bg-ink-950/80 p-4 font-mono text-[12px] leading-relaxed text-slate-200 outline-none"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              readOnly={!can("templates:write")}
            />
          </Card>
          <div className="space-y-5">
            <Card title="Validation" subtitle="Schema, action registry, safe-expression and step-ordering checks run on the server">
              <div className="p-4 text-sm">
                {parsed.error ? (
                  <div className="flex gap-2 text-rose-300"><AlertCircle className="h-4 w-4 shrink-0" /> JSON syntax: {parsed.error}</div>
                ) : !validation ? (
                  <div className="text-slate-500">Validating…</div>
                ) : validation.valid ? (
                  <div className="flex items-center gap-2 text-emerald-300"><CheckCircle2 className="h-4 w-4" /> Definition is valid</div>
                ) : (
                  <ul className="space-y-1.5">
                    {validation.errors.map((e, i) => (
                      <li key={i} className="rounded-md border border-rose-500/20 bg-rose-500/[0.07] px-2.5 py-1.5 text-xs">
                        <div className="font-mono text-rose-300">{e.path}</div><div className="text-slate-300">{e.message}</div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </Card>
            {can("templates:write") && (
              <Card title="Publish new version">
                <div className="space-y-3 p-4">
                  <input className="input" placeholder="Changelog, e.g. 'Lower auto-approve threshold to 25'" value={changelog} onChange={(e) => setChangelog(e.target.value)} />
                  <Button variant="primary" className="w-full" icon={<Save className="h-4 w-4" />} loading={saving} disabled={!dirty || !validation?.valid || !!parsed.error} onClick={publish}>
                    Publish v{t.current_version + 1}
                  </Button>
                  <p className="text-xs text-slate-500">Versions are immutable. Executions already running continue on the version they started with — a core durable-execution safety rule.</p>
                </div>
              </Card>
            )}
          </div>
        </div>
      )}

      {tab === "actions" && (
        <Card title="Registered actions" subtitle="Templates can only call these. Each declares its integration, queue, side effects and compensation.">
          <div className="grid gap-3 p-4 md:grid-cols-2 xl:grid-cols-3">
            {actions.data?.items.map((a) => (
              <div key={a.name} className="rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
                <div className="flex items-center gap-2">
                  {a.kind === "ai" ? <Bot className="h-4 w-4 text-cyan-300" /> : a.kind === "integration" ? <Plug className="h-4 w-4 text-emerald-300" /> : <ShieldCheck className="h-4 w-4 text-indigo-300" />}
                  <span className="font-mono text-xs text-slate-200">{a.name}</span>
                </div>
                <div className="mt-1.5 text-xs text-slate-400">{a.description}</div>
                <div className="mt-2 flex flex-wrap gap-1">
                  <Pill tone={a.queue === "ai" ? "cyan" : "slate"}>queue: {a.queue}</Pill>
                  {a.integration && <Pill tone="emerald">tool: {a.integration}</Pill>}
                  {a.side_effect && <Pill tone="amber">side effect</Pill>}
                  {a.compensation && <Pill tone="orange">↺ {a.compensation}</Pill>}
                  <Pill>{a.default_timeout_s}s · {a.default_max_attempts} attempts</Pill>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}
      <StartExecutionModal open={startOpen} onClose={() => setStartOpen(false)} initialTemplate={key} />
    </div>
  );
}
