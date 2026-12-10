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
  WebBridgeChallengePayload,
} from "../types/ws";

export type AuthStatus =
  | "bootstrapping"
  | "ready"
  | "needs_token"
  | "auth_error";

export type SettingsTab =
  | "providers"
  | "proxies"
  | "extension"
  | "openai_gateway"
  | "mcp_hub"
  | "appearance"
  | "profile";
export const ENABLE_PERSONAL_THEMES =
  import.meta.env.VITE_ENABLE_PERSONAL_THEMES !== "false";

export type ThemeVariant = "smoked" | "alabaster" | "apple";
export type ThemeMode = "light" | "dark";
export type WorkspaceMode = "chat" | "code" | "media" | "audio";
export type WorkbenchCodeTab = "files" | "diff" | "terminal";

export interface SavedNodeEntry {
  id: string;
  name: string;
  host: string;
  port: number;
  token: string;
  isLocal: boolean;
  addedAt: string;
}

const THEME_VARIANT_STORAGE_KEY = "omniai_theme_v2_variant";
const THEME_MODE_STORAGE_KEY = "omniai_theme_v2_mode";
const SAVED_NODES_STORAGE_KEY = "omniai_remote_nodes_v1";
const ACTIVE_NODE_STORAGE_KEY = "omniai_active_node_v1";
const CHAT_DRAFTS_STORAGE_KEY = "omniai_chat_drafts_v1";
const CHAT_ORG_STORAGE_KEY = "omniai_chat_org_v1";
const WORKSPACE_MODES_STORAGE_KEY = "omniai_workspace_modes_v1";
const WORKBENCH_WIDTH_STORAGE_KEY = "omniai_workbench_width_v1";

export const NEW_CHAT_DRAFT_KEY = "__new__";
export const DEFAULT_WORKBENCH_WIDTH_PCT = 46;

export interface ChatProjectFolder {
  id: string;
  name: string;
  collapsed?: boolean;
}

export interface DialogOrgMeta {
  customTitle?: string;
  pinned?: boolean;
  projectId?: string | null;
}

interface PersistedChatOrg {
  chatProjects: ChatProjectFolder[];
  dialogOrgById: Record<string, DialogOrgMeta>;
}

function normalizeDialogOrgMeta(meta: DialogOrgMeta): DialogOrgMeta | null {
  const customTitle = meta.customTitle?.trim();
  const pinned = meta.pinned === true;
  const projectId =
    typeof meta.projectId === "string" && meta.projectId.length > 0
      ? meta.projectId
      : null;

  if (!customTitle && !pinned && !projectId) {
    return null;
  }
  const clean: DialogOrgMeta = {};
  if (customTitle) clean.customTitle = customTitle;
  if (pinned) clean.pinned = true;
  if (projectId) clean.projectId = projectId;
  return clean;
}

function readInitialChatOrg(): PersistedChatOrg {
  const empty: PersistedChatOrg = { chatProjects: [], dialogOrgById: {} };
  if (typeof window === "undefined") return empty;
  try {
    const raw = window.localStorage.getItem(CHAT_ORG_STORAGE_KEY);
    if (!raw) return empty;
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return empty;
    }
    const obj = parsed as Record<string, unknown>;
    const chatProjects: ChatProjectFolder[] = [];
    const seenProjectIds = new Set<string>();
    if (Array.isArray(obj.chatProjects)) {
      for (const item of obj.chatProjects) {
        if (!item || typeof item !== "object") continue;
        const cand = item as Record<string, unknown>;
        if (typeof cand.id !== "string" || typeof cand.name !== "string") {
          continue;
        }
        const trimmedName = cand.name.trim();
        if (!cand.id || !trimmedName || seenProjectIds.has(cand.id)) continue;
        seenProjectIds.add(cand.id);
        chatProjects.push({
          id: cand.id,
          name: trimmedName,
          collapsed: cand.collapsed === true,
        });
      }
    }

    const dialogOrgById: Record<string, DialogOrgMeta> = {};
    if (
      obj.dialogOrgById &&
      typeof obj.dialogOrgById === "object" &&
      !Array.isArray(obj.dialogOrgById)
    ) {
      for (const [dialogId, meta] of Object.entries(
        obj.dialogOrgById as Record<string, unknown>,
      )) {
        if (!dialogId || !meta || typeof meta !== "object") continue;
        const cand = meta as Record<string, unknown>;
        const projectId =
          typeof cand.projectId === "string" && seenProjectIds.has(cand.projectId)
            ? cand.projectId
            : null;
        const normalized = normalizeDialogOrgMeta({
          customTitle:
            typeof cand.customTitle === "string" ? cand.customTitle : undefined,
          pinned: cand.pinned === true,
          projectId,
        });
        if (normalized) {
          dialogOrgById[dialogId] = normalized;
        }
      }
    }

    return { chatProjects, dialogOrgById };
  } catch {
    return empty;
  }
}

