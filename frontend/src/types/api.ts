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
  supported_categories: number[];
  latency_class:
    | "ultra_fast"
    | "fast"
    | "balanced"
    | "slow_reasoning"
    | "async_media_job";
  enabled: boolean;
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
  base_url: string | null;
  runtime_endpoint: string | null;
  has_secret: boolean;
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

export interface RoutingReceipt {
  id: string;
  block_id: BlockId;
  category_id: number;
  category_slug: string;
  complexity: number;
  execution_mode: ExecutionMode;
  provider_id: string;
  model_id: string;
  contour: Contour;
  cost_tier: CostTier;
  proxy_policy_applied: ProxyPolicy;
  egress_country: string | null;
  activated_skills: string[];
  obsidian_chunks_count: number;
  estimated_cost_usd: number;
  estimated_cost_rub: number;
  decision_reason: string;
  escalation_targets: string[];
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

export interface LlmOpsAnalytics {
  total_requests: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_cost_usd: number;
  total_cost_rub: number;
  avg_latency_ms: number;
  escalation_rate_pct: number;
  fx_usd_rub: number;
  by_provider: ProviderLlmOpsBreakdown[];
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
