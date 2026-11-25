/** Strict TypeScript WebSocket event contracts matching schemas/ws-events.schema.json. */

import type {
  ApprovalType,
  BlockId,
  CircuitState,
  Contour,
  CostTier,
  ExecutionMode,
  ObsidianRefItem,
  ObsidianSyncStatus,
  ProxyPolicy,
  QuotaMode,
  TriageSource,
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
  | WsEnvelopeBase<"quota.updated", QuotaUpdatedPayload>
  | WsEnvelopeBase<"circuit.changed", CircuitChangedPayload>
  | WsEnvelopeBase<"obsidian.index_progress", ObsidianIndexProgressPayload>
  | WsEnvelopeBase<"approval.requested", ApprovalRequestedPayload>
  | WsEnvelopeBase<"approval.resolved", ApprovalResolvedPayload>
  | WsEnvelopeBase<"system.error", SystemErrorPayload>
  | WsEnvelopeBase<
      Exclude<
        WsEventType,
        | "chat.delta"
        | "chat.receipt"
        | "chat.completed"
        | "quota.updated"
        | "circuit.changed"
        | "obsidian.index_progress"
        | "approval.requested"
        | "approval.resolved"
        | "system.error"
      >,
      Record<string, unknown>
    >;
