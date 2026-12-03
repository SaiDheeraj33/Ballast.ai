export interface AgentField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  ask: string;
  preamble?: string | null;
  options: string[];
  min?: number | null;
  max?: number | null;
  after_check: boolean;
  only_if?: Record<string, any> | null;
}

export interface AgentConfig {
  company: string;
  greeting_inbound: string;
  greeting_outbound: string;
  greeting_asks_first_field: boolean;
  disclosure: string;
  system_prompt: string;
  closing: string;
  fields: AgentField[];
  goal: Record<string, any> & { type: string; pre_check?: string | null; resource: string; service: string };
  tools: string[];
  knowledge_enabled: boolean;
  max_turns: number;
  voice: { lang: string; rate: number; pitch: number; voice_hint: string };
  compliance: { require_disclosure: boolean; banned_phrases: string[]; honour_opt_out: boolean };
  post_call: { template_key: string | null; dispositions: string[] };
  voicemail_message: string;
}

export interface Agent {
  id: string;
  key: string;
  name: string;
  persona: string;
  use_case: string;
  use_case_label: string;
  description: string;
  language: string;
  status: string;
  version: number;
  config: AgentConfig;
  stats: { conversations?: number; successful?: number; success_rate?: number | null; avg_latency_ms?: number | null; active?: number };
  knowledge?: { id: string; title: string; chunks: number; chars: number; created_at: string }[];
  updated_at: string;
}

export interface ToolEvent {
  tool: string;
  args: Record<string, any>;
  ok: boolean;
  result?: Record<string, any>;
  error?: string;
  latency_ms: number;
}

export interface Turn {
  seq: number;
  role: "agent" | "user" | "tool";
  text: string;
  data: Record<string, any>;
  created_at: string;
}

export interface LiveState {
  phase?: string;
  asking?: string | null;
  collected: Record<string, any>;
  appointment?: Record<string, any> | null;
  promise?: Record<string, any> | null;
  check?: Record<string, any> | null;
  flags: Record<string, any>;
}

export interface QaCheck {
  id: string;
  label: string;
  weight: number;
  passed: boolean;
  detail?: string;
}

export interface Analysis {
  disposition: string;
  insights: { summary: string; sentiment: string; sentiment_score: number; objections: string[]; action_items: string[]; topics: string[] };
  qa: { score: number; checks: QaCheck[] };
  lead_score: number;
  collected: Record<string, any>;
  appointment?: Record<string, any> | null;
  promise?: Record<string, any> | null;
  check?: Record<string, any> | null;
  flags: Record<string, any>;
  _meta: Record<string, any>;
}

export interface Conversation {
  id: string;
  agent_id: string;
  agent_version: number;
  agent: { name: string; persona: string; key: string; use_case: string } | null;
  contact_id: string | null;
  contact: { id: string; name: string; phone: string; stage: string } | null;
  campaign_id: string | null;
  channel: string;
  direction: string;
  status: string;
  disposition: string | null;
  sentiment: string | null;
  summary: string | null;
  metrics: Record<string, any>;
  analysis: Analysis | null;
  live?: LiveState;
  qa_score?: number | null;
  started_by_label: string;
  post_call_workflow_id: string | null;
  workflow_id?: string | null;
  temporal_url?: string | null;
  follow_up_execution_id: string | null;
  started_at: string | null;
  ended_at: string | null;
  turns?: Turn[];
  agent_config?: { voice?: AgentConfig["voice"]; fields?: AgentField[] };
}

export interface Contact {
  id: string;
  name: string;
  phone: string;
  email: string | null;
  company: string | null;
  stage: string;
  score: number;
  source: string;
  segment: string | null;
  tags: string[];
  dnc: boolean;
  next_action: Record<string, any> | null;
  persona: string | null;
  collected: Record<string, any>;
  attributes: Record<string, any>;
  last_contacted_at: string | null;
  created_at: string | null;
}

export interface ContactDetail extends Contact {
  timeline: { id: number; type: string; title: string; data: Record<string, any>; created_at: string }[];
  conversations: { id: string; agent: string; status: string; disposition: string | null; sentiment: string | null; summary: string | null; channel: string; started_at: string }[];
  appointments: Appointment[];
}

