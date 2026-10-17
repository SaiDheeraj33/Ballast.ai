import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Pause, Play, Workflow } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AgentAvatar, AnalysisPanel, ChannelIcon, DispositionPill, LiveFields, SentimentPill, Transcript } from "../components/agents";
import { Button, Card, JsonView, PageHeader, PageLoader, Pill, StatCard } from "../components/ui";
import { prettyValue, type Conversation, type Turn } from "../lib/agentTypes";
import { api } from "../lib/api";
import { dateTime, duration } from "../lib/format";
import { speechSupport, useSpeech } from "../lib/speech";
import { useEventStream } from "../lib/useEventStream";

export default function ConversationDetail() {
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["conversation", id], queryFn: () => api<Conversation>(`/conversations/${id}`) });
  const [extra, setExtra] = useState<Turn[]>([]);
  const [playing, setPlaying] = useState(false);
  const stopRef = useRef(false);
  const voice = q.data?.agent_config?.voice;
  const speech = useSpeech({ lang: voice?.lang ?? "en-IN", rate: voice?.rate, pitch: voice?.pitch, voiceHint: voice?.voice_hint });

  useEventStream((m) => {
    if (m.data?.conversation_id !== id) return;
    if (m.event === "conversation.turn") setExtra((prev) => [...prev, m.data.turn]);
    if (m.event === "conversation.updated" || m.event === "conversation.analyzed") qc.invalidateQueries({ queryKey: ["conversation", id] });
  });
  useEffect(() => setExtra([]), [q.dataUpdatedAt]);

  if (q.isLoading || !q.data) return <PageLoader />;
  const c = q.data;
  const seen = new Set((c.turns ?? []).map((t) => t.seq));
  const turns = [...(c.turns ?? []), ...extra.filter((t) => !seen.has(t.seq))].sort((a, b) => a.seq - b.seq);
  const persona = c.agent?.persona;

  async function replay() {
    if (playing) {
      stopRef.current = true;
      speech.stopSpeaking();
      setPlaying(false);
      return;
    }
    stopRef.current = false;
    setPlaying(true);
    for (const t of turns) {
      if (stopRef.current) break;
      if (t.role === "agent") await speech.speak(t.text);
      else if (t.role === "user") await new Promise((r) => setTimeout(r, 350 + t.text.length * 25));
    }
    setPlaying(false);
  }

  return (
    <div>
      <PageHeader
        title={<span className="flex items-center gap-3"><AgentAvatar persona={persona} size="md" speaking={c.status === "active"} /> {persona} ↔ {c.contact?.name ?? "Anonymous caller"}</span>}
        subtitle={<span className="flex flex-wrap items-center gap-2"><ChannelIcon channel={c.channel} className="h-3.5 w-3.5" /> {c.direction} {c.channel.replace("_", " ")} · {c.agent?.name} v{c.agent_version} · {dateTime(c.started_at)} · started by {c.started_by_label}</span>}
        actions={
          <>
            {speechSupport.tts && <Button icon={playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />} onClick={replay}>{playing ? "Stop" : "Replay with voice"}</Button>}
            {c.temporal_url && <a href={c.temporal_url} target="_blank" rel="noreferrer"><Button icon={<ExternalLink className="h-4 w-4" />}>Temporal history</Button></a>}
          </>
        }
      />
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-5">
        <StatCard label="Status" value={<span className="capitalize">{c.status.replace("_", " ")}</span>} hint={c.ended_at ? `ended ${dateTime(c.ended_at)}` : "live"} />
        <StatCard label="Outcome" value={<DispositionPill value={c.disposition} />} hint={<SentimentPill value={c.sentiment} />} tone="emerald" />
        <StatCard label="Duration" value={c.metrics?.duration_s !== undefined ? duration(c.metrics.duration_s * 1000) : "—"} hint={`${c.metrics?.user_turns ?? 0} caller turns · ${c.metrics?.tool_calls ?? 0} tool calls`} tone="cyan" />
        <StatCard label="Agent latency" value={c.metrics?.avg_agent_latency_ms !== undefined ? `${c.metrics.avg_agent_latency_ms} ms` : "—"} hint={`p95 ${c.metrics?.p95_agent_latency_ms ?? "—"} ms`} tone="violet" />
        <StatCard label="Understanding" value={(c.metrics?.llm_turns ?? 0) > 0 ? "LLM + validator" : "Deterministic"} hint={`${c.metrics?.degraded_turns ?? 0} degraded turn(s)`} tone="amber" />
      </div>
      <div className="grid gap-5 xl:grid-cols-[1fr_420px]">
        <Card title="Transcript" subtitle="Caller speech, agent replies and every tool call, in order">
          <div className="max-h-[720px] overflow-y-auto p-5">
            <Transcript turns={turns} persona={persona} thinking={c.status === "active"} />
          </div>
        </Card>
        <div className="space-y-5">
          {c.analysis ? <AnalysisPanel analysis={c.analysis} /> : c.status !== "active" ? (
            <Card className="p-5 text-sm text-slate-400"><span className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-violet-400" />Post-call workflow running…</Card>
          ) : null}
          {c.agent_config?.fields && <LiveFields fields={c.agent_config.fields} live={c.live} />}
          <Card title="Links">
            <div className="space-y-2 p-4 text-sm">
              {c.contact && <Link className="flex items-center justify-between text-slate-300 hover:text-white" to={`/contacts?open=${c.contact.id}`}>CRM contact <span className="text-xs text-slate-500">{c.contact.name} · {c.contact.stage}</span></Link>}
              {c.campaign_id && <Link className="flex items-center justify-between text-slate-300 hover:text-white" to={`/campaigns/${c.campaign_id}`}>Campaign <span className="font-mono text-xs text-slate-500">{c.campaign_id.slice(0, 8)}</span></Link>}
              {c.follow_up_execution_id ? (
                <Link className="flex items-center justify-between text-slate-300 hover:text-white" to={`/executions/${c.follow_up_execution_id}`}><span className="flex items-center gap-1.5"><Workflow className="h-4 w-4" /> Follow-up workflow</span> <Pill tone="indigo">post-call-follow-up</Pill></Link>
              ) : c.analysis ? <div className="text-xs text-slate-500">No follow-up workflow for this outcome{!c.contact ? " (anonymous caller - no email on file)" : ""}.</div> : null}
            </div>
          </Card>
          {c.analysis?.collected && Object.keys(c.analysis.collected).length > 0 && (
            <Card title="Captured data → CRM">
              <div className="divide-y divide-white/[0.04]">
                {Object.entries(c.analysis.collected).map(([k, v]) => (
                  <div key={k} className="flex justify-between px-4 py-2 text-sm"><span className="text-slate-400">{k.replace(/_/g, " ")}</span><span className="text-slate-200">{prettyValue(v)}</span></div>
                ))}
              </div>
            </Card>
          )}
          {c.analysis?._meta && <Card title="AI provenance"><div className="p-4"><JsonView value={c.analysis._meta} maxHeight="max-h-56" /></div></Card>}
        </div>
      </div>
    </div>
  );
}
