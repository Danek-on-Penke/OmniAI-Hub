/** Strict TypeScript WebSocket event contracts matching schemas/ws-events.schema.json. */

import type {
  ApprovalType,
  BlockId,
  CircuitState,
  Contour,
  CostTier,
  DagTaskStatus,
  ExecutionMode,
  HandoffReturnFormat,
  HandoffSessionStatus,
  HandoffTargetSite,
  ObsidianRefItem,
  ObsidianSyncStatus,
  OrchestratorRunStatus,
  PipelineRunStatus,
  ProxyPolicy,
  QuotaMode,
  RoutingTransportKind,
  TriageSource,
  WebBridgeChallengeType,
} from "./api";

export type WsDirection =
  | "server_to_client"
  | "client_to_server"
  | "bidirectional";

export type WsEventType =
  | "chat.delta"
  | "chat.receipt"
  | "chat.completed"
  | "pty.output"
  | "pty.resize"
  | "pty.input"
  | "pty.exit"
  | "dag.status"
  | "dag.task_update"
  | "quota.updated"
  | "circuit.changed"
  | "approval.requested"
  | "approval.resolved"
  | "pipeline.stage_update"
  | "handoff.dispatch"
  | "handoff.capture"
  | "handoff.status"
  | "web_bridge.challenge"
  | "obsidian.index_progress"
  | "system.error";

export interface ChatDeltaPayload {
  conversation_id: string;
  message_id: string;
  delta_text: string;
  is_reasoning?: boolean;
}