function persistChatOrg(
  chatProjects: ChatProjectFolder[],
  dialogOrgById: Record<string, DialogOrgMeta>,
): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      CHAT_ORG_STORAGE_KEY,
      JSON.stringify({ chatProjects, dialogOrgById }),
    );
  } catch {
    // Ignore storage quota or restriction errors
  }
}

const initialChatOrg = readInitialChatOrg();

export interface ChatContextChip {
  kind: "skill" | "obsidian" | "file";
  id: string;
  label: string;
  sublabel?: string;
}

export interface ChatDraft {
  text: string;
  chips: ChatContextChip[];
}

function isValidContextChip(value: unknown): value is ChatContextChip {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Record<string, unknown>;
  const validKind =
    candidate.kind === "skill" ||
    candidate.kind === "obsidian" ||
    candidate.kind === "file";
  if (!validKind) return false;
  if (typeof candidate.id !== "string" || typeof candidate.label !== "string") {
    return false;
  }
  if (
    candidate.sublabel !== undefined &&
    typeof candidate.sublabel !== "string"
  ) {
    return false;
  }
  return true;
}

function readInitialChatDrafts(): Record<string, ChatDraft> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(CHAT_DRAFTS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    const clean: Record<string, ChatDraft> = {};
    for (const [key, entry] of Object.entries(
      parsed as Record<string, unknown>,
    )) {
      if (!entry || typeof entry !== "object") continue;
      const candidate = entry as Record<string, unknown>;
      const text = typeof candidate.text === "string" ? candidate.text : "";
      const chips = Array.isArray(candidate.chips)
        ? candidate.chips.filter(isValidContextChip)
        : [];
      if (text.length > 0 || chips.length > 0) {
        clean[key] = { text, chips };
      }
    }
    return clean;
  } catch {
    return {};
  }
}

function persistChatDrafts(drafts: Record<string, ChatDraft>): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      CHAT_DRAFTS_STORAGE_KEY,
      JSON.stringify(drafts),
    );
  } catch {
    // Ignore storage quota or restriction errors
  }
}

export function clampWorkbenchWidthPct(pct: number): number {
  if (!Number.isFinite(pct)) return DEFAULT_WORKBENCH_WIDTH_PCT;
  return Math.min(65, Math.max(30, Math.round(pct)));
}

function isWorkspaceMode(value: unknown): value is WorkspaceMode {
  return (
    value === "chat" ||
    value === "code" ||
    value === "media" ||
    value === "audio"
  );
}

function readInitialWorkspaceModes(): Record<string, WorkspaceMode> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(WORKSPACE_MODES_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return {};
    }
    const clean: Record<string, WorkspaceMode> = {};
    for (const [key, val] of Object.entries(
      parsed as Record<string, unknown>,
    )) {
      if (isWorkspaceMode(val) && val !== "chat") {
        clean[key] = val;
      }
    }
    return clean;
  } catch {
    return {};
  }
}

function persistWorkspaceModes(modes: Record<string, WorkspaceMode>): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      WORKSPACE_MODES_STORAGE_KEY,
      JSON.stringify(modes),
    );
  } catch {
    // Ignore storage quota or restriction errors
  }
}

