import { useQuery, useQueryClient } from "@tanstack/react-query";
import { MessagesSquare } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AgentAvatar, ChannelIcon, DispositionPill, SentimentPill } from "../components/agents";
import { Card, EmptyState, PageHeader, PageLoader, StatusBadge, cn } from "../components/ui";
import { DISPOSITION_META, type Agent, type Conversation } from "../lib/agentTypes";
import { api } from "../lib/api";
import { ago, duration } from "../lib/format";
import type { Paged } from "../lib/types";
import { useEventStream } from "../lib/useEventStream";

const CONV_STATUS: Record<string, string> = {
  active: "running",
  completed: "completed",
  transferred: "waiting",
  no_answer: "skipped",
  voicemail: "skipped",
  abandoned: "cancelled",
  failed: "failed",
};

export function ConversationTable({ items, compact }: { items: Conversation[]; compact?: boolean }) {
  const navigate = useNavigate();
  if (!items.length) return <EmptyState icon={<MessagesSquare className="h-5 w-5" />} title="No conversations yet">Start a test call from an agent, or run a campaign.</EmptyState>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-white/[0.06]">
          <tr>
            <th className="table-head">Agent</th>
            <th className="table-head">Contact</th>
            <th className="table-head">Status</th>
            <th className="table-head">Outcome</th>
            {!compact && <th className="table-head">Sentiment</th>}
            {!compact && <th className="table-head">QA</th>}
            <th className="table-head">Duration</th>
            <th className="table-head">Started</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/[0.04]">
          {items.map((c) => (
            <tr key={c.id} onClick={() => navigate(`/conversations/${c.id}`)} className="cursor-pointer transition hover:bg-white/[0.02]">
              <td className="table-cell">
                <div className="flex items-center gap-2.5">
                  <AgentAvatar persona={c.agent?.persona} size="sm" speaking={c.status === "active"} />
                  <div>
                    <div className="text-sm text-slate-200">{c.agent?.persona}</div>
                    <div className="flex items-center gap-1 text-[11px] text-slate-500"><ChannelIcon channel={c.channel} className="h-3 w-3" />{c.direction} · {c.channel.replace("_", " ")}</div>
                  </div>
                </div>
              </td>
              <td className="table-cell text-slate-300">{c.contact?.name ?? <span className="text-slate-500">Anonymous caller</span>}</td>
              <td className="table-cell"><StatusBadge status={CONV_STATUS[c.status] ?? c.status} className="!capitalize" /><span className="ml-1.5 text-[11px] text-slate-500">{c.status !== "active" && c.status !== "completed" ? c.status.replace("_", " ") : ""}</span></td>
              <td className="table-cell"><DispositionPill value={c.disposition} /></td>
              {!compact && <td className="table-cell"><SentimentPill value={c.sentiment} /></td>}
              {!compact && <td className="table-cell font-mono text-xs text-slate-300">{c.qa_score ?? "—"}</td>}
              <td className="table-cell font-mono text-xs text-slate-400">{c.metrics?.duration_s !== undefined ? duration(c.metrics.duration_s * 1000) : "live"}</td>
              <td className="table-cell whitespace-nowrap text-xs text-slate-500">{ago(c.started_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Conversations() {
  const qc = useQueryClient();
  const [agentId, setAgentId] = useState("");
  const [disposition, setDisposition] = useState("");
  const [channel, setChannel] = useState("");
  const agents = useQuery({ queryKey: ["agents"], queryFn: () => api<{ items: Agent[] }>("/agents") });
  const params = new URLSearchParams({ limit: "100" });
  if (agentId) params.set("agent_id", agentId);
  if (disposition) params.set("disposition", disposition);
  if (channel) params.set("channel", channel);
  const q = useQuery({ queryKey: ["conversations", agentId, disposition, channel], queryFn: () => api<Paged<Conversation>>(`/conversations?${params}`) });
  useEventStream((m) => {
    if (m.event === "conversation.updated" || m.event === "conversation.analyzed") qc.invalidateQueries({ queryKey: ["conversations"] });
  });
  return (
    <div>
      <PageHeader title="Conversations" subtitle="Every call and chat your AI agents handled — transcripts, outcomes, QA and analysis" icon={<MessagesSquare className="h-5 w-5" />} />
      <Card
        title={`${q.data?.total ?? 0} conversations`}
        action={
          <div className="flex flex-wrap gap-2">
            <select className="input !w-auto !py-1.5 text-xs" value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              <option value="">All agents</option>
              {agents.data?.items.map((a) => <option key={a.id} value={a.id}>{a.persona} — {a.name}</option>)}
            </select>
            <select className="input !w-auto !py-1.5 text-xs" value={disposition} onChange={(e) => setDisposition(e.target.value)}>
              <option value="">All outcomes</option>
              {Object.entries(DISPOSITION_META).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
            <select className="input !w-auto !py-1.5 text-xs" value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="">All channels</option>
              <option value="web_voice">Web voice</option>
              <option value="web_chat">Web chat</option>
              <option value="phone_sim">Phone (simulated)</option>
            </select>
          </div>
        }
      >
        {q.isLoading ? <PageLoader /> : <ConversationTable items={q.data?.items ?? []} />}
      </Card>
      <p className={cn("mt-3 text-xs text-slate-500")}>
        Tip: open a <Link to="/agents" className="text-indigo-300 hover:underline">voice agent</Link> and press <span className="kbd">Start voice call</span> to talk to it from your browser.
      </p>
    </div>
  );
}
