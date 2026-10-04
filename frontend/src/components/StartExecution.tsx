import { useQuery } from "@tanstack/react-query";
import { Bomb, FileUp, Play, Sparkles, Zap } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errorMessage } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { ExecutionSummary, Scenario, Template } from "../lib/types";
import { Button, Modal, Pill, Tabs, cn } from "./ui";

const CATEGORY_TONE: Record<string, string> = {
  "Happy path": "emerald",
  "Human-in-the-loop": "violet",
  "Saga compensation": "amber",
  "AI safety": "cyan",
  "Fault tolerance": "rose",
  Validation: "slate",
  Finance: "indigo",
  Support: "indigo",
};

async function uploadText(filename: string, content: string): Promise<string> {
  const form = new FormData();
  form.append("file", new Blob([content], { type: "text/plain" }), filename);
  const doc = await api<{ id: string }>("/documents", { form, method: "POST" });
  return doc.id;
}

function newKey() {
  return `ui-${crypto.randomUUID()}`;
}

export function StartExecutionModal({ open, onClose, initialTemplate }: { open: boolean; onClose: () => void; initialTemplate?: string }) {
  const [tab, setTab] = useState<"scenarios" | "custom">(initialTemplate ? "custom" : "scenarios");
  const navigate = useNavigate();
  const { can } = useAuth();
  const scenarios = useQuery({ queryKey: ["scenarios"], queryFn: () => api<{ items: Scenario[] }>("/demo/scenarios"), enabled: open });
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => api<{ items: Template[] }>("/templates"), enabled: open });
  const [running, setRunning] = useState<string | null>(null);

  const runScenario = async (sc: Scenario) => {
    setRunning(sc.id);
    try {
      if (sc.chaos || sc.crash_action) {
        if (!can("sandbox:write")) throw new Error("This scenario injects faults; it needs the developer or admin role.");
        await api("/sandbox/chaos", { method: "DELETE" });
        for (const [svc, cfg] of Object.entries(sc.chaos || {})) await api(`/sandbox/chaos/${svc}`, { method: "PUT", body: cfg });
        if (sc.crash_action) await api("/sandbox/chaos/crash-worker", { body: { action: sc.crash_action } });
      }
      const document_ids = await Promise.all(sc.documents.map((d) => uploadText(d.filename, d.content)));
      const ex = await api<ExecutionSummary>("/executions", {
        body: { template_key: sc.template_key, input: { ...sc.input, ...(document_ids.length ? { document_ids } : {}) } },
        headers: { "Idempotency-Key": newKey() },
      });
      toast.success("Execution started", { description: sc.title });
      onClose();
      navigate(`/executions/${ex.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setRunning(null);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Start a workflow execution" width="max-w-4xl">
      <div className="mb-4 flex items-center justify-between">
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "scenarios", label: <span className="flex items-center gap-1.5"><Sparkles className="h-3.5 w-3.5" /> Demo scenarios</span> },
            { id: "custom", label: <span className="flex items-center gap-1.5"><Play className="h-3.5 w-3.5" /> Custom input</span> },
          ]}
        />
        <div className="text-xs text-slate-500">Every start carries an Idempotency-Key — double-clicks can't create duplicates.</div>
      </div>
      {tab === "scenarios" ? (
        <div className="grid gap-3 md:grid-cols-2">
          {(scenarios.data?.items ?? []).map((sc) => (
            <div key={sc.id} className="card flex flex-col p-4 transition hover:border-white/15">
              <div className="flex items-center gap-2">
                <Pill tone={CATEGORY_TONE[sc.category] ?? "slate"}>{sc.category}</Pill>
                {sc.chaos && <Pill tone="rose"><Zap className="h-3 w-3" /> fault injection</Pill>}
                {sc.crash_action && <Pill tone="rose"><Bomb className="h-3 w-3" /> worker crash</Pill>}
                {sc.documents.length > 0 && <Pill><FileUp className="h-3 w-3" /> {sc.documents.length} doc</Pill>}
              </div>
              <div className="mt-2 text-sm font-semibold text-white">{sc.title}</div>
              <div className="mt-1 flex-1 text-xs leading-relaxed text-slate-400">{sc.description}</div>
              <div className="mt-3 flex items-center justify-between">
                <span className="font-mono text-[11px] text-slate-500">
                  {sc.template_key} → expect <span className="text-slate-300">{sc.expect.replace("_", " ")}</span>
                </span>
                <Button size="sm" variant="primary" loading={running === sc.id} disabled={!!running} onClick={() => runScenario(sc)} icon={<Play className="h-3.5 w-3.5" />}>
                  Run
                </Button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <CustomForm templates={templates.data?.items ?? []} initialTemplate={initialTemplate} onStarted={(id) => { onClose(); navigate(`/executions/${id}`); }} />
      )}
    </Modal>
  );
}

function CustomForm({ templates, initialTemplate, onStarted }: { templates: Template[]; initialTemplate?: string; onStarted: (id: string) => void }) {
  const [key, setKey] = useState(initialTemplate ?? "business-onboarding");
  const template = templates.find((t) => t.key === key);
  const schema = template?.definition?.input_schema;
  const [values, setValues] = useState<Record<string, any>>({});
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [idemKey] = useState(newKey);

  const fields = useMemo(() => Object.entries(schema?.properties ?? {}).filter(([k]) => k !== "document_ids"), [schema]);
  const required = new Set(schema?.required ?? []);
  const acceptsDocs = !!schema?.properties?.document_ids;

  const submit = async () => {
    setBusy(true);
    try {
      const input: Record<string, any> = {};
      for (const [name, prop] of fields) {
        const raw = values[name];
        if (raw === undefined || raw === "") continue;
        if (prop.type === "number") input[name] = Number(raw);
        else if (prop.type === "array") input[name] = String(raw).split(",").map((s) => s.trim()).filter(Boolean);
        else input[name] = raw;
      }
      if (files.length) {
        input.document_ids = await Promise.all(
          files.map(async (f) => {
            const form = new FormData();
            form.append("file", f);
            return (await api<{ id: string }>("/documents", { form, method: "POST" })).id;
          }),
        );
      }
      const ex = await api<ExecutionSummary>("/executions", { body: { template_key: key, input }, headers: { "Idempotency-Key": idemKey } });
      toast.success("Execution started");
      onStarted(ex.id);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <label className="label">Template</label>
      <select className="input mb-5" value={key} onChange={(e) => { setKey(e.target.value); setValues({}); }}>
        {templates.filter((t) => t.is_active).map((t) => (
          <option key={t.key} value={t.key}>{t.name} (v{t.current_version})</option>
        ))}
      </select>
      <div className="grid gap-4 md:grid-cols-2">
        {fields.map(([name, prop]) => (
          <div key={name} className={cn(prop.maxLength > 300 && "md:col-span-2")}>
            <label className="label">
              {prop.title ?? name} {required.has(name) && <span className="text-rose-400">*</span>}
            </label>
            {prop.enum ? (
              <select className="input" value={values[name] ?? ""} onChange={(e) => setValues({ ...values, [name]: e.target.value })}>
                <option value="">—</option>
                {prop.enum.map((o: string) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : prop.maxLength > 300 ? (
              <textarea className="input min-h-[96px]" value={values[name] ?? ""} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
            ) : (
              <input
                className="input"
                type={prop.type === "number" ? "number" : "text"}
                placeholder={prop.type === "array" ? "comma separated" : prop.format === "email" ? "name@company.com" : ""}
                value={values[name] ?? ""}
                onChange={(e) => setValues({ ...values, [name]: e.target.value })}
              />
            )}
          </div>
        ))}
        {acceptsDocs && (
          <div className="md:col-span-2">
            <label className="label">Supporting documents (PDF / TXT)</label>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-white/15 bg-white/[0.02] px-4 py-6 text-sm text-slate-400 hover:bg-white/[0.04]">
              <FileUp className="h-4 w-4" />
              {files.length ? files.map((f) => f.name).join(", ") : "Click to choose files"}
              <input type="file" multiple accept=".pdf,.txt,.md" className="hidden" onChange={(e) => setFiles(Array.from(e.target.files ?? []))} />
            </label>
          </div>
        )}
      </div>
      <div className="mt-5 flex items-center justify-between">
        <span className="font-mono text-[11px] text-slate-500">Idempotency-Key: {idemKey.slice(0, 18)}…</span>
        <Button variant="primary" loading={busy} onClick={submit} icon={<Play className="h-4 w-4" />}>Start execution</Button>
      </div>
    </div>
  );
}
