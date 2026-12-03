import { Background, Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Bot, CheckCircle2, Cog, GitBranch, Loader2, Plug, RotateCcw, ShieldAlert, ShieldCheck, Undo2, UserCheck, XCircle } from "lucide-react";
import { useMemo } from "react";
import type { Step, StepSpec } from "../lib/types";
import { useTheme, useTokens } from "../lib/theme";
import { cn } from "./ui";

interface StepNodeData extends Record<string, unknown> {
  spec: StepSpec;
  step?: Step;
  selected?: boolean;
  onSelect?: (id: string) => void;
}

const STATUS_RING: Record<string, string> = {
  pending: "border-white/10",
  running: "border-sky-400/70 shadow-[0_0_0_4px_rgb(var(--sky-500)/.14)]",
  retrying: "border-amber-400/70 shadow-[0_0_0_4px_rgb(var(--amber-500)/.14)]",
  waiting: "border-violet-400/70 shadow-[0_0_0_4px_rgb(var(--violet-500)/.16)]",
  completed: "border-emerald-500/50",
  failed: "border-rose-500/70",
  skipped: "border-dashed border-white/15 opacity-60",
  compensating: "border-orange-400/70",
  compensated: "border-orange-400/60",
  cancelled: "border-slate-500/50",
};

function kindIcon(spec: StepSpec) {
  if (spec.type === "approval") return <UserCheck className="h-4 w-4 text-violet-300" />;
  if (spec.type === "gate") return <GitBranch className="h-4 w-4 text-amber-300" />;
  const a = spec.action || "";
  if (a.startsWith("ai.")) return <Bot className="h-4 w-4 text-cyan-300" />;
  if (a.startsWith("policy.") || a.startsWith("validation.")) return <ShieldCheck className="h-4 w-4 text-indigo-300" />;
  if (a.startsWith("documents.") || a.startsWith("platform.")) return <Cog className="h-4 w-4 text-slate-300" />;
  return <Plug className="h-4 w-4 text-emerald-300" />;
}

function statusIcon(status?: string) {
  switch (status) {
    case "running":
      return <Loader2 className="h-3.5 w-3.5 animate-spin text-sky-300" />;
    case "retrying":
      return <RotateCcw className="h-3.5 w-3.5 animate-spin text-amber-300" />;
    case "waiting":
      return <ShieldAlert className="h-3.5 w-3.5 animate-pulse text-violet-300" />;
    case "completed":
      return <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />;
    case "failed":
      return <XCircle className="h-3.5 w-3.5 text-rose-400" />;
    case "compensated":
    case "compensating":
      return <Undo2 className="h-3.5 w-3.5 text-orange-300" />;
    default:
      return null;
  }
}

function StepNode({ data }: NodeProps<Node<StepNodeData>>) {
  const { spec, step, selected, onSelect } = data;
  const status = step?.status ?? "pending";
  return (
    <div
      onClick={() => onSelect?.(spec.id)}
      className={cn(
        "w-[230px] cursor-pointer rounded-xl border bg-ink-850/95 px-3 py-2.5 transition hover:bg-ink-800",
        STATUS_RING[status] ?? STATUS_RING.pending,
        selected && "ring-2 ring-indigo-400/60",
      )}
    >
      <Handle type="target" position={Position.Top} className="!h-1.5 !w-1.5 !border-0 !bg-slate-500" />
      <div className="flex items-start gap-2">
        <div className="mt-0.5 rounded-md bg-white/[0.05] p-1">{kindIcon(spec)}</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <div className="truncate text-[12.5px] font-semibold text-slate-100">{spec.name}</div>
            {statusIcon(status)}
          </div>
          <div className="truncate font-mono text-[10.5px] text-slate-500">
            {spec.type === "activity" ? spec.action : spec.type}
          </div>
          <div className="mt-1 flex flex-wrap gap-1">
            {spec.when && <span className="rounded bg-amber-500/10 px-1 text-[9.5px] text-amber-300">conditional</span>}
            {spec.compensate && <span className="rounded bg-orange-500/10 px-1 text-[9.5px] text-orange-300">compensable</span>}
            {step && step.attempts > 1 && <span className="rounded bg-amber-500/15 px-1 text-[9.5px] text-amber-200">{step.attempts} attempts</span>}
            {status === "skipped" && <span className="rounded bg-white/5 px-1 text-[9.5px] text-slate-400">skipped</span>}
          </div>
        </div>
      </div>
      <Handle type="source" position={Position.Bottom} className="!h-1.5 !w-1.5 !border-0 !bg-slate-500" />
    </div>
  );
}

const nodeTypes = { step: StepNode };

export function WorkflowGraph({
  specs,
  steps,
  selected,
  onSelect,
  height = 620,
}: {
  specs: StepSpec[];
  steps?: Step[];
  selected?: string | null;
  onSelect?: (id: string) => void;
  height?: number;
}) {
  const { resolved } = useTheme();
  const tc = useTokens();
  const byId = useMemo(() => Object.fromEntries((steps ?? []).map((s) => [s.step_id, s])), [steps]);
  const { nodes, edges } = useMemo(() => {
    const COLS = 2;
    const nodes: Node<StepNodeData>[] = specs.map((spec, i) => {
      // snake layout: left->right then right->left, top to bottom
      const row = Math.floor(i / COLS);
      const colRaw = i % COLS;
      const col = row % 2 === 0 ? colRaw : COLS - 1 - colRaw;
      return {
        id: spec.id,
        type: "step",
        position: { x: col * 290, y: row * 118 },
        data: { spec, step: byId[spec.id], selected: selected === spec.id, onSelect },
        draggable: false,
      };
    });
    const edges: Edge[] = specs.slice(1).map((spec, i) => {
      const prev = specs[i];
      const st = byId[spec.id]?.status;
      const active = st && st !== "pending" && st !== "skipped";
      return {
        id: `${prev.id}-${spec.id}`,
        source: prev.id,
        target: spec.id,
        animated: st === "running" || st === "retrying" || st === "waiting",
        style: { stroke: active ? "rgb(var(--indigo-500))" : "rgb(var(--ink-600))", strokeWidth: 1.5 },
      };
    });
    return { nodes, edges };
  }, [specs, byId, selected, onSelect]);

  return (
    <div style={{ height }} className="overflow-hidden rounded-xl bg-ink-950 ring-1 ring-inset ring-white/[0.06]">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.15 }}
        proOptions={{ hideAttribution: true }}
        nodesConnectable={false}
        minZoom={0.3}
        colorMode={resolved}
      >
        <Background color={tc("ink-600")} gap={22} size={1.2} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
