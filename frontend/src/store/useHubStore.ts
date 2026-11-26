/** Zustand client & realtime WebSocket state store for OmniAI Hub Stage 1 MVP. */

import { create } from "zustand";
import type { SessionCredentials } from "../api/client";
import type { WsConnectionStatus } from "../api/ws";
import type {
  CostPreference,
  MessageUsage,
  OrchestratorRunStatus,
  OrchestratorTaskLogEntry,
  RoutingReceipt,
} from "../types/api";
import type {
  ChatCompletedPayload,
  ChatDeltaPayload,
  ChatReceiptPayload,
  DagStatusPayload,
  DagTaskUpdatePayload,
  HandoffCapturePayload,
  HandoffStatusPayload,
  ObsidianIndexProgressPayload,
  PipelineStageUpdatePayload,
  PtyExitPayload,
  PtyOutputPayload,
  SystemErrorPayload,
} from "../types/ws";

export type AuthStatus =
  | "bootstrapping"
  | "ready"
  | "needs_token"
  | "auth_error";

export type SettingsTab = "providers" | "proxies" | "extension";
export type MainView =
  | "chat"
  | "memory"
  | "pipelines"
  | "analytics"
  | "orchestrator";
export type MemoryTab = "obsidian" | "skills" | "projects" | "mcp";

const MAX_PTY_LOG_ENTRIES = 5000;

export interface ActiveStreamState {
  messageId: string;
  conversationId: string;
  content: string;
  reasoning: string;
  receipt: RoutingReceipt | null;
  status: "streaming" | "completed" | "cancelled" | "error";
  usage: MessageUsage | null;
  finishReason: ChatCompletedPayload["finish_reason"] | null;
}

interface HubStoreState {
  session: SessionCredentials | null;
  authStatus: AuthStatus;
  authErrorMessage: string | null;

  wsStatus: WsConnectionStatus;
  lastWsSeq: number;

  activeConversationId: string | null;
  selectionMode: "auto" | "explicit";
  selectedProviderId: string | null;
  selectedModelId: string | null;
  costPreference: CostPreference;

  activeStreams: Record<string, ActiveStreamState>;
  streamingByConversation: Record<string, string>;
  lastSystemError: SystemErrorPayload | null;

  settingsOpen: boolean;
  settingsTab: SettingsTab;
  activeView: MainView;
  memoryTab: MemoryTab;
  obsidianProgress: ObsidianIndexProgressPayload | null;
  pendingApprovalsCount: number;

  activeOrchestratorRunId: string | null;
  orchestratorRunEvents: Record<
    string,
    { status: OrchestratorRunStatus; message?: string }
  >;
  orchestratorTaskUpdates: Record<string, DagTaskUpdatePayload>;
  orchestratorLogs: Record<string, OrchestratorTaskLogEntry[]>;
  orchestratorExitCodes: Record<
    string,
    { exitCode: number; killedByTimeout?: boolean }
  >;

  activePipelineId: string | null;
  activePipelineRunId: string | null;
  pipelineStageUpdates: Record<string, PipelineStageUpdatePayload>;
  pipelineStageHistory: Record<string, PipelineStageUpdatePayload[]>;
  handoffStatusUpdates: Record<string, HandoffStatusPayload>;
  handoffCaptureUpdates: Record<string, HandoffCapturePayload>;

  setSession: (
    session: SessionCredentials | null,
    status: AuthStatus,
    errorMessage?: string | null,
  ) => void;
  setWsStatus: (status: WsConnectionStatus) => void;
  setLastWsSeq: (seq: number) => void;

  setActiveConversationId: (id: string | null) => void;
  setAutoRoute: () => void;
  setExplicitTarget: (providerId: string, modelId: string) => void;
  setCostPreference: (pref: CostPreference) => void;

  beginStream: (
    conversationId: string,
    messageId: string,
    receipt: RoutingReceipt,
  ) => void;
  applyChatReceipt: (payload: ChatReceiptPayload) => void;
  applyChatDelta: (payload: ChatDeltaPayload) => void;
  applyChatCompleted: (payload: ChatCompletedPayload) => void;
  clearStream: (messageId: string) => void;

