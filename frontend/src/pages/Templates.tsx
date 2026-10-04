import { useQuery } from "@tanstack/react-query";
import { FileCode2, GitBranch, Layers } from "lucide-react";
import { Link } from "react-router-dom";
import { PageHeader, PageLoader, Pill } from "../components/ui";
import { api } from "../lib/api";
import { ago } from "../lib/format";
import type { Template } from "../lib/types";

const CATEGORY_TONE: Record<string, string> = { onboarding: "violet", finance: "emerald", support: "cyan" };

export default function Templates() {
  const q = useQuery({ queryKey: ["templates"], queryFn: () => api<{ items: Template[] }>("/templates") });
  return (
    <>
      <PageHeader
        icon={<FileCode2 className="h-5 w-5" />}
        title="Workflow templates"
        subtitle="Versioned, declarative workflows executed by one generic durable interpreter. In-flight executions stay pinned to their version."
      />
      {q.isLoading ? <PageLoader /> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {q.data?.items.map((t) => {
            const total = Object.values(t.stats ?? {}).reduce((a, b) => a + b, 0);
            const kinds = (t.definition?.steps ?? []).reduce<Record<string, number>>((acc, s) => {
              const k = s.type !== "activity" ? s.type : (s.action ?? "").split(".")[0];
              acc[k] = (acc[k] ?? 0) + 1;
              return acc;
            }, {});
            return (
              <Link key={t.id} to={`/templates/${t.key}`} className="card group flex flex-col p-5 transition hover:border-indigo-400/30 hover:shadow-glow">
                <div className="flex items-center justify-between">
                  <Pill tone={CATEGORY_TONE[t.category] ?? "slate"}>{t.category}</Pill>
                  <span className="flex items-center gap-1 font-mono text-xs text-slate-500"><GitBranch className="h-3.5 w-3.5" /> v{t.current_version}</span>
                </div>
                <div className="mt-3 text-base font-semibold text-white group-hover:text-indigo-200">{t.name}</div>
                <div className="mt-1 line-clamp-3 flex-1 text-xs leading-relaxed text-slate-400">{t.description}</div>
                <div className="mt-4 flex flex-wrap gap-1.5">
                  {Object.entries(kinds).map(([k, n]) => <Pill key={k}>{n}× {k}</Pill>)}
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-white/[0.06] pt-3 text-xs text-slate-500">
                  <span className="flex items-center gap-1"><Layers className="h-3.5 w-3.5" /> {t.step_count} steps · {total} runs</span>
                  <span>updated {ago(t.updated_at)}</span>
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </>
  );
}
