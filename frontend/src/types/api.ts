/** Strict TypeScript contracts aligned with AGENTS.md and schemas/openapi.yaml. */

export type Contour =
  | "direct_api"
  | "local_runtime"
  | "cli_agent_bridge"
  | "web_handoff";

export type ProxyPolicy = "DIRECT" | "STATIC_PINNED_PROXY" | "PROXY_POOL";

export type CircuitState = "CLOSED" | "OPEN" | "HALF_OPEN";

export type CostTier =
  | "local_free"
  | "subscription"
  | "cheap_api"
  | "flagship_api";

export type DiscoveredModelTier =
  | "local_free"
  | "cheap_api"
  | "balanced"
  | "flagship_api";

export type OriginCountryCode = "US" | "CN" | "EU" | "RU" | "LOCAL";

export interface ProviderKeySlotStatus {
  key_slot: string;
  slot_index: number;
  state: CircuitState;
  is_active: boolean;
  cooldown_until?: string | null;
  last_error_code?: string | null;
  failure_count: number;
  last_used_at?: string | null;
}

export type ExecutionMode =
  | "direct_chat"
  | "single_cli_agent"
  | "multi_agent_orchestrator"
  | "specialized_pipeline"
  | "web_handoff";

export type ProviderHealth =
  | "HEALTHY"
  | "DEGRADED"
  | "UNAVAILABLE"
  | "GEO_BLOCKED";

export type QuotaMode = "exact_api" | "heuristic_window" | "unlimited_local";

export type CostPreference =
  | "eco_first"
  | "balanced"
  | "quality_first"
  | "local_only";

export type BlockId = "I" | "II" | "III" | "IV" | "V" | "VI";

export type AppMode = "dev" | "prod";

export type ObsidianSyncStatus = "IDLE" | "SCANNING" | "EMBEDDING" | "ERROR";

export type ObsidianEmbeddingMode =
  | "local_deterministic"
  | "ollama"
  | "fts_only";

export type McpDirection = "client" | "local_server";

export type McpTransport = "stdio" | "http" | "streamable_http" | "sse";

export type McpHealthStatus = "CONNECTED" | "DISCONNECTED" | "ERROR";

export type GuardrailDecision = "AUTO_ALLOW" | "ASK_USER" | "HARD_DENY";

export type ApprovalType =
  | "DAG_PLAN"
  | "GUARDRAIL_COMMAND"
  | "MERGE_WORKTREE"
  | "ESCALATION_OVERRIDE"
  | "HANDOFF_SUBMIT";

export type ApprovalStatus = "PENDING" | "APPROVED" | "REJECTED" | "EXPIRED";

export type AuditSeverity = "INFO" | "WARN" | "SECURITY_BLOCK" | "ERROR";

export type TriageSource =
  | "llm_triage"
  | "heuristic_fallback"
  | "manual_override";

export interface ErrorResponse {
  error_code: string;
  message: string;
  details?: Record<string, unknown> | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  version: string;
  mode: AppMode;
  uptime_sec: number;
}

export interface ProviderModel {
  id: string;
  provider_id: string;
  model_slug: string;
  display_name: string;
  cost_tier: CostTier;
  modalities: string[];
  context_window: number;
  max_output_tokens: number;
  currency: "USD" | "RUB" | "NONE";
  billing_unit:
    | "per_1m_tokens"
    | "per_second"
    | "per_image"
    | "per_request"
    | "subscription_included";
  input_price: number;
  output_price: number;
  unit_price: number;
  role_tags: string[];
  native_language?: string | null;
  origin_country?: string | null;
  supported_categories: number[];
  latency_class:
    | "ultra_fast"
    | "fast"
    | "balanced"
    | "slow_reasoning"
    | "async_media_job";
  enabled: boolean;
  is_free?: boolean;
  tier?: DiscoveredModelTier;
  supports_tools?: boolean;
  supports_vision?: boolean;
  avg_ttft_ms?: number;
  health_score?: number;
  quality_rank?: number;
}

export interface QuotaBucketStatus {
  id: string;
  window_name: string;
  quota_mode: QuotaMode;
  window_seconds: number;
  limit_units: number;
  used_units: number;
  budget_currency: "USD" | "RUB" | "NONE" | null;
  budget_limit: number;
  budget_spent: number;
  reset_at: string | null;
  calibrated_at: string | null;
}

export interface ProviderStatus {
  id: string;
  display_name: string;
  contour: Contour;
  enabled: boolean;
  proxy_policy: ProxyPolicy;
  proxy_profile_id: string | null;
  geo_pin_country: string | null;
  origin_country?: string | null;
  base_url: string | null;
  runtime_endpoint: string | null;
  has_secret: boolean;
  is_free_tier?: boolean;
  is_custom?: boolean;
  total_key_count?: number;
  active_key_count?: number;
  key_pool?: ProviderKeySlotStatus[];
  health: ProviderHealth;
  circuit_state: CircuitState;
  cooldown_until: string | null;
  last_error_code: string | null;
  last_error_message: string | null;
  quotas: QuotaBucketStatus[];
  models: ProviderModel[];
}

export interface ProxyProfileStatus {
  id: string;
  name: string;
  proxy_policy: ProxyPolicy;
  scheme: string | null;
  host: string | null;
  port: number | null;
  expected_country: string | null;
  expected_ip_cidr: string | null;
  geo_check_ttl_sec: number;
  last_checked_at: string | null;
  last_egress_ip: string | null;
  last_egress_country: string | null;
  is_healthy: boolean;
  has_credential: boolean;
  pool_nodes_count: number;
}