function readInitialWorkbenchWidthPct(): number {
  if (typeof window === "undefined") return DEFAULT_WORKBENCH_WIDTH_PCT;
  try {
    const raw = window.localStorage.getItem(WORKBENCH_WIDTH_STORAGE_KEY);
    if (!raw) return DEFAULT_WORKBENCH_WIDTH_PCT;
    const parsed = Number(raw);
    return clampWorkbenchWidthPct(parsed);
  } catch {
    return DEFAULT_WORKBENCH_WIDTH_PCT;
  }
}

function persistWorkbenchWidthPct(pct: number): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(WORKBENCH_WIDTH_STORAGE_KEY, String(pct));
  } catch {
    // Ignore storage quota or restriction errors
  }
}

function readInitialThemeVariant(): ThemeVariant {
  if (typeof window === "undefined") return "smoked";
  try {
    const raw = window.localStorage.getItem(THEME_VARIANT_STORAGE_KEY);
    if (raw === "aurora") {
      window.localStorage.setItem(THEME_VARIANT_STORAGE_KEY, "smoked");
      return "smoked";
    }
    if (raw === "smoked" || raw === "alabaster") {
      return raw;
    }
    if (raw === "apple") {
      return ENABLE_PERSONAL_THEMES ? "apple" : "smoked";
    }
  } catch {
    // Ignore storage restriction
  }
  return "smoked";
}

function readInitialThemeMode(): ThemeMode {
  if (typeof window === "undefined") return "light";
  try {
    const raw = window.localStorage.getItem(THEME_MODE_STORAGE_KEY);
    if (raw === "light" || raw === "dark") {
      return raw;
    }
  } catch {
    // Ignore storage restriction
  }
  return "light";
}

export function applyDocumentTheme(
  variant: ThemeVariant,
  mode: ThemeMode,
): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.themeVariant = variant;
  root.dataset.themeMode = mode;
  root.classList.toggle("dark", mode === "dark");
  root.style.colorScheme = mode;
}

const initialThemeVariant = readInitialThemeVariant();
const initialThemeMode = readInitialThemeMode();
applyDocumentTheme(initialThemeVariant, initialThemeMode);

function readInitialSavedNodes(): SavedNodeEntry[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(SAVED_NODES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (n): n is SavedNodeEntry =>
        Boolean(n) &&
        typeof n === "object" &&
        typeof (n as SavedNodeEntry).id === "string" &&
        typeof (n as SavedNodeEntry).host === "string" &&
        typeof (n as SavedNodeEntry).token === "string",
    );
  } catch {
    return [];
  }
}

function persistSavedNodes(nodes: SavedNodeEntry[]): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(SAVED_NODES_STORAGE_KEY, JSON.stringify(nodes));
  } catch {
    // Ignore storage error
  }
}

function readInitialActiveNodeId(): string {
  if (typeof window === "undefined") return "local";
  try {
    return window.localStorage.getItem(ACTIVE_NODE_STORAGE_KEY) || "local";
  } catch {
    return "local";
  }
}