export interface Appointment {
  id: string;
  resource: string;
  service: string;
  starts_at: string;
  ends_at: string;
  status: string;
  notes: string | null;
  contact_id: string | null;
  contact: { name: string; phone: string } | null;
  conversation_id: string | null;
}

export interface Campaign {
  id: string;
  name: string;
  status: string;
  agent_id: string;
  agent: { name: string; persona: string; key: string } | null;
  settings: Record<string, any>;
  stats: {
    total?: number;
    done?: number;
    by_status?: Record<string, number>;
    by_disposition?: Record<string, number>;
    calls_placed?: number;
    connected?: number;
    avg_duration_s?: number | null;
    in_progress?: number;
    success?: number;
    waiting_for_window?: boolean;
    window_opens_at?: string | null;
  };
  workflow_id: string;
  temporal_url?: string | null;
  created_by_label: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
  contacts?: {
    contact_id: string;
    name: string;
    phone: string;
    persona: string | null;
    status: string;
    attempts: number;
    disposition: string | null;
    conversation_id: string | null;
    next_attempt_at: string | null;
    updated_at: string | null;
  }[];
  live?: Record<string, any> | null;
}

export const DISPOSITION_META: Record<string, { label: string; tone: string; /** design token, resolve with useTokens() */ color: string }> = {
  appointment_booked: { label: "Appointment booked", tone: "emerald", color: "emerald-400" },
  promise_to_pay: { label: "Promise to pay", tone: "emerald", color: "emerald-500" },
  qualified: { label: "Qualified", tone: "cyan", color: "cyan-400" },
  callback_requested: { label: "Callback requested", tone: "indigo", color: "indigo-400" },
  transferred: { label: "Transferred to human", tone: "violet", color: "violet-400" },
  info_provided: { label: "Info provided", tone: "slate", color: "sky-400" },
  not_qualified: { label: "Not qualified", tone: "amber", color: "amber-400" },
  insurance_not_covered: { label: "Not covered", tone: "amber", color: "amber-500" },
  not_interested: { label: "Opted out (DNC)", tone: "rose", color: "rose-400" },
  wrong_number: { label: "Wrong number", tone: "rose", color: "rose-500" },
  incomplete: { label: "Incomplete", tone: "slate", color: "slate-500" },
  no_answer: { label: "No answer", tone: "slate", color: "slate-600" },
  voicemail: { label: "Voicemail", tone: "slate", color: "slate-700" },
};

export const PERSONA_COLORS: Record<string, string> = {
  Aarav: "from-sky-500 to-indigo-500",
  Maya: "from-emerald-400 to-teal-500",
  Kabir: "from-amber-400 to-orange-500",
};

export function personaGradient(persona?: string | null) {
  return (persona && PERSONA_COLORS[persona]) || "from-violet-500 to-fuchsia-500";
}

export function prettyValue(v: any): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") {
    if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`;
    if (v >= 1e5) return `₹${(v / 1e5).toFixed(1)} L`;
    if (v >= 1000) return v.toLocaleString("en-IN");
    return String(v);
  }
  if (typeof v === "string") {
    if (/^\d{4}-\d{2}-\d{2}T/.test(v)) return wallClock(v);
    return v.replace(/_/g, " ");
  }
  return JSON.stringify(v);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** Format an ISO timestamp in the business's own timezone (the offset in the string), not the viewer's -
 *  "9:40 AM" at the clinic must not render as "4:10 AM" for someone browsing from another timezone. */
export function wallClock(iso: string, opts: { weekday?: boolean; date?: boolean } = { date: true }): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  if (!m) return iso;
  const [y, mo, d, h, mi] = m.slice(1).map(Number);
  const wd = DAYS[new Date(Date.UTC(y, mo - 1, d)).getUTCDay()];
  const time = `${((h + 11) % 12) + 1}:${String(mi).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
  const date = opts.date === false ? "" : `${opts.weekday ? wd + " " : ""}${d} ${MONTHS[mo - 1]}${y !== new Date().getFullYear() ? " " + y : ""}, `;
  return `${date}${time}`;
}