export interface GeoCheckResult {
  proxy_profile_id: string;
  expected_country: string | null;
  actual_country: string | null;
  actual_ip: string | null;
  is_healthy: boolean;
  detail: string;
}

export interface PingResult {
  provider_id: string;
  ok: boolean;
  health: ProviderHealth;
  proxy_policy: ProxyPolicy;
  egress_country: string | null;
  egress_ip: string | null;
  latency_ms: number;
  detail: string;
}

export interface ObsidianRefItem {
  rel_path: string;
  note_title: string;
  heading_path: string;
  citation: string;
  rrf_score: number;
  snippet?: string;
}

export interface RoutingReceipt {
  id: string;
  block_id: BlockId;
  category_id: number;
  category_slug: string;
  complexity: number;
  execution_mode: ExecutionMode;
  triage_source?: TriageSource;
  triage_latency_ms?: number;
  fallback_used?: boolean;
  fallback_reason?: string | null;
  provider_id: string;
  model_id: string;
  contour: Contour;
  cost_tier: CostTier;
  proxy_policy_applied: ProxyPolicy;
  egress_country: string | null;
  activated_skills: string[];
  obsidian_chunks_count: number;
  obsidian_refs?: ObsidianRefItem[];
  attached_files?: string[];
  estimated_cost_usd: number;
  estimated_cost_rub: number;
  decision_reason: string;
  escalation_targets: string[];
  translation_applied?: boolean;
  translation_engine?: string | null;
  translation_provider?: string | null;
  translation_direction?: string | null;
  translation_tokens_saved?: number;
  translation_round_trip?: boolean;
  translation_skipped_reason?: string | null;
  dlp_redacted_count?: number;
  transport_used?: RoutingTransportKind;
  arbiter_reason?: string | null;
}

export interface TriageOutput {
  block_id: BlockId;
  category_id: number;
  category_slug: string;
  complexity: number;
  needs_web_search: boolean;
  skills: string[];
  obsidian_queries: string[];
  execution_mode: ExecutionMode;
  recommended_pipeline_id?: string | null;
  confidence: number;
  reasoning_brief: string;
}

export interface TriagePreviewResponse {
  triage: TriageOutput;
  triage_source: TriageSource;
  triage_latency_ms: number;
  required_contours: Contour[];
  suggested_skills: string[];
  escalation_recommended: boolean;
  receipt_preview: RoutingReceipt;
}

export interface MegapromptPrepareRequest {
  prompt: string;
  conversation_id?: string | null;
  project_id?: string | null;
  mentioned_files?: string[];
  mentioned_obsidian_notes?: string[];
  mentioned_skills?: string[];
  translation_enabled?: boolean | null;
  translation_round_trip?: boolean | null;
}

export interface MegapromptDeconstruction {
  goal: string;
  constraints: string[];
  hidden_requirements: string[];
  quality_criteria: string[];
  context_summary: string;
}

export interface MegapromptPrepareResponse {
  original_prompt: string;
  deconstructor_model_id: string;
  architect_model_id: string;
  deconstruction: MegapromptDeconstruction;
  prepared_megaprompt: string;
  obsidian_refs: ObsidianRefItem[];
  attached_files: string[];
  used_llm: boolean;
  latency_ms: number;
}

export interface MessageUsage {
  provider_id: string;
  model_id: string;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  cost_usd: number;
  cost_rub: number;
  latency_ms: number;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  attachments?: string[];
  obsidian_refs?: ObsidianRefItem[];
  skills_used?: string[];
  created_at: string;
  receipt?: RoutingReceipt | null;
  usage?: MessageUsage | null;
}