  setSystemError: (err: SystemErrorPayload | null) => void;
  openSettings: (tab?: SettingsTab) => void;
  closeSettings: () => void;
  setActiveView: (view: MainView) => void;
  setMemoryTab: (tab: MemoryTab) => void;
  setObsidianProgress: (progress: ObsidianIndexProgressPayload | null) => void;
  setPendingApprovalsCount: (count: number) => void;

  setActiveOrchestratorRunId: (runId: string | null) => void;
  applyDagStatus: (payload: DagStatusPayload) => void;
  applyDagTaskUpdate: (payload: DagTaskUpdatePayload) => void;
  appendPtyOutput: (payload: PtyOutputPayload, timestamp?: string) => void;
  applyPtyExit: (payload: PtyExitPayload) => void;
  hydrateTaskLogs: (
    dagTaskId: string,
    entries: OrchestratorTaskLogEntry[],
  ) => void;

  setActivePipelineId: (pipelineId: string | null) => void;
  setActivePipelineRunId: (runId: string | null) => void;
  applyPipelineStageUpdate: (payload: PipelineStageUpdatePayload) => void;
  applyHandoffStatus: (payload: HandoffStatusPayload) => void;
  applyHandoffCapture: (payload: HandoffCapturePayload) => void;
}

function receiptFromWsPayload(payload: ChatReceiptPayload): RoutingReceipt {
  return {
    id: payload.receipt_id,
    block_id: payload.block_id,
    category_id: payload.category_id,
    category_slug: payload.category_slug,
    complexity: payload.complexity,
    execution_mode: payload.execution_mode,
    triage_source: payload.triage_source,
    triage_latency_ms: payload.triage_latency_ms,
    fallback_used: payload.fallback_used ?? false,
    fallback_reason: payload.fallback_reason ?? null,
    provider_id: payload.provider_id,
    model_id: payload.model_id,
    contour: payload.contour,
    cost_tier: payload.cost_tier,
    proxy_policy_applied: payload.proxy_policy_applied,
    egress_country: payload.egress_country ?? null,
    activated_skills: payload.activated_skills ?? [],
    obsidian_chunks_count: payload.obsidian_chunks_count ?? 0,
    obsidian_refs: payload.obsidian_refs ?? [],
    attached_files: payload.attached_files ?? [],
    estimated_cost_usd: payload.estimated_cost_usd ?? 0,
    estimated_cost_rub: payload.estimated_cost_rub ?? 0,
    decision_reason: payload.decision_reason,
    escalation_targets: payload.escalation_targets ?? [],
  };
}