export interface ChatReceiptPayload {
  receipt_id: string;
  conversation_id: string;
  message_id: string;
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
  egress_country?: string | null;
  activated_skills?: string[];
  obsidian_chunks_count?: number;
  obsidian_refs?: ObsidianRefItem[];
  attached_files?: string[];
  estimated_cost_usd?: number;
  estimated_cost_rub?: number;
  decision_reason: string;
  escalation_targets?: string[];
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

export interface ChatCompletedPayload {
  conversation_id: string;
  message_id: string;
  finish_reason: "stop" | "length" | "cancelled" | "fallback_required";
  prompt_tokens?: number;
  completion_tokens?: number;
  cost_usd?: number;
  cost_rub?: number;
  latency_ms?: number;
  final_content?: string | null;
}

export interface QuotaUpdatedPayload {
  provider_id: string;
  model_id?: string | null;
  quota_mode: QuotaMode;
  window_name: string;
  used_units: number;
  limit_units: number;
  budget_spent?: number;
  reset_at?: string | null;
}

export interface CircuitChangedPayload {
  provider_id: string;
  model_id?: string | null;
  state: CircuitState;
  geo_blocked: boolean;
  cooldown_until?: string | null;
  reason?: string;
}

export interface ObsidianIndexProgressPayload {
  sync_status: ObsidianSyncStatus;
  indexed_notes: number;
  total_notes: number;
  last_note_path?: string | null;
}

export interface ApprovalRequestedPayload {
  approval_id: string;
  approval_type: ApprovalType;
  title: string;
  description: string;
  payload?: Record<string, unknown>;
  expires_at?: string | null;
}

export interface ApprovalResolvedPayload {
  approval_id: string;
  status: "APPROVED" | "REJECTED" | "EXPIRED";
  decision_note?: string | null;
}

export interface SystemErrorPayload {
  error_code: string;
  message: string;
  recoverable?: boolean;
}

export interface DagStatusPayload {
  run_id: string;
  status: OrchestratorRunStatus;
  message?: string;
}

export interface DagTaskUpdatePayload {
  run_id: string;
  dag_task_id: string;
  task_key: string;
  status: DagTaskStatus;
  attempt_count: number;
  verification_summary?: string;
  worktree_path?: string | null;
  branch_name?: string | null;
  boundary_ok?: boolean;
  boundary_violations?: string[];
  error_summary?: string | null;
  tier_role?: "architect" | "coder" | "tester";
  tier_label?: string;
  review_cycle?: number;
  max_review_cycles?: number;
  reviewer_verdict?: "APPROVED" | "CHANGES_REQUESTED" | "ESCALATED" | null;
}

export interface PtyOutputPayload {
  run_id: string;
  dag_task_id: string;
  chunk_utf8: string;
  stream?: "stdout" | "stderr" | "system";
  redacted?: boolean;
}

export interface PtyExitPayload {
  run_id: string;
  dag_task_id: string;
  exit_code: number;
  killed_by_timeout?: boolean;
}

export interface PtyInputPayload {
  run_id: string;
  dag_task_id: string;
  data: string;
}

export interface PtyResizePayload {
  run_id: string;
  dag_task_id: string;
  cols: number;
  rows: number;
}

export interface PipelineStageUpdatePayload {
  pipeline_run_id: string;
  pipeline_id: string;
  status: PipelineRunStatus;
  current_stage: string;
  stage_title?: string;
  progress_pct?: number;
  artifact_ids?: string[];
  detail?: string | null;
  error_message?: string | null;
}

export interface HandoffDispatchPayload {
  session_id: string;
  target_site: HandoffTargetSite;
  target_url: string;
  payload: Record<string, unknown>;
  return_format: HandoffReturnFormat;
}

export interface HandoffCapturePayload {
  session_id: string;
  captured_at: string;
  fallback_clipboard?: boolean;
  result: Record<string, unknown>;
}

export interface HandoffStatusPayload {
  session_id: string;
  status: HandoffSessionStatus;
  detail?: string;
}

export interface WebBridgeChallengePayload {
  challenge_id: string;
  conversation_id?: string | null;
  message_id?: string | null;
  adapter_id: string;
  display_name: string;
  target_url: string;
  challenge_type: WebBridgeChallengeType;
  transport: "web_extension" | "web_playwright";
  detail?: string;
}

interface WsEnvelopeBase<TType extends WsEventType, TPayload> {
  event_id: string;
  seq: number;
  timestamp: string;
  direction: WsDirection;
  event_type: TType;
  payload: TPayload;
}

export type WsEventEnvelope =
  | WsEnvelopeBase<"chat.delta", ChatDeltaPayload>
  | WsEnvelopeBase<"chat.receipt", ChatReceiptPayload>
  | WsEnvelopeBase<"chat.completed", ChatCompletedPayload>
  | WsEnvelopeBase<"dag.status", DagStatusPayload>
  | WsEnvelopeBase<"dag.task_update", DagTaskUpdatePayload>
  | WsEnvelopeBase<"pty.output", PtyOutputPayload>
  | WsEnvelopeBase<"pty.exit", PtyExitPayload>
  | WsEnvelopeBase<"pty.input", PtyInputPayload>
  | WsEnvelopeBase<"pty.resize", PtyResizePayload>
  | WsEnvelopeBase<"quota.updated", QuotaUpdatedPayload>
  | WsEnvelopeBase<"circuit.changed", CircuitChangedPayload>
  | WsEnvelopeBase<"obsidian.index_progress", ObsidianIndexProgressPayload>
  | WsEnvelopeBase<"approval.requested", ApprovalRequestedPayload>
  | WsEnvelopeBase<"approval.resolved", ApprovalResolvedPayload>
  | WsEnvelopeBase<"pipeline.stage_update", PipelineStageUpdatePayload>
  | WsEnvelopeBase<"handoff.dispatch", HandoffDispatchPayload>
  | WsEnvelopeBase<"handoff.capture", HandoffCapturePayload>
  | WsEnvelopeBase<"handoff.status", HandoffStatusPayload>
  | WsEnvelopeBase<"web_bridge.challenge", WebBridgeChallengePayload>
  | WsEnvelopeBase<"system.error", SystemErrorPayload>;