export interface ConversationSummary {
  id: string;
  project_id: string | null;
  title: string;
  cost_preference: CostPreference;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationDetail {
  id: string;
  project_id: string | null;
  title: string;
  cost_preference: CostPreference;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface ChatPromptRequest {
  conversation_id?: string;
  project_id?: string;
  prompt: string;
  cost_preference?: CostPreference;
  explicit_provider_id?: string;
  explicit_model_id?: string;
  mentioned_files?: string[];
  mentioned_obsidian_notes?: string[];
  mentioned_skills?: string[];
  translation_enabled?: boolean | null;
  translation_round_trip?: boolean | null;
}

export interface ChatCompletionAcceptedResponse {
  conversation_id: string;
  message_id: string;
  receipt: RoutingReceipt;
}

export interface StopGenerationResponse {
  message_id: string;
  cancelled: boolean;
}

export interface EscalateRequest {
  receipt_id: string;
  target_model_id?: string;
  target_execution_mode?: ExecutionMode;
}

export interface QuotaCalibrateRequest {
  window_name: string;
  used_units: number;
  reset_at?: string;
}

export interface ProviderLlmOpsBreakdown {
  provider_id: string;
  requests: number;
  tokens: number;
  cost_usd: number;
  cost_rub: number;
}

export interface LlmOpsCategoryBreakdown {
  category_id: number;
  category_slug: string;
  block_id: BlockId;
  requests: number;
  tokens: number;
  cost_usd: number;
  cost_rub: number;
  escalated_count: number;
}

export interface LlmOpsDayBreakdown {
  date: string;
  requests: number;
  tokens: number;
  cost_usd: number;
  cost_rub: number;
}

export interface LlmOpsAnalytics {
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cost_usd: number;
  total_cost_rub: number;
  avg_latency_ms: number;
  escalation_rate_pct: number;
  fallback_count: number;
  fallback_rate_pct: number;
  circuit_trip_count: number;
  estimated_savings_usd: number;
  estimated_savings_rub: number;
  fx_usd_rub: number;
  by_provider: ProviderLlmOpsBreakdown[];
  by_category: LlmOpsCategoryBreakdown[];
  by_day: LlmOpsDayBreakdown[];
}

export interface AuditLogEntry {
  id: string;
  seq_no: number;
  created_at: string;
  event_type: string;
  actor: string;
  severity: AuditSeverity;
  target_type: string | null;
  target_id: string | null;
  payload: Record<string, unknown>;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditChainVerifyResult {
  valid: boolean;
  total_entries: number;
  broken_seq_no: number | null;
  reason: string | null;
}

export interface DevSessionBridgeResponse {
  available: boolean;
  host?: string;
  port?: number;
  token?: string;
  mode?: AppMode;
  pid?: number;
  error?: string;
}

export interface Project {
  id: string;
  name: string;
  root_path: string;
  default_branch: string;
  is_active: boolean;
}

export interface ProjectCreateRequest {
  name: string;
  root_path: string;
  default_branch?: string;
}

export interface ProjectAgentsMdResponse {
  project_id: string;
  exists: boolean;
  content: string;
  sha256?: string | null;
  updated_at?: string | null;
}

export interface ProjectFileEntry {
  rel_path: string;
  size_bytes: number;
  entry_type?: "file" | "dir";
}

export interface ProjectFileContentResponse {
  project_id: string;
  rel_path: string;
  content: string;
  size_bytes: number;
  truncated: boolean;
}

export interface ProjectFileWriteRequest {
  path: string;
  content: string;
}

export interface ProjectMkdirRequest {
  path: string;
}

export interface ProjectFileMutationResponse {
  project_id: string;
  rel_path: string;
  created: boolean;
  deleted: boolean;
  size_bytes: number;
  is_self_repo: boolean;
  risk_level: "NORMAL" | "HIGH_RISK";
  immutable_core_hits: string[];
  warning?: string | null;
}

export interface ObsidianConfigRequest {
  vault_path: string;
  embedding_mode?: ObsidianEmbeddingMode;
  auto_reindex?: boolean;
}

export interface ObsidianStatus {
  vault_path?: string | null;
  vault_configured: boolean;
  sync_status: ObsidianSyncStatus;
  watcher_active: boolean;
  embedding_mode: ObsidianEmbeddingMode;
  embedding_dim: number;
  sqlite_vec_available: boolean;
  notes_count: number;
  chunks_count: number;
  last_indexed_at?: string | null;
  last_error?: string | null;
}

export interface ObsidianReindexResponse {
  status: ObsidianStatus;
  indexed_notes: number;
  skipped_notes: number;
  deleted_notes: number;
  total_chunks: number;
}

export interface ObsidianSearchRequest {
  query: string;
  tags?: string[];
  folder?: string;
  mode?: "hybrid" | "fts" | "vec";
  limit?: number;
}

export interface ObsidianSearchChunk {
  chunk_id: number;
  note_id: string;
  rel_path: string;
  note_title: string;
  heading_path: string;
  citation: string;
  content: string;
  tags: string[];
  token_count: number;
  rrf_score: number;
  fts_rank?: number | null;
  vec_rank?: number | null;
}

export interface ObsidianSearchResponse {
  query: string;
  mode_used: string;
  total_hits: number;
  chunks: ObsidianSearchChunk[];
}

export interface ObsidianNoteSummary {
  id: string;
  rel_path: string;
  title: string;
  tags: string[];
  word_count: number;
  last_indexed_at?: string | null;
}

export interface ObsidianNoteDetail {
  rel_path: string;
  title: string;
  frontmatter: Record<string, unknown>;
  tags: string[];
  outgoing_links: string[];
  sections: string[];
  content: string;
}

export interface ObsidianNoteSaveRequest {
  path: string;
  content: string;
}

export interface ObsidianNoteSaveResponse extends ObsidianNoteDetail {
  created: boolean;
  indexed: boolean;
  chunks_count: number;
}

export interface ObsidianGraphNode {
  id: string;
  title: string;
  path: string;
  folder: string;
  tags: string[];
  degree: number;
  unresolved: boolean;
}

export interface ObsidianGraphEdge {
  source: string;
  target: string;
  kind: "wikilink" | "markdown";
}

export interface ObsidianGraphStats {
  total_nodes: number;
  total_edges: number;
  folders: string[];
}

export interface ObsidianGraphResponse {
  vault_configured: boolean;
  nodes: ObsidianGraphNode[];
  edges: ObsidianGraphEdge[];
  stats: ObsidianGraphStats;
}

export interface SkillHeader {
  id: string;
  name: string;
  description: string;
  version: string;
  file_path: string;
  source: "workspace" | "project" | "global";
  categories: number[];
  triggers: string[];
  is_meta_skill: boolean;
  composed_skills: string[];
  required_contours: string[];
  required_mcp_tools: string[];
  has_references: boolean;
  has_scripts: boolean;
  enabled: boolean;
}

export interface SkillDetail {
  header: SkillHeader;
  markdown_content: string;
  body: string;
  references: string[];
  scripts: string[];
  resources: string[];
}

export interface SkillCreateRequest {
  name: string;
  description: string;
  version?: string;
  categories?: number[];
  triggers?: string[];
  markdown_content?: string;
}

export interface SkillTemplateResponse {
  markdown_content: string;
}

export interface SkillReferenceResponse {
  skill_name: string;
  rel_path: string;
  content: string;
}

export interface McpToolInfo {
  id?: string | null;
  server_id?: string | null;
  server_name?: string | null;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  is_mutating: boolean;
  enabled?: boolean;
  require_approval?: boolean;
  updated_at?: string | null;
}

export interface McpServerCreateRequest {
  name: string;
  transport: McpTransport;
  command_or_url?: string;
  command?: string;
  url?: string;
  args?: string[];
  env_refs?: Record<string, string>;
  env?: Record<string, string>;
  headers_refs?: Record<string, string>;
  headers?: Record<string, string>;
  mutating_tools?: string[];
  enabled?: boolean;
}

export interface McpServerUpdateRequest {
  name?: string | null;
  transport?: McpTransport | null;
  command_or_url?: string | null;
  command?: string | null;
  url?: string | null;
  args?: string[] | null;
  env_refs?: Record<string, string> | null;
  env?: Record<string, string> | null;
  headers_refs?: Record<string, string> | null;
  headers?: Record<string, string> | null;
  mutating_tools?: string[] | null;
  enabled?: boolean | null;
}

export interface McpServerStatus {
  id: string;
  name: string;
  direction: McpDirection;
  transport: McpTransport;
  command_or_url: string;
  args: string[];
  env_refs: Record<string, string>;
  headers_refs?: Record<string, string>;
  env_secret_keys?: string[];
  headers_secret_keys?: string[];
  mutating_tools: string[];
  enabled: boolean;
  health_status: McpHealthStatus;
  last_connected_at?: string | null;
  tools_count: number;
  last_error?: string | null;
  tools?: McpToolInfo[];
}

export interface McpToolPatchRequest {
  enabled?: boolean | null;
  require_approval?: boolean | null;
}

export interface McpToolCallRequest {
  tool_name: string;
  arguments?: Record<string, unknown>;
  approval_id?: string | null;
}

export interface McpToolsCallDirectRequest {
  tool_id?: string | null;
  server_id?: string | null;
  tool_name?: string | null;
  arguments?: Record<string, unknown>;
  approval_id?: string | null;
}

export interface McpToolCallResult {
  server_id: string;
  tool_name: string;
  tool_id?: string | null;
  status: "COMPLETED" | "APPROVAL_REQUIRED" | "DENIED" | "ERROR";
  guardrail_decision: GuardrailDecision;
  approval_id?: string | null;
  content: Record<string, unknown>[];
  is_error: boolean;
  dlp_redacted_count?: number;
}

export interface LocalMcpServerInfo {
  http_endpoint: string;
  stdio_command: string;
  stdio_args: string[];
  tools: McpToolInfo[];
  published_tools?: McpToolInfo[];
  tailscale_http_endpoints?: string[];
  tunnel_enabled?: boolean;
  client_snippets: Record<string, string>;
  ide_snippets?: Record<string, string>;
}

export interface ApprovalRequestItem {
  id: string;
  approval_type: ApprovalType;
  status: ApprovalStatus;
  mcp_server_id?: string | null;
  title: string;
  description: string;
  payload: Record<string, unknown>;
  decision_note?: string | null;
  created_at: string;
  resolved_at?: string | null;
}

export interface ApprovalResolveRequest {
  decision: "APPROVED" | "REJECTED";
  decision_note?: string;
}

export type OrchestratorRunStatus =
  | "PLANNING"
  | "AWAITING_PLAN_APPROVAL"
  | "CONTRACT_FREEZING"
  | "EXECUTING"
  | "VERIFYING"
  | "AWAITING_MERGE_APPROVAL"
  | "MERGING"
  | "COMPLETED"
  | "FAILED"
  | "ROLLED_BACK"
  | "CANCELLED";

export type DagTaskStatus =
  | "PENDING"
  | "BLOCKED"
  | "WORKTREE_READY"
  | "RUNNING"
  | "VERIFYING"
  | "SELF_HEALING"
  | "COMPLETED"
  | "FAILED"
  | "ESCALATED"
  | "SKIPPED";

export type WorktreeStatus =
  | "ACTIVE"
  | "MERGED"
  | "PRUNED"
  | "PENDING_CLEANUP"
  | "FAILED";

export interface ContractFreezeStep {
  step_id: string;
  description: string;
  target_files: string[];
  commands: string[];
}

export interface DagTaskSpec {
  task_key: string;
  title: string;
  description: string;
  depends_on: string[];
  assigned_provider_id: string;
  assigned_model_id?: string | null;
  allowed_paths: string[];
  forbidden_paths: string[];
  required_skills: string[];
  verification_commands: string[];
  acceptance_criteria: string[];
  max_attempts: number;
  timeout_sec: number;
}

export interface DagPlan {
  schema_version: "1.0";
  run_id: string;
  project_id: string;
  goal_summary: string;
  planner_model_id: string;
  base_branch: string;
  contract_freeze_steps: ContractFreezeStep[];
  tasks: DagTaskSpec[];
  post_merge_verification_commands: string[];
  agents_md_update_policy?: "orchestrator_only_after_merge";
}

export interface OrchestratorRunCreateRequest {
  project_id: string;
  conversation_id?: string | null;
  prompt: string;
  planner_model_id?: string | null;
  execution_mode_hint?: "single_cli_agent" | "multi_agent_orchestrator" | null;
  orchestration_mode?: "standard" | "strict_three_tier";
  max_review_cycles?: number;
  budget_limit_usd?: number;
}

export interface OrchestratorPlanUpdateRequest {
  goal_summary?: string | null;
  contract_freeze_steps?: ContractFreezeStep[] | null;
  tasks: DagTaskSpec[];
  post_merge_verification_commands?: string[] | null;
}

export interface OrchestratorApproveRequest {
  decision_note?: string | null;
}

export interface OrchestratorMergeRequest {
  approval_id?: string | null;
  decision_note?: string | null;
  update_agents_md?: boolean;
}

export interface OrchestratorRollbackRequest {
  reason?: string | null;
  cleanup_worktrees?: boolean;
}

export interface OrchestratorDiffFile {
  path: string;
  change_type: "A" | "M" | "D" | "R" | "U";
  insertions: number;
  deletions: number;
  within_allowed_paths: boolean;
  violation_reason?: string | null;
}

export interface WorktreeInfo {
  id: string;
  run_id: string;
  dag_task_id: string;
  branch_name: string;
  worktree_path: string;
  base_commit: string;
  head_commit?: string | null;
  status: WorktreeStatus;
  pending_cleanup: boolean;
  boundary_ok: boolean;
  boundary_violations: string[];
  changed_files: OrchestratorDiffFile[];
  diff_patch: string;
  created_at: string;
  removed_at?: string | null;
}

export interface ReviewerFeedbackEntry {
  cycle: number;
  verdict: "APPROVED" | "CHANGES_REQUESTED" | "ESCALATED";
  reviewer_model_id?: string;
  summary?: string;
  bug_report?: string | null;
  suggested_fixes?: string[];
  command_results?: Array<Record<string, unknown>>;
  created_at?: string;
}

export interface DagTaskStatusItem {
  id: string;
  run_id: string;
  task_key: string;
  title: string;
  description: string;
  depends_on: string[];
  assigned_provider_id: string;
  assigned_model_id?: string | null;
  allowed_paths: string[];
  forbidden_paths: string[];
  verification_commands: string[];
  acceptance_criteria: string[];
  status: DagTaskStatus;
  attempt_count: number;
  max_attempts: number;
  tier_role?: "architect" | "coder" | "tester";
  tier_label?: string;
  review_cycle?: number;
  max_review_cycles?: number;
  reviewer_verdict?: "APPROVED" | "CHANGES_REQUESTED" | "ESCALATED" | null;
  review_history?: ReviewerFeedbackEntry[];
  last_stderr?: string | null;
  report_path?: string | null;
  report_content?: string | null;
  exit_code?: number | null;
  worktree_path?: string | null;
  branch_name?: string | null;
  boundary_ok: boolean;
  boundary_violations: string[];
  changed_files: OrchestratorDiffFile[];
  diff_patch: string;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface OrchestratorTaskLogEntry {
  line_no: number;
  timestamp: string;
  stream: "stdout" | "stderr" | "system";
  chunk_utf8: string;
  redacted: boolean;
}

export interface OrchestratorTaskLogsResponse {
  run_id: string;
  dag_task_id: string;
  total_lines: number;
  offset: number;
  items: OrchestratorTaskLogEntry[];
}

export interface OrchestratorRun {
  id: string;
  project_id: string;
  conversation_id?: string | null;
  goal_summary: string;
  planner_model_id: string;
  status: OrchestratorRunStatus;
  base_branch: string;
  base_commit: string;
  rollback_tag: string;
  dag_plan?: DagPlan | null;
  execution_levels: string[][];
  approval_id?: string | null;
  merge_approval_id?: string | null;
  summary_report_md?: string | null;
  boundary_ok: boolean;
  boundary_violations: string[];
  total_cost_usd: number;
  orchestration_mode?: "standard" | "strict_three_tier";
  max_review_cycles?: number;
  budget_limit_usd?: number;
  is_self_repo?: boolean;
  risk_level?: "NORMAL" | "HIGH_RISK";
  immutable_core_hits?: string[];
  architect_tier_label?: string;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
  tasks: DagTaskStatusItem[];
  worktrees: WorktreeInfo[];
}

export interface PairingStartResponse {
  pairing_code: string;
  expires_at: string;
  ttl_seconds: number;
}

export interface HandoffClientInfo {
  id: string;
  name: string;
  pinned_extension_id: string;
  is_revoked: boolean;
  last_seen_at?: string | null;
  created_at: string;
}

export type ArtifactType =
  | "markdown"
  | "html"
  | "audio"
  | "image"
  | "video"
  | "3d_model"
  | "pdf"
  | "pptx"
  | "json"
  | "stems_bundle";

export type PipelineRunStatus =
  | "PENDING"
  | "RUNNING"
  | "AWAITING_HANDOFF"
  | "QUALITY_GATE_FAILED"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED";

export type PipelineStageType =
  | "llm_call"
  | "obsidian_rag"
  | "skill_apply"
  | "local_tool"
  | "media_api"
  | "web_handoff"
  | "transform"
  | "quality_gate";

export interface PipelineStageTransform {
  engine:
    | "regex"
    | "json_extract"
    | "ffmpeg"
    | "marp_cli"
    | "slidev_cli"
    | "demucs"
    | "none";
  config: Record<string, unknown>;
}

export interface PipelineQualityGate {
  gate_type:
    | "llm_critic"
    | "schema_check"
    | "audio_integrity"
    | "pdf_page_count"
    | "citation_verify"
    | "file_non_empty";
  min_score: number;
  max_retries: number;
  on_fail: "retry_stage" | "fallback_target" | "abort_pipeline" | "warn_and_continue";
}

export interface PipelineStageSpec {
  stage_id: string;
  title: string;
  stage_type: PipelineStageType;
  optional: boolean;
  primary_target?: string | null;
  fallback_targets: string[];
  skill_name?: string | null;
  parameters: Record<string, unknown>;
  transform?: PipelineStageTransform | null;
  quality_gate?: PipelineQualityGate | null;
  save_as_artifact: boolean;
}

export interface PipelineInputPropertySchema {
  type?: "string" | "integer" | "number" | "boolean" | "array" | "object";
  title?: string;
  description?: string;
  default?: unknown;
  enum?: Array<string | number | boolean>;
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
}

export interface PipelineInputsSchema {
  type?: string;
  required?: string[];
  properties?: Record<string, PipelineInputPropertySchema>;
}

export interface PipelineManifest {
  schema_version: string;
  pipeline_id: string;
  display_name: string;
  description: string;
  category_id: number;
  supports_local_only: boolean;
  aliases: string[];
  inputs_schema: PipelineInputsSchema;
  output_artifact_type: ArtifactType;
  stages: PipelineStageSpec[];
}

export interface PipelineRunRequest {
  project_id?: string | null;
  conversation_id?: string | null;
  inputs: Record<string, unknown>;
}

export interface Artifact {
  id: string;
  pipeline_run_id?: string | null;
  project_id?: string | null;
  filename: string;
  artifact_type: ArtifactType;
  mime_type: string;
  file_path: string;
  size_bytes: number;
  sha256: string;
  pinned: boolean;
  metadata: Record<string, unknown>;
  expires_at?: string | null;
  created_at: string;
}

export interface ArtifactSaveToObsidianRequest {
  rel_path?: string | null;
  folder?: string;
  title?: string | null;
  tags?: string[];
}

export interface ArtifactSaveToObsidianResponse {
  artifact_id: string;
  rel_path: string;
  indexed: boolean;
}

export interface PipelineRun {
  id: string;
  pipeline_id: string;
  resolved_pipeline_id: string;
  project_id?: string | null;
  conversation_id?: string | null;
  status: PipelineRunStatus;
  current_stage?: string | null;
  progress_pct: number;
  inputs: Record<string, unknown>;
  stage_outputs: Record<string, unknown>;
  error_message?: string | null;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
  artifacts: Artifact[];
}

export type HandoffSessionStatus =
  | "CREATED"
  | "DISPATCHED"
  | "INJECTED"
  | "AWAITING_USER_ACTION"
  | "CAPTURED"
  | "COMPLETED"
  | "EXPIRED"
  | "CANCELLED"
  | "FAILED";

export type HandoffTargetSite = "claude_free" | "gamma" | "alice_ai" | "suno";

export type HandoffReturnFormat =
  | "markdown"
  | "audio_url"
  | "presentation_url"
  | "file_download";

export interface HandoffSession {
  id: string;
  client_id?: string | null;
  conversation_id?: string | null;
  pipeline_run_id?: string | null;
  target_site: HandoffTargetSite;
  target_url: string;
  status: HandoffSessionStatus;
  payload: Record<string, unknown>;
  result: Record<string, unknown>;
  fallback_clipboard: boolean;
  expires_at: string;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface TokenConversationBreakdown {
  conversation_id?: string | null;
  title: string;
  project_id?: string | null;
  project_name?: string | null;
  is_deleted: boolean;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_rub: number;
  last_used_at?: string | null;
}

export interface TokenProjectBreakdown {
  project_id?: string | null;
  project_name: string;
  is_deleted: boolean;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_rub: number;
}

export interface TokenModelBreakdown {
  provider_id: string;
  model_id: string;
  cost_tier: string;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  cost_rub: number;
}

export interface TokensSummaryResponse {
  lifetime_requests: number;
  lifetime_prompt_tokens: number;
  lifetime_completion_tokens: number;
  lifetime_reasoning_tokens: number;
  lifetime_total_tokens: number;
  lifetime_cost_usd: number;
  lifetime_cost_rub: number;
  deleted_conversations_tokens: number;
  deleted_conversations_count: number;
  fx_usd_rub: number;
  by_conversation: TokenConversationBreakdown[];
  by_project: TokenProjectBreakdown[];
  by_model: TokenModelBreakdown[];
}

export interface ProviderLimitProfileUpdate {
  limit_5h_tokens: number;
  limit_7d_tokens: number;
  limit_30d_tokens: number;
  rpm_limit: number;
  rpd_requests: number;
}

export interface ProviderLimitProfile extends ProviderLimitProfileUpdate {
  provider_id: string;
  updated_at?: string | null;
}

export type QuotaWindowKey = "5h" | "7d" | "30d" | "rpm" | "rpd";

export interface QuotaWindowUsage {
  window_key: QuotaWindowKey;
  label: string;
  unit: "tokens" | "requests";
  used: number;
  limit: number;
  remaining?: number | null;
  pct_remaining?: number | null;
  exhausted: boolean;
  reset_at?: string | null;
  seconds_until_reset?: number | null;
}

export interface ProviderSlidingQuotaStatus {
  provider_id: string;
  display_name: string;
  contour: Contour;
  enabled: boolean;
  health: ProviderHealth;
  circuit_state: CircuitState;
  cooldown_until?: string | null;
  total_key_count?: number;
  active_key_count?: number;
  limits: ProviderLimitProfile;
  windows: QuotaWindowUsage[];
  any_exhausted: boolean;
  min_pct_remaining?: number | null;
}

export interface QuotasAnalyticsResponse {
  generated_at: string;
  providers: ProviderSlidingQuotaStatus[];
}

export type TranslatorEngine = "external" | "offline_cpu" | "local_llm";
export type ExternalTranslatorProvider = "google" | "yandex";

export interface TranslatorStatusResponse {
  enabled: boolean;
  engine: TranslatorEngine;
  external_provider: ExternalTranslatorProvider;
  round_trip: boolean;
  has_yandex_key: boolean;
  offline_cpu_ready: boolean;
  offline_cpu_backend?: string | null;
  offline_cpu_status: string;
  local_llm_ready: boolean;
  local_llm_status: string;
}

export interface TranslatorUpdateRequest {
  enabled?: boolean | null;
  engine?: TranslatorEngine | null;
  external_provider?: ExternalTranslatorProvider | null;
  round_trip?: boolean | null;
  yandex_api_key?: string | null;
  clear_yandex_key?: boolean;
}

export type MediaTranscribeEngine = "cloud_free" | "local_cpu" | "mock";

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
}

export interface MediaTranscribeResponse {
  text: string;
  segments: TranscriptSegment[];
  duration_sec: number;
  engine_used: string;
}

export interface MediaStatusResponse {
  ffmpeg_available: boolean;
  ffmpeg_path?: string | null;
  faster_whisper_available: boolean;
  groq_key_configured: boolean;
  gemini_key_configured: boolean;
  mock_enabled: boolean;
}

export interface SystemPreferencesResponse {
  auto_megaprompt_short_complex: boolean;
  dlp_enabled: boolean;
  dlp_allow_paid_zero_retention: boolean;
}

export interface SystemPreferencesUpdateRequest {
  auto_megaprompt_short_complex?: boolean | null;
  dlp_enabled?: boolean | null;
  dlp_allow_paid_zero_retention?: boolean | null;
}

export interface UserProfileResponse {
  display_name: string;
  avatar_initials: string;
  node_name: string;
  remote_access_enabled: boolean;
  allow_tunnel: boolean;
  tailscale_hints: string[];
  updated_at: string;
}

export interface UserProfileUpdateRequest {
  display_name?: string | null;
  avatar_initials?: string | null;
  node_name?: string | null;
  remote_access_enabled?: boolean | null;
}

export interface DevicePairCodeResponse {
  pairing_code: string;
  expires_at: string;
  ttl_seconds: number;
  node_name: string;
  host_hints: string[];
  port: number;
}

export interface DeviceClaimResponse {
  device_id: string;
  device_name: string;
  device_token: string;
  node_name: string;
  created_at: string;
}

export interface PairedDeviceInfo {
  id: string;
  device_name: string;
  created_at: string;
  last_seen_at?: string | null;
  last_ip?: string | null;
  revoked_at?: string | null;
  is_revoked: boolean;
}

export interface DiscoveredModelItem {
  id: string;
  provider_id: string;
  provider_display_name?: string;
  model_slug: string;
  display_name: string;
  tier: DiscoveredModelTier;
  is_free: boolean;
  context_length: number;
  supports_tools: boolean;
  supports_vision: boolean;
  origin_country: OriginCountryCode;
  avg_ttft_ms: number;
  health_score: number;
  quality_rank?: number;
  last_seen_at: string;
  enabled: boolean;
}

export interface ProviderCatalogSyncResult {
  provider_id: string;
  ok: boolean;
  discovered_count: number;
  free_count: number;
  detail: string;
}

export interface CatalogSyncResponse {
  synced_providers: number;
  failed_providers: number;
  total_discovered: number;
  free_discovered: number;
  available_free_models: number;
  available_free_tokens_pool: number;
  provider_results: ProviderCatalogSyncResult[];
  synced_at: string;
}

export interface CatalogListResponse {
  items: DiscoveredModelItem[];
  total: number;
  total_catalog_models: number;
  available_free_models: number;
  available_free_tokens_pool: number;
  limit: number;
  offset: number;
  last_synced_at?: string | null;
}

export interface ProviderKeysStatusResponse {
  provider_id: string;
  total_key_count: number;
  active_key_count: number;
  key_pool: ProviderKeySlotStatus[];
}

export interface CustomProviderIngestRequest {
  name: string;
  base_url: string;
  api_keys: string[];
  is_free_tier: boolean;
  origin_country?: OriginCountryCode | null;
}

export interface CustomProviderIngestResponse {
  provider: ProviderStatus;
  imported_models_count: number;
  free_models_count: number;
  active_keys_count: number;
  discovered_models: DiscoveredModelItem[];
}

export type RoutingTransportKind = "api" | "web_extension" | "web_playwright";
export type WebBridgeArbiterPolicy =
  | "auto"
  | "prefer_extension"
  | "prefer_playwright"
  | "api_only";
export type WebBridgeTransportName = "extension" | "playwright";
export type WebBridgeChallengeType = "CAPTCHA_REQUIRED" | "LOGIN_REQUIRED";
export type WebAdapterTier = "local_free" | "balanced" | "flagship_api";
export type AntibotStrictness = "low" | "medium" | "high";

export interface WebAdapterModelDescriptor {
  slug: string;
  display_name: string;
  context_length: number;
  quality_rank: number;
  supports_tools: boolean;
  supports_vision: boolean;
}

export interface WebAdapterSelectors {
  input: string[];
  submit_button: string[];
  stop_button: string[];
  response_container: string[];
  new_chat_button: string[];
  captcha_indicators: string[];
  login_indicators?: string[];
}

export interface WebAdapterNetworkIntercept {
  sse_url_patterns: string[];
  json_content_paths?: string[];
}

export interface WebAdapterHumanBehavior {
  typing_mode: "paste_with_jitter" | "chunked_type";
  min_delay_ms: number;
  max_delay_ms: number;
  cooldown_between_requests_sec: number;
  max_requests_per_hour: number;
}

export interface WebAdapterStatus {
  id: string;
  display_name: string;
  base_url: string;
  origin_country: OriginCountryCode;
  tier: WebAdapterTier;
  enabled: boolean;
  is_builtin: boolean;
  antibot_strictness: AntibotStrictness;
  models: WebAdapterModelDescriptor[];
  selectors: WebAdapterSelectors;
  network_intercept: WebAdapterNetworkIntercept;
  human_behavior: WebAdapterHumanBehavior;
  available_transports: WebBridgeTransportName[];
  preferred_transport?: WebBridgeTransportName | null;
  in_cooldown: boolean;
  cooldown_until?: string | null;
  last_error_code?: string | null;
  last_error_message?: string | null;
  requests_last_hour: number;
  remaining_requests_this_hour: number;
  last_transport?: string | null;
  updated_at: string;
}

export interface WebAdapterUpsertRequest {
  raw_recipe?: string | null;
  recipe?: Record<string, unknown> | null;
}

export interface WebAdapterPatchRequest {
  enabled?: boolean | null;
  reset_cooldown?: boolean;
}

export interface WebAdapterTestResponse {
  adapter_id: string;
  ok: boolean;
  chosen_transport?: WebBridgeTransportName | null;
  fallback_transport?: WebBridgeTransportName | null;
  in_cooldown: boolean;
  remaining_requests_this_hour: number;
  arbiter_reason: string;
  detail: string;
}

export interface WebAdapterOpenTabResponse {
  adapter_id: string;
  target_url: string;
  dispatched_to_extension: boolean;
  cooldown_cleared: boolean;
  detail: string;
}

export interface WebBridgeSettingsPayload {
  arbiter_policy: WebBridgeArbiterPolicy;
  playwright_enabled: boolean;
  playwright_headless: boolean;
  playwright_user_data_dir: string;
  playwright_cdp_url?: string | null;
  playwright_max_concurrent_tabs: number;
}

export interface WebBridgeSettingsUpdateRequest {
  arbiter_policy?: WebBridgeArbiterPolicy | null;
  playwright_enabled?: boolean | null;
  playwright_headless?: boolean | null;
  playwright_user_data_dir?: string | null;
  playwright_cdp_url?: string | null;
  playwright_max_concurrent_tabs?: number | null;
}

export interface WebBridgeExtensionTransportStatus {
  online: boolean;
  connected_clients: number;
  paired_clients: number;
  authorized_sites: string[];
}

export interface WebBridgePlaywrightTransportStatus {
  installed: boolean;
  enabled: boolean;
  ready: boolean;
  headless: boolean;
  user_data_dir: string;
  cdp_url?: string | null;
  max_concurrent_tabs: number;
  active_tabs: number;
  install_command: string;
  detail: string;
}

export interface WebBridgeStatusResponse {
  extension: WebBridgeExtensionTransportStatus;
  playwright: WebBridgePlaywrightTransportStatus;
  settings: WebBridgeSettingsPayload;
  adapters_count: number;
  enabled_adapters_count: number;
}

export type GatewayDefaultProfile =
  | "auto"
  | "eco"
  | "max"
  | "code"
  | "balanced"
  | "eco_first"
  | "quality_first"
  | "local_only";

export interface GatewayKeyCreateRequest {
  name: string;
  default_profile?: GatewayDefaultProfile;
  rpm_limit?: number;
  allow_web_bridge?: boolean;
}

export interface GatewayKeyInfo {
  id: string;
  name: string;
  key_prefix: string;
  default_profile: GatewayDefaultProfile;
  rpm_limit: number;
  allow_web_bridge: boolean;
  total_requests: number;
  total_tokens: number;
  last_used_at?: string | null;
  created_at: string;
  revoked_at?: string | null;
  is_revoked: boolean;
}

export interface GatewayKeyCreatedResponse extends GatewayKeyInfo {
  api_key: string;
}

export interface GatewayKeyListResponse {
  items: GatewayKeyInfo[];
  base_url: string;
  tailscale_base_urls: string[];
}