export const useHubStore = create<HubStoreState>((set) => ({
  session: null,
  authStatus: "bootstrapping",
  authErrorMessage: null,

  wsStatus: "disconnected",
  lastWsSeq: 0,

  activeConversationId: null,
  selectionMode: "auto",
  selectedProviderId: null,
  selectedModelId: null,
  costPreference: "balanced",

  activeStreams: {},
  streamingByConversation: {},
  lastSystemError: null,

  settingsOpen: false,
  settingsTab: "providers",
  activeView: "chat",
  memoryTab: "obsidian",
  obsidianProgress: null,
  pendingApprovalsCount: 0,

  activeOrchestratorRunId: null,
  orchestratorRunEvents: {},
  orchestratorTaskUpdates: {},
  orchestratorLogs: {},
  orchestratorExitCodes: {},

  activePipelineId: null,
  activePipelineRunId: null,
  pipelineStageUpdates: {},
  pipelineStageHistory: {},
  handoffStatusUpdates: {},
  handoffCaptureUpdates: {},

  setSession: (session, authStatus, authErrorMessage = null) =>
    set({ session, authStatus, authErrorMessage }),

  setWsStatus: (wsStatus) => set({ wsStatus }),
  setLastWsSeq: (lastWsSeq) => set({ lastWsSeq }),

  setActiveConversationId: (activeConversationId) =>
    set({ activeConversationId }),

  setAutoRoute: () =>
    set({
      selectionMode: "auto",
      selectedProviderId: null,
      selectedModelId: null,
    }),

  setExplicitTarget: (providerId, modelId) =>
    set({
      selectionMode: "explicit",
      selectedProviderId: providerId,
      selectedModelId: modelId,
    }),

  setCostPreference: (costPreference) => set({ costPreference }),

  beginStream: (conversationId, messageId, receipt) =>
    set((state) => {
      const existing = state.activeStreams[messageId];
      return {
        activeStreams: {
          ...state.activeStreams,
          [messageId]: {
            messageId,
            conversationId,
            content: existing?.content ?? "",
            reasoning: existing?.reasoning ?? "",
            receipt: existing?.receipt ?? receipt,
            status: "streaming",
            usage: existing?.usage ?? null,
            finishReason: null,
          },
        },
        streamingByConversation: {
          ...state.streamingByConversation,
          [conversationId]: messageId,
        },
      };
    }),

  applyChatReceipt: (payload) =>
    set((state) => {
      const existing = state.activeStreams[payload.message_id];
      const receipt = receiptFromWsPayload(payload);
      return {
        activeStreams: {
          ...state.activeStreams,
          [payload.message_id]: {
            messageId: payload.message_id,
            conversationId: payload.conversation_id,
            content: existing?.content ?? "",
            reasoning: existing?.reasoning ?? "",
            receipt,
            status: existing?.status ?? "streaming",
            usage: existing?.usage ?? null,
            finishReason: existing?.finishReason ?? null,
          },
        },
        streamingByConversation: {
          ...state.streamingByConversation,
          [payload.conversation_id]: payload.message_id,
        },
      };
    }),

  applyChatDelta: (payload) =>
    set((state) => {
      const existing = state.activeStreams[payload.message_id] ?? {
        messageId: payload.message_id,
        conversationId: payload.conversation_id,
        content: "",
        reasoning: "",
        receipt: null,
        status: "streaming" as const,
        usage: null,
        finishReason: null,
      };
      return {
        activeStreams: {
          ...state.activeStreams,
          [payload.message_id]: {
            ...existing,
            content: payload.is_reasoning
              ? existing.content
              : existing.content + payload.delta_text,
            reasoning: payload.is_reasoning
              ? existing.reasoning + payload.delta_text
              : existing.reasoning,
          },
        },
      };
    }),

  applyChatCompleted: (payload) =>
    set((state) => {
      const existing = state.activeStreams[payload.message_id];
      const status =
        payload.finish_reason === "cancelled"
          ? "cancelled"
          : payload.finish_reason === "fallback_required"
            ? "error"
            : "completed";

      const usage: MessageUsage | null =
        existing?.receipt
          ? {
              provider_id: existing.receipt.provider_id,
              model_id: existing.receipt.model_id,
              prompt_tokens: payload.prompt_tokens ?? 0,
              completion_tokens: payload.completion_tokens ?? 0,
              reasoning_tokens: 0,
              cost_usd: payload.cost_usd ?? 0,
              cost_rub: payload.cost_rub ?? 0,
              latency_ms: payload.latency_ms ?? 0,
            }
          : null;

      const nextStreamingByConv = { ...state.streamingByConversation };
      if (nextStreamingByConv[payload.conversation_id] === payload.message_id) {
        delete nextStreamingByConv[payload.conversation_id];
      }

      return {
        activeStreams: {
          ...state.activeStreams,
          [payload.message_id]: {
            messageId: payload.message_id,
            conversationId: payload.conversation_id,
            content: existing?.content ?? "",
            reasoning: existing?.reasoning ?? "",
            receipt: existing?.receipt ?? null,
            status,
            usage,
            finishReason: payload.finish_reason,
          },
        },
        streamingByConversation: nextStreamingByConv,
      };
    }),

  clearStream: (messageId) =>
    set((state) => {
      if (!(messageId in state.activeStreams)) return state;
      const nextStreams = { ...state.activeStreams };
      const convId = nextStreams[messageId].conversationId;
      delete nextStreams[messageId];
      const nextByConv = { ...state.streamingByConversation };
      if (nextByConv[convId] === messageId) {
        delete nextByConv[convId];
      }
      return {
        activeStreams: nextStreams,
        streamingByConversation: nextByConv,
      };
    }),

  setSystemError: (lastSystemError) => set({ lastSystemError }),

  openSettings: (tab = "providers") =>
    set({ settingsOpen: true, settingsTab: tab }),

  closeSettings: () => set({ settingsOpen: false }),
  setActiveView: (activeView) => set({ activeView }),
  setMemoryTab: (memoryTab) => set({ memoryTab }),
  setObsidianProgress: (obsidianProgress) => set({ obsidianProgress }),
  setPendingApprovalsCount: (pendingApprovalsCount) =>
    set({ pendingApprovalsCount }),

  setActiveOrchestratorRunId: (activeOrchestratorRunId) =>
    set({ activeOrchestratorRunId }),

  applyDagStatus: (payload) =>
    set((state) => ({
      orchestratorRunEvents: {
        ...state.orchestratorRunEvents,
        [payload.run_id]: {
          status: payload.status,
          message: payload.message,
        },
      },
    })),

  applyDagTaskUpdate: (payload) =>
    set((state) => ({
      orchestratorTaskUpdates: {
        ...state.orchestratorTaskUpdates,
        [payload.dag_task_id]: payload,
      },
    })),

  appendPtyOutput: (payload, timestamp) =>
    set((state) => {
      const existing = state.orchestratorLogs[payload.dag_task_id] ?? [];
      const nextLineNo =
        existing.length > 0 ? existing[existing.length - 1].line_no + 1 : 1;
      const nextEntry: OrchestratorTaskLogEntry = {
        line_no: nextLineNo,
        timestamp: timestamp ?? new Date().toISOString(),
        stream: payload.stream ?? "stdout",
        chunk_utf8: payload.chunk_utf8,
        redacted: payload.redacted ?? false,
      };
      const combined = [...existing, nextEntry];
      const trimmed =
        combined.length > MAX_PTY_LOG_ENTRIES
          ? combined.slice(combined.length - MAX_PTY_LOG_ENTRIES)
          : combined;
      return {
        orchestratorLogs: {
          ...state.orchestratorLogs,
          [payload.dag_task_id]: trimmed,
        },
      };
    }),

  applyPtyExit: (payload) =>
    set((state) => ({
      orchestratorExitCodes: {
        ...state.orchestratorExitCodes,
        [payload.dag_task_id]: {
          exitCode: payload.exit_code,
          killedByTimeout: payload.killed_by_timeout,
        },
      },
    })),

  hydrateTaskLogs: (dagTaskId, entries) =>
    set((state) => {
      const existing = state.orchestratorLogs[dagTaskId] ?? [];
      if (existing.length > 0 && entries.length <= existing.length) {
        return state;
      }
      const trimmed =
        entries.length > MAX_PTY_LOG_ENTRIES
          ? entries.slice(entries.length - MAX_PTY_LOG_ENTRIES)
          : entries;
      return {
        orchestratorLogs: {
          ...state.orchestratorLogs,
          [dagTaskId]: trimmed,
        },
      };
    }),

  setActivePipelineId: (activePipelineId) => set({ activePipelineId }),
  setActivePipelineRunId: (activePipelineRunId) => set({ activePipelineRunId }),

  applyPipelineStageUpdate: (payload) =>
    set((state) => {
      const prevHist = state.pipelineStageHistory[payload.pipeline_run_id] ?? [];
      const last = prevHist[prevHist.length - 1];
      const isDuplicate =
        last &&
        last.current_stage === payload.current_stage &&
        last.status === payload.status &&
        last.progress_pct === payload.progress_pct &&
        last.detail === payload.detail;
      const nextHist = isDuplicate ? prevHist : [...prevHist.slice(-49), payload];
      return {
        pipelineStageUpdates: {
          ...state.pipelineStageUpdates,
          [payload.pipeline_run_id]: payload,
        },
        pipelineStageHistory: {
          ...state.pipelineStageHistory,
          [payload.pipeline_run_id]: nextHist,
        },
      };
    }),

  applyHandoffStatus: (payload) =>
    set((state) => ({
      handoffStatusUpdates: {
        ...state.handoffStatusUpdates,
        [payload.session_id]: payload,
      },
    })),

  applyHandoffCapture: (payload) =>
    set((state) => ({
      handoffCaptureUpdates: {
        ...state.handoffCaptureUpdates,
        [payload.session_id]: payload,
      },
    })),
}));