function persistActiveNodeId(nodeId: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(ACTIVE_NODE_STORAGE_KEY, nodeId);
  } catch {
    // Ignore storage error
  }
}
export type MainView =
  | "home"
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
  draftsByDialogId: Record<string, ChatDraft>;
  workspaceModeByDialogId: Record<string, WorkspaceMode>;
  workbenchCollapsedByDialogId: Record<string, boolean>;
  suppressedAutoModeByDialogId: Record<
    string,
    Exclude<WorkspaceMode, "chat">
  >;
  workbenchWidthPct: number;
  codeTab: WorkbenchCodeTab;
  scrollPositionsByDialogId: Record<string, number>;
  chatProjects: ChatProjectFolder[];
  dialogOrgById: Record<string, DialogOrgMeta>;
  selectionMode: "auto" | "explicit";
  selectedProviderId: string | null;
  selectedModelId: string | null;
  costPreference: CostPreference;

  activeStreams: Record<string, ActiveStreamState>;
  streamingByConversation: Record<string, string>;
  lastSystemError: SystemErrorPayload | null;
  webBridgeChallenge: WebBridgeChallengePayload | null;

  settingsOpen: boolean;
  settingsTab: SettingsTab;
  themeVariant: ThemeVariant;
  themeMode: ThemeMode;
  savedNodes: SavedNodeEntry[];
  activeNodeId: string;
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
  setDialogDraft: (dialogKey: string, patch: Partial<ChatDraft>) => void;
  clearDialogDraft: (dialogKey: string) => void;
  setWorkspaceMode: (dialogKey: string, mode: WorkspaceMode) => void;
  autoOpenWorkspaceMode: (
    dialogKey: string,
    mode: Exclude<WorkspaceMode, "chat">,
  ) => void;
  setWorkbenchCollapsed: (dialogKey: string, collapsed: boolean) => void;
  transferWorkspaceState: (fromKey: string, toKey: string) => void;
  clearWorkspaceMode: (dialogKey: string) => void;
  setWorkbenchWidthPct: (pct: number) => void;
  setCodeTab: (tab: WorkbenchCodeTab) => void;
  setDialogScrollTop: (dialogKey: string, scrollTop: number) => void;
  togglePinDialog: (id: string) => void;
  renameDialogLocal: (id: string, title: string) => void;
  createChatProject: (name: string) => string;
  renameChatProject: (id: string, name: string) => void;
  deleteChatProject: (id: string) => void;
  toggleChatProjectCollapsed: (id: string) => void;
  assignDialogToProject: (dialogId: string, projectId: string | null) => void;
  clearDialogOrgMeta: (dialogId: string) => void;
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
  setWebBridgeChallenge: (challenge: WebBridgeChallengePayload | null) => void;
  openSettings: (tab?: SettingsTab) => void;
  closeSettings: () => void;
  setThemeVariant: (variant: ThemeVariant) => void;
  setThemeMode: (mode: ThemeMode) => void;
  toggleThemeMode: () => void;
  addSavedNode: (node: SavedNodeEntry) => void;
  removeSavedNode: (nodeId: string) => void;
  setActiveNodeId: (nodeId: string) => void;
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
    translation_applied: payload.translation_applied ?? false,
    translation_engine: payload.translation_engine ?? null,
    translation_provider: payload.translation_provider ?? null,
    translation_direction: payload.translation_direction ?? null,
    translation_tokens_saved: payload.translation_tokens_saved ?? 0,
    translation_round_trip: payload.translation_round_trip ?? false,
    translation_skipped_reason: payload.translation_skipped_reason ?? null,
    dlp_redacted_count: payload.dlp_redacted_count ?? 0,
    transport_used: payload.transport_used ?? "api",
    arbiter_reason: payload.arbiter_reason ?? null,
  };
}

