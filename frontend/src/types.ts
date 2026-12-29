export type PageId =
  | "overview"
  | "agents"
  | "tasks"
  | "quality"
  | "activity"
  | "projects"
  | "hq";

export type AgentStatus = "working" | "waiting" | "blocked" | "failed" | "idle" | "stale";

export interface ModelRow {
  model: string;
  events: number;
  mistakes: number;
  tokens_recorded: number | null;
}

export interface ScorecardAgent {
  agent: string;
  label?: string;
  status: AgentStatus;
  status_duration?: string;
  current_task?: string;
  current_stage?: string;
  pending_count: number;
  tasks_done?: number;
  completed_week?: number;
  done_count?: number;
  done_7d?: number;
  mistakes: number;
  first_pass_pct: number | null;
  events: number;
  last_active?: string;
  models: ModelRow[];
  coaching_note?: string;
}

export interface TaskItem {
  task_id: string;
  repo: string;
  product_name?: string;
  title: string;
  status: string;
  risk: string;
  owner_agent?: string;
  claimed_by?: string;
  age_label?: string;
  pr_number?: number | null;
  pr_url?: string;
  pr_state?: string;
  ci_status?: string;
  head_sha?: string;
  summary?: string;
}

export interface EventItem {
  event_id: string;
  ts: string;
  repo: string;
  agent: string;
  model?: string;
  runtime?: string;
  task_id: string;
  event_type: string;
  tool?: string;
  summary?: string;
  result?: string;
  tokens_estimate?: number;
  cost_usd?: number | null;
}

export interface MistakeItem {
  id?: string;
  mistake_id?: string;
  ts?: string;
  repo?: string;
  agent: string;
  model?: string;
  runtime?: string;
  category: string;
  severity?: string;
  task_id?: string;
  description?: string;
  summary?: string;
  caught_by?: string;
  check_added?: string;
  files?: string[];
}

export interface NeedsAttentionItem {
  kind: string;
  id: string;
  title: string;
  subtitle?: string;
  repo?: string;
  age_label?: string;
  severity?: "high" | "medium" | "low";
  pr_url?: string;
  task_id?: string;
}

export interface ProjectInfo {
  repo_id: string;
  display_name: string;
  product_name?: string;
  profile?: string;
  owner?: string;
  github_repo_full_name?: string;
  onboarding_mode?: string;
  tasks_count?: number;
  sellable_pct?: number | null;
}

export interface HQRegistration {
  registration_mode?: "agent" | "direct";
  owner?: string;
  evidence_source?: "receiving_agent";
  reported_ready?: boolean;
  reported_verified?: boolean;
  jira_key: string;
  task_id: string;
  placement: "" | "backlog" | "current" | "future";
  sprint_id: string;
  registration_status: "registered" | "pending" | "failed";
  dispatch_allowed: boolean;
}

export interface HQIntakeOptions {
  registration_mode?: "agent" | "direct";
  enabled: boolean;
  owners: string[];
  sprints: {id: string; name: string; state: "active" | "future"}[];
}

export interface HQOverview {
  enabled: boolean;
  specialists: {id: string; label: string; configured: boolean; activity: string;
    last_observed?: string | null; task_id?: string | null}[];
  schedules: {source_status: string; source?: string; items: {
    id?: string; name?: string; source?: string; state?: string; next_run?: string;
    last_run?: string; last_result?: string;
  }[]};
}

export interface InboxItem {
  inbox_id: string;
  repo_id: string;
  title: string;
  description: string;
  requirement?: string;
  priority: string;
  status: string;
  claimed_by?: string;
  created_by?: string;
  created_at: string;
  updated_at?: string;
  pr_url?: string;
  notes?: string;
  status_note?: string;
  hq_registration?: HQRegistration;
  hq_feedback_status?: "not_reported" | "pending" | "synced" | "failed";
}

export interface OverviewKpis {
  repos_count?: number;
  total_events?: number;
  open_tasks?: number;
  waiting_owner_tasks?: number;
  done_tasks?: number;
  first_pass_pct: number | null;
  guardrail_blocks?: number;
  enforcement_overrides?: number;
  has_token_data?: boolean;
  cost_usd?: number | null;
  role_attributed_pct?: number | null;
  attribution?: {
    pre_fix?: { role_pct?: number | null };
    post_fix?: { role_pct?: number | null };
  };
}

export interface OverviewData {
  mode?: string;
  overview: OverviewKpis;
  repos: ProjectInfo[];
  attention: NeedsAttentionItem[];
  owner_activity?: { total?: number; count?: number; latest?: string };
  charts?: {
    guardrail_breakdown?: { rule: string; blocks: number; overrides: number }[];
  };
}

export interface ScorecardResponse {
  scorecard: ScorecardAgent[];
  system_scorecard?: { agent: string; events: number }[];
  system_agents?: { agent: string; events: number }[];
  stale_sessions?: number;
}

export interface MeData {
  authenticated: boolean;
  user?: {
    user_id: string;
    email: string;
    name: string;
  };
  active_org?: {
    org_id: string;
    name: string;
    role: string;
  };
  orgs?: { org_id: string; name: string; role: string }[];
}

export interface GitHubStatus {
  enabled: boolean;
  connected: boolean;
  install_url?: string;
  installations?: { installation_id: string; account_login: string }[];
}

export interface TokenItem {
  token_id: string;
  repo_id: string;
  developer_id: string;
  created_at: string;
  revoked_at?: string | null;
  last_used_at?: string | null;
}
