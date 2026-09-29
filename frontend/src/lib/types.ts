export type ExecutionStatus =
  | "pending"
  | "running"
  | "waiting_approval"
  | "compensating"
  | "completed"
  | "rejected"
  | "failed"
  | "cancelled";

export type StepStatus =
  | "pending"
  | "running"
  | "retrying"
  | "waiting"
  | "completed"
  | "failed"
  | "skipped"
  | "compensating"
  | "compensated"
  | "cancelled";

export interface Membership {
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  role: string;
}

export interface Session {
  access_token: string;
  expires_in: number;
  user: { id: string; email: string; full_name: string; is_platform_admin: boolean };
  tenant: Membership | null;
  role: string;
  permissions: string[];
  memberships: Membership[];
}

export interface ExecutionSummary {
  id: string;
  workflow_id: string;
  run_id: string | null;
  template_key: string;
  template_name: string;
  template_version: number;
  status: ExecutionStatus;
  business_key: string | null;
  current_step: string | null;
  started_by: string;
  retry_of_id: string | null;
  error: Record<string, any> | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  progress?: { done: number; total: number };
}

export interface Step {
  step_id: string;
  name: string;
  type: "activity" | "approval" | "gate";
  action: string | null;
  position: number;
  status: StepStatus;
  attempts: number;
  input: any;
  output: any;
  error: any;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
}

export interface Approval {
  id: string;
  execution_id: string;
  step_id: string;
  status: "pending" | "approved" | "rejected" | "expired";
  required_role: string;
  title: string;
  summary: string;
  context: Record<string, any>;
  decided_by: string | null;
  comment: string | null;
  decided_at: string | null;
  expires_at: string | null;
  created_at: string;
  execution?: { template_name: string; business_key: string | null; status: string; started_by: string };
}

export interface DocumentMeta {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
}

export interface ExecutionDetail extends ExecutionSummary {
  input: Record<string, any>;
  output: Record<string, any> | null;
  idempotency_key: string | null;
  steps: Step[];
  approvals: Approval[];
  documents: DocumentMeta[];
  definition: TemplateDefinition | null;
  retries: { id: string; status: string; created_at: string }[];
  temporal_ui_url: string;
}

export interface ExecutionEvent {
  id: number;
  execution_id: string;
  type: string;
  step_id: string | null;
  level: "info" | "success" | "warning" | "error";
  message: string;
  data: Record<string, any>;
  created_at: string;
}

export interface StepSpec {
  id: string;
  name: string;
  type: "activity" | "approval" | "gate";
  action?: string;
  input?: Record<string, any>;
  when?: string;
  compensate?: string;
  condition?: string;
  approval?: Record<string, any>;
  retry?: Record<string, any>;
  description?: string;
}

export interface TemplateDefinition {
  schema_version: number;
  input_schema: { type: "object"; required?: string[]; properties?: Record<string, any> };
  config?: Record<string, any>;
  business_key?: string;
  steps: StepSpec[];
  output?: Record<string, any>;
}

export interface Template {
  id: string;
  key: string;
  name: string;
  description: string;
  category: string;
  current_version: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  definition?: TemplateDefinition;
  step_count?: number;
  stats?: Record<string, number>;
  versions?: { version: number; changelog: string; created_at: string; step_count: number }[];
}

export interface ActionSpec {
  name: string;
  title: string;
  description: string;
  kind: "integration" | "ai" | "policy" | "platform";
  queue: "main" | "ai";
  integration: string | null;
  side_effect: boolean;
  compensation: string | null;
  default_timeout_s: number;
  default_max_attempts: number;
}

export interface Integration {
  id: string;
  key: string;
  name: string;
  kind: string;
  base_url: string;
  enabled: boolean;
  allowed_actions: string[];
  available_actions: string[];
  has_credentials: boolean;
  config: Record<string, any>;
  last_health_ok: boolean | null;
  last_health_at: string | null;
}

export interface Scenario {
  id: string;
  title: string;
  category: string;
  template_key: string;
  description: string;
  expect: string;
  input: Record<string, any>;
  documents: { filename: string; content: string }[];
  chaos?: Record<string, Record<string, number>>;
  crash_action?: string;
}

export interface Paged<T> {
  items: T[];
  total: number;
  limit?: number;
  offset?: number;
}