export const useHubStore = create<HubStoreState>((set) => ({
  session: null,
  authStatus: "bootstrapping",
  authErrorMessage: null,

  wsStatus: "disconnected",
  lastWsSeq: 0,

  activeConversationId: null,
  draftsByDialogId: readInitialChatDrafts(),
  workspaceModeByDialogId: readInitialWorkspaceModes(),
  workbenchCollapsedByDialogId: {},
  suppressedAutoModeByDialogId: {},
  workbenchWidthPct: readInitialWorkbenchWidthPct(),
  codeTab: "files",
  scrollPositionsByDialogId: {},
  chatProjects: initialChatOrg.chatProjects,
  dialogOrgById: initialChatOrg.dialogOrgById,
  selectionMode: "auto",
  selectedProviderId: null,
  selectedModelId: null,
  costPreference: "balanced",

  activeStreams: {},
  streamingByConversation: {},
  lastSystemError: null,
  webBridgeChallenge: null,

  settingsOpen: false,
  settingsTab: "providers",
  themeVariant: initialThemeVariant,
  themeMode: initialThemeMode,
  savedNodes: readInitialSavedNodes(),
  activeNodeId: readInitialActiveNodeId(),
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

  setDialogDraft: (dialogKey, patch) =>
    set((state) => {
      const current = state.draftsByDialogId[dialogKey] ?? {
        text: "",
        chips: [],
      };
      const nextDraft: ChatDraft = {
        text: patch.text !== undefined ? patch.text : current.text,
        chips: patch.chips !== undefined ? patch.chips : current.chips,
      };
      const nextDrafts = { ...state.draftsByDialogId };
      if (nextDraft.text.length === 0 && nextDraft.chips.length === 0) {
        delete nextDrafts[dialogKey];
      } else {
        nextDrafts[dialogKey] = nextDraft;
      }
      persistChatDrafts(nextDrafts);
      return { draftsByDialogId: nextDrafts };
    }),

  clearDialogDraft: (dialogKey) =>
    set((state) => {
      if (!(dialogKey in state.draftsByDialogId)) return state;
      const nextDrafts = { ...state.draftsByDialogId };
      delete nextDrafts[dialogKey];
      persistChatDrafts(nextDrafts);
      return { draftsByDialogId: nextDrafts };
    }),

  setWorkspaceMode: (dialogKey, mode) =>
    set((state) => {
      const current = state.workspaceModeByDialogId[dialogKey] ?? "chat";
      const wasCollapsed = Boolean(
        state.workbenchCollapsedByDialogId[dialogKey],
      );
      const hasSuppressed = dialogKey in state.suppressedAutoModeByDialogId;

      if (current === mode && !wasCollapsed && !hasSuppressed) return state;

      const nextModes = { ...state.workspaceModeByDialogId };
      const nextCollapsed = { ...state.workbenchCollapsedByDialogId };
      const nextSuppressed = { ...state.suppressedAutoModeByDialogId };

      delete nextCollapsed[dialogKey];

      if (mode === "chat") {
        if (current !== "chat") {
          nextSuppressed[dialogKey] = current;
        }
        delete nextModes[dialogKey];
      } else {
        delete nextSuppressed[dialogKey];
        nextModes[dialogKey] = mode;
      }

      persistWorkspaceModes(nextModes);
      return {
        workspaceModeByDialogId: nextModes,
        workbenchCollapsedByDialogId: nextCollapsed,
        suppressedAutoModeByDialogId: nextSuppressed,
      };
    }),

  autoOpenWorkspaceMode: (dialogKey, mode) =>
    set((state) => {
      if (state.suppressedAutoModeByDialogId[dialogKey] === mode) {
        return state;
      }
      const current = state.workspaceModeByDialogId[dialogKey] ?? "chat";
      const isCollapsed = Boolean(state.workbenchCollapsedByDialogId[dialogKey]);
      if (current === mode && !isCollapsed) return state;

      const nextModes = {
        ...state.workspaceModeByDialogId,
        [dialogKey]: mode,
      };
      const nextCollapsed = { ...state.workbenchCollapsedByDialogId };
      const nextSuppressed = { ...state.suppressedAutoModeByDialogId };
      delete nextCollapsed[dialogKey];
      delete nextSuppressed[dialogKey];

      persistWorkspaceModes(nextModes);
      return {
        workspaceModeByDialogId: nextModes,
        workbenchCollapsedByDialogId: nextCollapsed,
        suppressedAutoModeByDialogId: nextSuppressed,
      };
    }),

  setWorkbenchCollapsed: (dialogKey, collapsed) =>
    set((state) => {
      const currentMode = state.workspaceModeByDialogId[dialogKey] ?? "chat";
      const nextCollapsed = { ...state.workbenchCollapsedByDialogId };
      const nextSuppressed = { ...state.suppressedAutoModeByDialogId };

      if (collapsed) {
        nextCollapsed[dialogKey] = true;
        if (currentMode !== "chat") {
          nextSuppressed[dialogKey] = currentMode;
        }
      } else {
        delete nextCollapsed[dialogKey];
        delete nextSuppressed[dialogKey];
      }

      return {
        workbenchCollapsedByDialogId: nextCollapsed,
        suppressedAutoModeByDialogId: nextSuppressed,
      };
    }),

  transferWorkspaceState: (fromKey, toKey) =>
    set((state) => {
      if (fromKey === toKey) return state;
      const mode = state.workspaceModeByDialogId[fromKey];
      const collapsed = state.workbenchCollapsedByDialogId[fromKey];
      const suppressed = state.suppressedAutoModeByDialogId[fromKey];

      const nextModes = { ...state.workspaceModeByDialogId };
      const nextCollapsed = { ...state.workbenchCollapsedByDialogId };
      const nextSuppressed = { ...state.suppressedAutoModeByDialogId };

      delete nextModes[fromKey];
      delete nextCollapsed[fromKey];
      delete nextSuppressed[fromKey];

      if (mode && mode !== "chat") nextModes[toKey] = mode;
      if (collapsed) nextCollapsed[toKey] = true;
      if (suppressed) nextSuppressed[toKey] = suppressed;

      persistWorkspaceModes(nextModes);
      return {
        workspaceModeByDialogId: nextModes,
        workbenchCollapsedByDialogId: nextCollapsed,
        suppressedAutoModeByDialogId: nextSuppressed,
      };
    }),

  clearWorkspaceMode: (dialogKey) =>
    set((state) => {
      const hasMode = dialogKey in state.workspaceModeByDialogId;
      const hasCollapsed = dialogKey in state.workbenchCollapsedByDialogId;
      const hasSuppressed = dialogKey in state.suppressedAutoModeByDialogId;
      if (!hasMode && !hasCollapsed && !hasSuppressed) return state;

      const nextModes = { ...state.workspaceModeByDialogId };
      const nextCollapsed = { ...state.workbenchCollapsedByDialogId };
      const nextSuppressed = { ...state.suppressedAutoModeByDialogId };
      delete nextModes[dialogKey];
      delete nextCollapsed[dialogKey];
      delete nextSuppressed[dialogKey];

      persistWorkspaceModes(nextModes);
      return {
        workspaceModeByDialogId: nextModes,
        workbenchCollapsedByDialogId: nextCollapsed,
        suppressedAutoModeByDialogId: nextSuppressed,
      };
    }),

  setWorkbenchWidthPct: (pct) =>
    set((state) => {
      const clamped = clampWorkbenchWidthPct(pct);
      if (state.workbenchWidthPct === clamped) return state;
      persistWorkbenchWidthPct(clamped);
      return { workbenchWidthPct: clamped };
    }),

  setCodeTab: (codeTab) => set({ codeTab }),

  setDialogScrollTop: (dialogKey, scrollTop) =>
    set((state) => {
      if (state.scrollPositionsByDialogId[dialogKey] === scrollTop) {
        return state;
      }
      return {
        scrollPositionsByDialogId: {
          ...state.scrollPositionsByDialogId,
          [dialogKey]: scrollTop,
        },
      };
    }),

  togglePinDialog: (id) =>
    set((state) => {
      const current = state.dialogOrgById[id] ?? {};
      const nextOrg = { ...state.dialogOrgById };
      const updated = normalizeDialogOrgMeta({
        ...current,
        pinned: !current.pinned,
      });
      if (updated) {
        nextOrg[id] = updated;
      } else {
        delete nextOrg[id];
      }
      persistChatOrg(state.chatProjects, nextOrg);
      return { dialogOrgById: nextOrg };
    }),

  renameDialogLocal: (id, title) =>
    set((state) => {
      const current = state.dialogOrgById[id] ?? {};
      const nextOrg = { ...state.dialogOrgById };
      const updated = normalizeDialogOrgMeta({
        ...current,
        customTitle: title,
      });
      if (updated) {
        nextOrg[id] = updated;
      } else {
        delete nextOrg[id];
      }
      persistChatOrg(state.chatProjects, nextOrg);
      return { dialogOrgById: nextOrg };
    }),

  createChatProject: (name) => {
    const trimmed = name.trim();
    if (!trimmed) return "";
    const newId = `cproj_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
    set((state) => {
      const nextProjects: ChatProjectFolder[] = [
        ...state.chatProjects,
        { id: newId, name: trimmed, collapsed: false },
      ];
      persistChatOrg(nextProjects, state.dialogOrgById);
      return { chatProjects: nextProjects };
    });
    return newId;
  },

  renameChatProject: (id, name) =>
    set((state) => {
      const trimmed = name.trim();
      if (!trimmed) return state;
      const nextProjects = state.chatProjects.map((p) =>
        p.id === id ? { ...p, name: trimmed } : p,
      );
      persistChatOrg(nextProjects, state.dialogOrgById);
      return { chatProjects: nextProjects };
    }),

  deleteChatProject: (id) =>
    set((state) => {
      const nextProjects = state.chatProjects.filter((p) => p.id !== id);
      const nextOrg: Record<string, DialogOrgMeta> = {};
      for (const [dialogId, meta] of Object.entries(state.dialogOrgById)) {
        const normalized = normalizeDialogOrgMeta({
          ...meta,
          projectId: meta.projectId === id ? null : meta.projectId,
        });
        if (normalized) {
          nextOrg[dialogId] = normalized;
        }
      }
      persistChatOrg(nextProjects, nextOrg);
      return { chatProjects: nextProjects, dialogOrgById: nextOrg };
    }),

  toggleChatProjectCollapsed: (id) =>
    set((state) => {
      const nextProjects = state.chatProjects.map((p) =>
        p.id === id ? { ...p, collapsed: !p.collapsed } : p,
      );
      persistChatOrg(nextProjects, state.dialogOrgById);
      return { chatProjects: nextProjects };
    }),

  assignDialogToProject: (dialogId, projectId) =>
    set((state) => {
      const current = state.dialogOrgById[dialogId] ?? {};
      const nextOrg = { ...state.dialogOrgById };
      const validProjectId =
        projectId && state.chatProjects.some((p) => p.id === projectId)
          ? projectId
          : null;
      const updated = normalizeDialogOrgMeta({
        ...current,
        projectId: validProjectId,
      });
      if (updated) {
        nextOrg[dialogId] = updated;
      } else {
        delete nextOrg[dialogId];
      }
      persistChatOrg(state.chatProjects, nextOrg);
      return { dialogOrgById: nextOrg };
    }),

  clearDialogOrgMeta: (dialogId) =>
    set((state) => {
      if (!(dialogId in state.dialogOrgById)) return state;
      const nextOrg = { ...state.dialogOrgById };
      delete nextOrg[dialogId];
      persistChatOrg(state.chatProjects, nextOrg);
      return { dialogOrgById: nextOrg };
    }),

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
            content: payload.final_content ?? existing?.content ?? "",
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
  setWebBridgeChallenge: (webBridgeChallenge) => set({ webBridgeChallenge }),

  openSettings: (tab = "providers") =>
    set({ settingsOpen: true, settingsTab: tab }),

  closeSettings: () => set({ settingsOpen: false }),
  setThemeVariant: (themeVariant) =>
    set((state) => {
      const resolved: ThemeVariant =
        themeVariant === "apple" && !ENABLE_PERSONAL_THEMES
          ? "smoked"
          : themeVariant;
      try {
        window.localStorage.setItem(THEME_VARIANT_STORAGE_KEY, resolved);
      } catch {
        // Ignore storage error
      }
      applyDocumentTheme(resolved, state.themeMode);
      return { themeVariant: resolved };
    }),
  setThemeMode: (themeMode) =>
    set((state) => {
      try {
        window.localStorage.setItem(THEME_MODE_STORAGE_KEY, themeMode);
      } catch {
        // Ignore storage error
      }
      applyDocumentTheme(state.themeVariant, themeMode);
      return { themeMode };
    }),
  toggleThemeMode: () =>
    set((state) => {
      const nextMode: ThemeMode = state.themeMode === "light" ? "dark" : "light";
      try {
        window.localStorage.setItem(THEME_MODE_STORAGE_KEY, nextMode);
      } catch {
        // Ignore storage error
      }
      applyDocumentTheme(state.themeVariant, nextMode);
      return { themeMode: nextMode };
    }),
  addSavedNode: (node) =>
    set((state) => {
      const next = [
        ...state.savedNodes.filter((n) => n.id !== node.id),
        node,
      ];
      persistSavedNodes(next);
      return { savedNodes: next };
    }),
  removeSavedNode: (nodeId) =>
    set((state) => {
      const next = state.savedNodes.filter((n) => n.id !== nodeId);
      persistSavedNodes(next);
      const nextActive =
        state.activeNodeId === nodeId ? "local" : state.activeNodeId;
      persistActiveNodeId(nextActive);
      return { savedNodes: next, activeNodeId: nextActive };
    }),
  setActiveNodeId: (nodeId) =>
    set(() => {
      persistActiveNodeId(nodeId);
      return { activeNodeId: nodeId };
    }),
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
