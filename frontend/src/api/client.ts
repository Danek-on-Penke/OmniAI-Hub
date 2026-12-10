/** Typed REST gateway client with Vite dev-session bootstrapping and manual token fallback. */

import type {
  ApprovalRequestItem,
  ApprovalResolveRequest,
  ApprovalStatus,
  Artifact,
  ArtifactSaveToObsidianRequest,
  ArtifactSaveToObsidianResponse,
  ArtifactType,
  AuditChainVerifyResult,
  AuditLogEntry,
  AuditSeverity,
  CatalogListResponse,
  CatalogSyncResponse,
  ChatCompletionAcceptedResponse,
  ChatPromptRequest,
  ConversationDetail,
  ConversationSummary,
  CostPreference,
  CustomProviderIngestRequest,
  CustomProviderIngestResponse,
  DevSessionBridgeResponse,
  DeviceClaimResponse,
  DevicePairCodeResponse,
  DiscoveredModelItem,
  DiscoveredModelTier,
  ErrorResponse,
  EscalateRequest,
  GatewayKeyCreatedResponse,
  GatewayKeyCreateRequest,
  GatewayKeyInfo,
  GatewayKeyListResponse,
  GeoCheckResult,
  HandoffClientInfo,
  HandoffSession,
  HandoffSessionStatus,
  HealthResponse,
  LlmOpsAnalytics,
  LocalMcpServerInfo,
  McpServerCreateRequest,
  McpServerStatus,
  McpServerUpdateRequest,
  McpToolCallRequest,
  McpToolCallResult,
  McpToolInfo,
  McpToolPatchRequest,
  McpToolsCallDirectRequest,
  MediaStatusResponse,
  MediaTranscribeEngine,
  MediaTranscribeResponse,
  MegapromptPrepareRequest,
  MegapromptPrepareResponse,
  ObsidianConfigRequest,
  ObsidianGraphResponse,
  ObsidianNoteDetail,
  ObsidianNoteSaveRequest,
  ObsidianNoteSaveResponse,
  ObsidianNoteSummary,
  ObsidianReindexResponse,
  ObsidianSearchRequest,
  ObsidianSearchResponse,
  ObsidianStatus,
  OrchestratorApproveRequest,
  OrchestratorMergeRequest,
  OrchestratorPlanUpdateRequest,
  OrchestratorRollbackRequest,
  OrchestratorRun,
  OrchestratorRunCreateRequest,
  OrchestratorTaskLogsResponse,
  PairedDeviceInfo,
  PairingStartResponse,
  PingResult,
  PipelineManifest,
  PipelineRun,
  PipelineRunRequest,
  PipelineRunStatus,
  Project,
  ProjectAgentsMdResponse,
  ProjectCreateRequest,
  ProjectFileContentResponse,
  ProjectFileEntry,
  ProjectFileMutationResponse,
  ProjectFileWriteRequest,
  ProjectMkdirRequest,
  ProviderKeysStatusResponse,
  ProviderLimitProfile,
  ProviderLimitProfileUpdate,
  ProviderStatus,
  ProxyProfileStatus,
  QuotaBucketStatus,
  QuotaCalibrateRequest,
  QuotasAnalyticsResponse,
  SkillCreateRequest,
  SkillDetail,
  SkillHeader,
  SkillReferenceResponse,
  SkillTemplateResponse,
  StopGenerationResponse,
  SystemPreferencesResponse,
  SystemPreferencesUpdateRequest,
  TokensSummaryResponse,
  TranslatorStatusResponse,
  TranslatorUpdateRequest,
  TriagePreviewResponse,
  UserProfileResponse,
  UserProfileUpdateRequest,
  WebAdapterOpenTabResponse,
  WebAdapterPatchRequest,
  WebAdapterStatus,
  WebAdapterTestResponse,
  WebAdapterUpsertRequest,
  WebBridgePlaywrightTransportStatus,
  WebBridgeSettingsUpdateRequest,
  WebBridgeStatusResponse,
} from "../types/api";

export interface SessionCredentials {
  host: string;
  port: number;
  token: string;
  httpBaseUrl: string;
  wsUrl: string;
  source: "vite_dev" | "manual";
}

const SESSION_STORAGE_KEY = "omniai_manual_session_v1";

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly details: Record<string, unknown> | null;

  constructor(
    status: number,
    errorCode: string,
    message: string,
    details: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.details = details;
  }
}

export function buildSessionCredentials(
  host: string,
  port: number,
  token: string,
  source: "vite_dev" | "manual",
): SessionCredentials {
  const cleanHost = host.trim() || "127.0.0.1";
  return {
    host: cleanHost,
    port,
    token: token.trim(),
    httpBaseUrl: `http://${cleanHost}:${port}/api/v1`,
    wsUrl: `ws://${cleanHost}:${port}/api/v1/ws`,
    source,
  };
}

export function loadManualSession(): SessionCredentials | null {
  try {
    const raw = sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<SessionCredentials>;
    if (!parsed.host || !parsed.port || !parsed.token) return null;
    return buildSessionCredentials(parsed.host, parsed.port, parsed.token, "manual");
  } catch {
    return null;
  }
}

export function saveManualSession(creds: SessionCredentials): void {
  sessionStorage.setItem(
    SESSION_STORAGE_KEY,
    JSON.stringify({ host: creds.host, port: creds.port, token: creds.token }),
  );
}

export function clearManualSession(): void {
  sessionStorage.removeItem(SESSION_STORAGE_KEY);
}

export async function claimDevicePairing(params: {
  host: string;
  port: number;
  pairingCode: string;
  deviceName: string;
}): Promise<DeviceClaimResponse> {
  const cleanHost = params.host.trim() || "127.0.0.1";
  const baseUrl = `http://${cleanHost}:${params.port}/api/v1`;
  const resp = await fetch(`${baseUrl}/auth/devices/claim`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      pairing_code: params.pairingCode.trim(),
      device_name: params.deviceName.trim() || "Ноутбук",
    }),
  });
  if (!resp.ok) {
    let errMsg = `${resp.status} ${resp.statusText}`;
    let errCode = `HTTP_${resp.status}`;
    try {
      const parsed = (await resp.json()) as Partial<ErrorResponse>;
      if (parsed?.message) errMsg = parsed.message;
      if (parsed?.error_code) errCode = parsed.error_code;
    } catch {
      // ignore non-JSON
    }
    throw new ApiError(resp.status, errCode, errMsg);
  }
  return (await resp.json()) as DeviceClaimResponse;
}

export async function fetchViteDevSession(): Promise<SessionCredentials | null> {
  if (!import.meta.env.DEV) {
    return null;
  }
  try {
    const resp = await fetch("/__omniai_dev_session", { cache: "no-store" });
    if (!resp.ok) return null;
    const data = (await resp.json()) as DevSessionBridgeResponse;
    if (!data.available || !data.token) {
      return null;
    }
    return buildSessionCredentials(
      data.host ?? "127.0.0.1",
      data.port ?? 18470,
      data.token,
      "vite_dev",
    );
  } catch {
    return null;
  }
}

export class HubApiClient {
  private readonly baseUrl: string;
  private readonly token: string;

  constructor(creds: SessionCredentials) {
    this.baseUrl = creds.httpBaseUrl.replace(/\/+$/, "");
    this.token = creds.token;
  }

  private async toApiError(response: Response): Promise<ApiError> {
    let parsedError: ErrorResponse | null = null;
    try {
      const raw = (await response.json()) as Partial<ErrorResponse>;
      if (raw && typeof raw.message === "string") {
        parsedError = {
          error_code: raw.error_code ?? `HTTP_${response.status}`,
          message: raw.message,
          details: raw.details ?? null,
        };
      }
    } catch {
      // Fallback when server returned non-JSON body
    }
    return new ApiError(
      response.status,
      parsedError?.error_code ?? `HTTP_${response.status}`,
      parsedError?.message ?? `${response.status} ${response.statusText}`,
      parsedError?.details ?? null,
    );
  }

  private async request<T>(
    path: string,
    init: RequestInit = {},
    authenticated = true,
  ): Promise<T> {
    const headers = new Headers(init.headers);
    if (authenticated) {
      headers.set("Authorization", `Bearer ${this.token}`);
    }
    if (
      init.body !== undefined &&
      !(init.body instanceof FormData) &&
      !headers.has("Content-Type")
    ) {
      headers.set("Content-Type", "application/json");
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers,
    });

    if (!response.ok) {
      throw await this.toApiError(response);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return (await response.json()) as T;
  }

  getHealth(): Promise<HealthResponse> {
    return this.request<HealthResponse>("/health", {}, false);
  }

  listConversations(): Promise<ConversationSummary[]> {
    return this.request<ConversationSummary[]>("/conversations");
  }

  createConversation(body?: {
    title?: string;
    cost_preference?: CostPreference;
  }): Promise<ConversationSummary> {
    return this.request<ConversationSummary>("/conversations", {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    });
  }

  getConversation(conversationId: string): Promise<ConversationDetail> {
    return this.request<ConversationDetail>(
      `/conversations/${encodeURIComponent(conversationId)}`,
    );
  }

  updateConversation(
    conversationId: string,
    body: { title?: string; cost_preference?: CostPreference },
  ): Promise<ConversationSummary> {
    return this.request<ConversationSummary>(
      `/conversations/${encodeURIComponent(conversationId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    );
  }

  deleteConversation(conversationId: string): Promise<void> {
    return this.request<void>(
      `/conversations/${encodeURIComponent(conversationId)}`,
      { method: "DELETE" },
    );
  }

  previewTriage(body: ChatPromptRequest): Promise<TriagePreviewResponse> {
    return this.request<TriagePreviewResponse>("/chat/triage", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  prepareMegaprompt(
    body: MegapromptPrepareRequest,
  ): Promise<MegapromptPrepareResponse> {
    return this.request<MegapromptPrepareResponse>("/chat/megaprompt/prepare", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  sendChatCompletion(
    body: ChatPromptRequest,
  ): Promise<ChatCompletionAcceptedResponse> {
    return this.request<ChatCompletionAcceptedResponse>("/chat/completions", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  stopChatCompletion(messageId: string): Promise<StopGenerationResponse> {
    return this.request<StopGenerationResponse>(
      `/chat/completions/${encodeURIComponent(messageId)}/stop`,
      { method: "POST" },
    );
  }

  escalateChat(body: EscalateRequest): Promise<ChatCompletionAcceptedResponse> {
    return this.request<ChatCompletionAcceptedResponse>("/chat/escalate", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  listProviders(): Promise<ProviderStatus[]> {
    return this.request<ProviderStatus[]>("/providers");
  }

  getProvidersCatalog(options?: {
    only_free?: boolean;
    provider_id?: string;
    tier?: DiscoveredModelTier;
    search?: string;
    min_context?: number;
    enabled_only?: boolean;
    limit?: number;
    offset?: number;
  }): Promise<CatalogListResponse> {
    const params = new URLSearchParams();
    if (options?.only_free) params.set("only_free", "true");
    if (options?.provider_id) params.set("provider_id", options.provider_id);
    if (options?.tier) params.set("tier", options.tier);
    if (options?.search) params.set("search", options.search);
    if (options?.min_context !== undefined) {
      params.set("min_context", String(options.min_context));
    }
    if (options?.enabled_only) params.set("enabled_only", "true");
    if (options?.limit !== undefined) params.set("limit", String(options.limit));
    if (options?.offset !== undefined) {
      params.set("offset", String(options.offset));
    }
    const qs = params.toString();
    return this.request<CatalogListResponse>(
      `/providers/catalog${qs ? `?${qs}` : ""}`,
    );
  }

  syncProvidersCatalog(providerId?: string): Promise<CatalogSyncResponse> {
    return this.request<CatalogSyncResponse>("/providers/catalog/sync", {
      method: "POST",
      body: JSON.stringify(providerId ? { provider_id: providerId } : {}),
    });
  }

  toggleCatalogModel(
    modelId: string,
    enabled: boolean,
  ): Promise<DiscoveredModelItem> {
    return this.request<DiscoveredModelItem>("/providers/catalog/models", {
      method: "PATCH",
      body: JSON.stringify({ model_id: modelId, enabled }),
    });
  }

  ingestCustomProvider(
    body: CustomProviderIngestRequest,
  ): Promise<CustomProviderIngestResponse> {
    return this.request<CustomProviderIngestResponse>(
      "/providers/custom/ingest",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  putProviderKeys(
    providerId: string,
    apiKeys: string[],
    append = true,
  ): Promise<ProviderKeysStatusResponse> {
    return this.request<ProviderKeysStatusResponse>(
      `/providers/${encodeURIComponent(providerId)}/keys`,
      {
        method: "PUT",
        body: JSON.stringify({ api_keys: apiKeys, append }),
      },
    );
  }

  deleteProviderKeySlot(
    providerId: string,
    keySlot: string,
  ): Promise<ProviderKeysStatusResponse> {
    return this.request<ProviderKeysStatusResponse>(
      `/providers/${encodeURIComponent(providerId)}/keys/${encodeURIComponent(keySlot)}`,
      { method: "DELETE" },
    );
  }

  patchProvider(providerId: string, enabled: boolean): Promise<ProviderStatus> {
    return this.request<ProviderStatus>(
      `/providers/${encodeURIComponent(providerId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      },
    );
  }

  putProviderSecret(providerId: string, secretValue: string): Promise<void> {
    return this.request<void>(
      `/providers/${encodeURIComponent(providerId)}/secret`,
      {
        method: "PUT",
        body: JSON.stringify({ secret_value: secretValue }),
      },
    );
  }

  deleteProviderSecret(providerId: string): Promise<void> {
    return this.request<void>(
      `/providers/${encodeURIComponent(providerId)}/secret`,
      { method: "DELETE" },
    );
  }

  pingProvider(providerId: string): Promise<PingResult> {
    return this.request<PingResult>(
      `/providers/${encodeURIComponent(providerId)}/ping`,
      { method: "POST" },
    );
  }

  resetProviderCircuit(providerId: string): Promise<ProviderStatus> {
    return this.request<ProviderStatus>(
      `/providers/${encodeURIComponent(providerId)}/circuit/reset`,
      { method: "POST" },
    );
  }

  calibrateProviderQuota(
    providerId: string,
    body: QuotaCalibrateRequest,
  ): Promise<QuotaBucketStatus> {
    return this.request<QuotaBucketStatus>(
      `/providers/${encodeURIComponent(providerId)}/quota/calibrate`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  updateProviderLimits(
    providerId: string,
    body: ProviderLimitProfileUpdate,
  ): Promise<ProviderLimitProfile> {
    return this.request<ProviderLimitProfile>(
      `/providers/${encodeURIComponent(providerId)}/limits`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    );
  }

  listProxies(): Promise<ProxyProfileStatus[]> {
    return this.request<ProxyProfileStatus[]>("/proxies");
  }

  checkProxiesGeo(proxyProfileId?: string): Promise<GeoCheckResult[]> {
    return this.request<GeoCheckResult[]>("/proxies/check-geo", {
      method: "POST",
      body: JSON.stringify(
        proxyProfileId ? { proxy_profile_id: proxyProfileId } : {},
      ),
    });
  }

  getLlmOpsAnalytics(): Promise<LlmOpsAnalytics> {
    return this.request<LlmOpsAnalytics>("/analytics/llmops");
  }

  getTokensSummary(): Promise<TokensSummaryResponse> {
    return this.request<TokensSummaryResponse>("/analytics/tokens/summary");
  }

  getQuotasAnalytics(): Promise<QuotasAnalyticsResponse> {
    return this.request<QuotasAnalyticsResponse>("/analytics/quotas");
  }

  listAuditLogs(options?: {
    severity?: AuditSeverity;
    limit?: number;
  }): Promise<AuditLogEntry[]> {
    const params = new URLSearchParams();
    if (options?.severity) params.set("severity", options.severity);
    if (options?.limit !== undefined) {
      params.set("limit", String(options.limit));
    }
    const qs = params.toString();
    return this.request<AuditLogEntry[]>(`/audit${qs ? `?${qs}` : ""}`);
  }

  verifyAuditChain(): Promise<AuditChainVerifyResult> {
    return this.request<AuditChainVerifyResult>("/audit/verify-chain");
  }

  // Projects
  listProjects(): Promise<Project[]> {
    return this.request<Project[]>("/projects");
  }

  createProject(body: ProjectCreateRequest): Promise<Project> {
    return this.request<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  activateProject(projectId: string): Promise<Project> {
    return this.request<Project>(
      `/projects/${encodeURIComponent(projectId)}/activate`,
      { method: "POST" },
    );
  }

  getProjectAgentsMd(projectId: string): Promise<ProjectAgentsMdResponse> {
    return this.request<ProjectAgentsMdResponse>(
      `/projects/${encodeURIComponent(projectId)}/agents-md`,
    );
  }

  listProjectFiles(
    projectId: string,
    q?: string,
    limit = 50,
    includeDirs = false,
  ): Promise<ProjectFileEntry[]> {
    const params = new URLSearchParams();
    if (q && q.trim()) params.set("q", q.trim());
    params.set("limit", String(limit));
    if (includeDirs) params.set("include_dirs", "true");
    return this.request<ProjectFileEntry[]>(
      `/projects/${encodeURIComponent(projectId)}/files?${params.toString()}`,
    );
  }

  readProjectFile(
    projectId: string,
    relPath: string,
  ): Promise<ProjectFileContentResponse> {
    const params = new URLSearchParams({ path: relPath });
    return this.request<ProjectFileContentResponse>(
      `/projects/${encodeURIComponent(projectId)}/file?${params.toString()}`,
    );
  }

  writeProjectFile(
    projectId: string,
    body: ProjectFileWriteRequest,
  ): Promise<ProjectFileMutationResponse> {
    return this.request<ProjectFileMutationResponse>(
      `/projects/${encodeURIComponent(projectId)}/file`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    );
  }

  createProjectDirectory(
    projectId: string,
    body: ProjectMkdirRequest,
  ): Promise<ProjectFileMutationResponse> {
    return this.request<ProjectFileMutationResponse>(
      `/projects/${encodeURIComponent(projectId)}/mkdir`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  deleteProjectFile(
    projectId: string,
    relPath: string,
  ): Promise<ProjectFileMutationResponse> {
    const params = new URLSearchParams({ path: relPath });
    return this.request<ProjectFileMutationResponse>(
      `/projects/${encodeURIComponent(projectId)}/file?${params.toString()}`,
      {
        method: "DELETE",
      },
    );
  }

  getProjectTerminalWsUrl(
    projectId: string,
    cols = 100,
    rows = 28,
  ): string {
    const wsBase = this.baseUrl.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:");
    const params = new URLSearchParams({
      token: this.token,
      cols: String(cols),
      rows: String(rows),
    });
    return `${wsBase}/projects/${encodeURIComponent(projectId)}/terminal/ws?${params.toString()}`;
  }

  // Obsidian Memory
  getObsidianStatus(): Promise<ObsidianStatus> {
    return this.request<ObsidianStatus>("/memory/obsidian/status");
  }

  updateObsidianConfig(body: ObsidianConfigRequest): Promise<ObsidianStatus> {
    return this.request<ObsidianStatus>("/memory/obsidian/config", {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  reindexObsidian(full = false): Promise<ObsidianReindexResponse> {
    return this.request<ObsidianReindexResponse>("/memory/obsidian/reindex", {
      method: "POST",
      body: JSON.stringify({ full }),
    });
  }

  searchObsidian(body: ObsidianSearchRequest): Promise<ObsidianSearchResponse> {
    return this.request<ObsidianSearchResponse>("/memory/obsidian/search", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  listObsidianNotes(q?: string, limit = 30): Promise<ObsidianNoteSummary[]> {
    const params = new URLSearchParams();
    if (q && q.trim()) params.set("q", q.trim());
    params.set("limit", String(limit));
    return this.request<ObsidianNoteSummary[]>(
      `/memory/obsidian/notes?${params.toString()}`,
    );
  }

  readObsidianNote(
    relPath: string,
    section?: string,
  ): Promise<ObsidianNoteDetail> {
    const params = new URLSearchParams({ rel_path: relPath });
    if (section && section.trim()) params.set("section", section.trim());
    return this.request<ObsidianNoteDetail>(
      `/memory/obsidian/note?${params.toString()}`,
    );
  }

  saveObsidianNote(
    path: string,
    content: string,
  ): Promise<ObsidianNoteSaveResponse> {
    const body: ObsidianNoteSaveRequest = { path, content };
    return this.request<ObsidianNoteSaveResponse>("/memory/obsidian/note", {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  getObsidianGraph(maxNodes = 250): Promise<ObsidianGraphResponse> {
    const params = new URLSearchParams({ max_nodes: String(maxNodes) });
    return this.request<ObsidianGraphResponse>(
      `/memory/obsidian/graph?${params.toString()}`,
    );
  }

  // Skills
  listSkills(): Promise<SkillHeader[]> {
    return this.request<SkillHeader[]>("/skills");
  }

  getSkillTemplate(): Promise<SkillTemplateResponse> {
    return this.request<SkillTemplateResponse>("/skills/template");
  }

  createSkill(body: SkillCreateRequest): Promise<SkillDetail> {
    return this.request<SkillDetail>("/skills", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  getSkill(skillName: string): Promise<SkillDetail> {
    return this.request<SkillDetail>(`/skills/${encodeURIComponent(skillName)}`);
  }

  putSkill(skillName: string, markdownContent: string): Promise<SkillDetail> {
    return this.request<SkillDetail>(
      `/skills/${encodeURIComponent(skillName)}`,
      {
        method: "PUT",
        body: JSON.stringify({ markdown_content: markdownContent }),
      },
    );
  }

  readSkillReference(
    skillName: string,
    relPath: string,
  ): Promise<SkillReferenceResponse> {
    const params = new URLSearchParams({ path: relPath });
    return this.request<SkillReferenceResponse>(
      `/skills/${encodeURIComponent(skillName)}/reference?${params.toString()}`,
    );
  }

  // MCP
  getLocalMcpInfo(): Promise<LocalMcpServerInfo> {
    return this.request<LocalMcpServerInfo>("/mcp/local");
  }

  listMcpServers(): Promise<McpServerStatus[]> {
    return this.request<McpServerStatus[]>("/mcp/servers");
  }

  registerMcpServer(body: McpServerCreateRequest): Promise<McpServerStatus> {
    return this.request<McpServerStatus>("/mcp/servers", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  updateMcpServer(
    serverId: string,
    body: McpServerUpdateRequest,
  ): Promise<McpServerStatus> {
    return this.request<McpServerStatus>(
      `/mcp/servers/${encodeURIComponent(serverId)}`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    );
  }

  deleteMcpServer(serverId: string): Promise<void> {
    return this.request<void>(`/mcp/servers/${encodeURIComponent(serverId)}`, {
      method: "DELETE",
    });
  }

  syncMcpServer(serverId: string): Promise<McpServerStatus> {
    return this.request<McpServerStatus>(
      `/mcp/servers/${encodeURIComponent(serverId)}/sync`,
      { method: "POST" },
    );
  }

  reconnectMcpServer(serverId: string): Promise<McpServerStatus> {
    return this.request<McpServerStatus>(
      `/mcp/servers/${encodeURIComponent(serverId)}/reconnect`,
      { method: "POST" },
    );
  }

  listMcpServerTools(serverId: string): Promise<McpToolInfo[]> {
    return this.request<McpToolInfo[]>(
      `/mcp/servers/${encodeURIComponent(serverId)}/tools`,
    );
  }

  listAllMcpTools(options?: {
    server_id?: string;
    enabled_only?: boolean;
  }): Promise<McpToolInfo[]> {
    const params = new URLSearchParams();
    if (options?.server_id) params.set("server_id", options.server_id);
    if (options?.enabled_only) params.set("enabled_only", "true");
    const qs = params.toString();
    return this.request<McpToolInfo[]>(`/mcp/tools${qs ? `?${qs}` : ""}`);
  }

  patchMcpTool(
    toolId: string,
    body: McpToolPatchRequest,
  ): Promise<McpToolInfo> {
    return this.request<McpToolInfo>(
      `/mcp/tools/${encodeURIComponent(toolId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    );
  }

  callMcpToolDirect(
    body: McpToolsCallDirectRequest,
  ): Promise<McpToolCallResult> {
    return this.request<McpToolCallResult>("/mcp/tools/call", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  callMcpServerTool(
    serverId: string,
    body: McpToolCallRequest,
  ): Promise<McpToolCallResult> {
    return this.request<McpToolCallResult>(
      `/mcp/servers/${encodeURIComponent(serverId)}/call`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  // Approvals
  listApprovals(statusFilter?: ApprovalStatus): Promise<ApprovalRequestItem[]> {
    const query = statusFilter
      ? `?status=${encodeURIComponent(statusFilter)}`
      : "";
    return this.request<ApprovalRequestItem[]>(`/approvals${query}`);
  }

  resolveApproval(
    approvalId: string,
    body: ApprovalResolveRequest,
  ): Promise<ApprovalRequestItem> {
    return this.request<ApprovalRequestItem>(
      `/approvals/${encodeURIComponent(approvalId)}/resolve`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  // Stage 4: Multi-agent Orchestrator
  listOrchestratorRuns(projectId?: string): Promise<OrchestratorRun[]> {
    const query = projectId
      ? `?project_id=${encodeURIComponent(projectId)}`
      : "";
    return this.request<OrchestratorRun[]>(`/orchestrator/runs${query}`);
  }

  createOrchestratorRun(
    body: OrchestratorRunCreateRequest,
  ): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>("/orchestrator/runs", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  getOrchestratorRun(runId: string): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}`,
    );
  }

  updateOrchestratorPlan(
    runId: string,
    body: OrchestratorPlanUpdateRequest,
  ): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/plan`,
      {
        method: "PUT",
        body: JSON.stringify(body),
      },
    );
  }

  approveOrchestratorRun(
    runId: string,
    body: OrchestratorApproveRequest = {},
  ): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/approve`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  getOrchestratorTaskLogs(
    runId: string,
    taskId: string,
    offset = 0,
    limit = 500,
  ): Promise<OrchestratorTaskLogsResponse> {
    const params = new URLSearchParams({
      offset: String(offset),
      limit: String(limit),
    });
    return this.request<OrchestratorTaskLogsResponse>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/tasks/${encodeURIComponent(taskId)}/logs?${params.toString()}`,
    );
  }

  mergeOrchestratorRun(
    runId: string,
    body: OrchestratorMergeRequest = {},
  ): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/merge`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  rollbackOrchestratorRun(
    runId: string,
    body: OrchestratorRollbackRequest = {},
  ): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/rollback`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  cleanupOrchestratorRun(runId: string): Promise<OrchestratorRun> {
    return this.request<OrchestratorRun>(
      `/orchestrator/runs/${encodeURIComponent(runId)}/cleanup`,
      {
        method: "POST",
      },
    );
  }

  startExtensionPairing(): Promise<PairingStartResponse> {
    return this.request<PairingStartResponse>("/auth/pairing/start", {
      method: "POST",
    });
  }

  listHandoffClients(): Promise<HandoffClientInfo[]> {
    return this.request<HandoffClientInfo[]>("/handoff/clients");
  }

  revokeHandoffClient(clientId: string): Promise<void> {
    return this.request<void>(
      `/handoff/clients/${encodeURIComponent(clientId)}`,
      {
        method: "DELETE",
      },
    );
  }

  listPipelines(): Promise<PipelineManifest[]> {
    return this.request<PipelineManifest[]>("/pipelines");
  }

  runPipeline(
    pipelineId: string,
    body: PipelineRunRequest,
  ): Promise<PipelineRun> {
    return this.request<PipelineRun>(
      `/pipelines/${encodeURIComponent(pipelineId)}/run`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  listPipelineRuns(params?: {
    pipeline_id?: string;
    project_id?: string;
    status?: PipelineRunStatus;
    limit?: number;
  }): Promise<PipelineRun[]> {
    const qs = new URLSearchParams();
    if (params?.pipeline_id) qs.set("pipeline_id", params.pipeline_id);
    if (params?.project_id) qs.set("project_id", params.project_id);
    if (params?.status) qs.set("status", params.status);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const q = qs.toString();
    return this.request<PipelineRun[]>(
      `/pipelines/runs${q ? `?${q}` : ""}`,
    );
  }

  getPipelineRun(runId: string): Promise<PipelineRun> {
    return this.request<PipelineRun>(
      `/pipelines/runs/${encodeURIComponent(runId)}`,
    );
  }

  cancelPipelineRun(runId: string): Promise<PipelineRun> {
    return this.request<PipelineRun>(
      `/pipelines/runs/${encodeURIComponent(runId)}/cancel`,
      { method: "POST" },
    );
  }

  listArtifacts(params?: {
    pipeline_run_id?: string;
    artifact_type?: ArtifactType;
    pinned?: boolean;
    limit?: number;
  }): Promise<Artifact[]> {
    const qs = new URLSearchParams();
    if (params?.pipeline_run_id) qs.set("pipeline_run_id", params.pipeline_run_id);
    if (params?.artifact_type) qs.set("artifact_type", params.artifact_type);
    if (params?.pinned !== undefined) qs.set("pinned", String(params.pinned));
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    const q = qs.toString();
    return this.request<Artifact[]>(`/artifacts${q ? `?${q}` : ""}`);
  }

  patchArtifactPin(artifactId: string, pinned: boolean): Promise<Artifact> {
    return this.request<Artifact>(
      `/artifacts/${encodeURIComponent(artifactId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ pinned }),
      },
    );
  }

  saveArtifactToObsidian(
    artifactId: string,
    body?: ArtifactSaveToObsidianRequest,
  ): Promise<ArtifactSaveToObsidianResponse> {
    return this.request<ArtifactSaveToObsidianResponse>(
      `/artifacts/${encodeURIComponent(artifactId)}/save-to-obsidian`,
      {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      },
    );
  }

  /** Fetch protected artifact bytes via Authorization header (never passes Bearer token in URL). */
  async fetchArtifactBlob(
    artifactId: string,
    inline = false,
  ): Promise<{ blob: Blob; contentType: string; filename: string | null }> {
    const response = await fetch(
      `${this.baseUrl}/artifacts/${encodeURIComponent(artifactId)}/download?inline=${inline ? "true" : "false"}`,
      {
        method: "GET",
        headers: {
          Authorization: `Bearer ${this.token}`,
        },
      },
    );
    if (!response.ok) {
      throw await this.toApiError(response);
    }
    const contentType =
      response.headers.get("Content-Type") || "application/octet-stream";
    const disp = response.headers.get("Content-Disposition") || "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";\n]+)"?/i.exec(disp);
    const filename = match?.[1] ? decodeURIComponent(match[1]) : null;
    const blob = await response.blob();
    return { blob, contentType, filename };
  }

  listHandoffSessions(
    statusFilter?: HandoffSessionStatus,
    limit = 30,
  ): Promise<HandoffSession[]> {
    const qs = new URLSearchParams();
    if (statusFilter) qs.set("status", statusFilter);
    qs.set("limit", String(limit));
    return this.request<HandoffSession[]>(
      `/handoff/sessions?${qs.toString()}`,
    );
  }

  cancelHandoffSession(sessionId: string): Promise<HandoffSession> {
    return this.request<HandoffSession>(
      `/handoff/sessions/${encodeURIComponent(sessionId)}/cancel`,
      { method: "POST" },
    );
  }

  getTranslatorStatus(): Promise<TranslatorStatusResponse> {
    return this.request<TranslatorStatusResponse>("/system/translator");
  }

  updateTranslatorSettings(
    body: TranslatorUpdateRequest,
  ): Promise<TranslatorStatusResponse> {
    return this.request<TranslatorStatusResponse>("/system/translator", {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  getMediaStatus(): Promise<MediaStatusResponse> {
    return this.request<MediaStatusResponse>("/media/status");
  }

  transcribeMedia(params: {
    file?: File;
    project_id?: string;
    path?: string;
    engine?: MediaTranscribeEngine;
    language?: string;
  }): Promise<MediaTranscribeResponse> {
    if (params.file) {
      const form = new FormData();
      form.append("file", params.file);
      if (params.engine) form.append("engine", params.engine);
      if (params.language) form.append("language", params.language);
      if (params.project_id) form.append("project_id", params.project_id);
      return this.request<MediaTranscribeResponse>("/media/transcribe", {
        method: "POST",
        body: form,
      });
    }
    return this.request<MediaTranscribeResponse>("/media/transcribe", {
      method: "POST",
      body: JSON.stringify({
        project_id: params.project_id,
        path: params.path,
        engine: params.engine,
        language: params.language,
      }),
    });
  }

  getPreferences(): Promise<SystemPreferencesResponse> {
    return this.request<SystemPreferencesResponse>("/system/preferences");
  }

  updatePreferences(
    body: SystemPreferencesUpdateRequest,
  ): Promise<SystemPreferencesResponse> {
    return this.request<SystemPreferencesResponse>("/system/preferences", {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  getProfile(): Promise<UserProfileResponse> {
    return this.request<UserProfileResponse>("/profile");
  }

  updateProfile(body: UserProfileUpdateRequest): Promise<UserProfileResponse> {
    return this.request<UserProfileResponse>("/profile", {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  issueDevicePairCode(): Promise<DevicePairCodeResponse> {
    return this.request<DevicePairCodeResponse>("/auth/devices/pair-code", {
      method: "POST",
    });
  }

  listPairedDevices(): Promise<PairedDeviceInfo[]> {
    return this.request<PairedDeviceInfo[]>("/auth/devices");
  }

  revokePairedDevice(deviceId: string): Promise<void> {
    return this.request<void>(
      `/auth/devices/${encodeURIComponent(deviceId)}`,
      { method: "DELETE" },
    );
  }

  // Stage 6B: Hybrid Web-Chat Bridge (Site Adapters, Transports & ChannelArbiter)
  getWebBridgeStatus(): Promise<WebBridgeStatusResponse> {
    return this.request<WebBridgeStatusResponse>("/web-bridge/status");
  }

  updateWebBridgeSettings(
    body: WebBridgeSettingsUpdateRequest,
  ): Promise<WebBridgeStatusResponse> {
    return this.request<WebBridgeStatusResponse>("/web-bridge/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  }

  checkPlaywrightReadiness(): Promise<WebBridgePlaywrightTransportStatus> {
    return this.request<WebBridgePlaywrightTransportStatus>(
      "/web-bridge/playwright/check",
      { method: "POST" },
    );
  }

  listWebAdapters(): Promise<WebAdapterStatus[]> {
    return this.request<WebAdapterStatus[]>("/web-bridge/adapters");
  }

  upsertWebAdapter(
    body: WebAdapterUpsertRequest,
  ): Promise<WebAdapterStatus> {
    return this.request<WebAdapterStatus>("/web-bridge/adapters", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  patchWebAdapter(
    adapterId: string,
    body: WebAdapterPatchRequest,
  ): Promise<WebAdapterStatus> {
    return this.request<WebAdapterStatus>(
      `/web-bridge/adapters/${encodeURIComponent(adapterId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    );
  }

  deleteWebAdapter(adapterId: string): Promise<void> {
    return this.request<void>(
      `/web-bridge/adapters/${encodeURIComponent(adapterId)}`,
      { method: "DELETE" },
    );
  }

  testWebAdapter(adapterId: string): Promise<WebAdapterTestResponse> {
    return this.request<WebAdapterTestResponse>(
      `/web-bridge/adapters/${encodeURIComponent(adapterId)}/test`,
      { method: "POST" },
    );
  }

  openWebAdapterTab(adapterId: string): Promise<WebAdapterOpenTabResponse> {
    return this.request<WebAdapterOpenTabResponse>(
      `/web-bridge/adapters/${encodeURIComponent(adapterId)}/open-tab`,
      { method: "POST" },
    );
  }

  // Stage 7A: External OpenAI-Compatible Gateway API Keys (sk-omni-*)
  listGatewayKeys(): Promise<GatewayKeyListResponse> {
    return this.request<GatewayKeyListResponse>("/gateway/keys");
  }

  createGatewayKey(
    body: GatewayKeyCreateRequest,
  ): Promise<GatewayKeyCreatedResponse> {
    return this.request<GatewayKeyCreatedResponse>("/gateway/keys", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  revokeGatewayKey(keyId: string): Promise<GatewayKeyInfo> {
    return this.request<GatewayKeyInfo>(
      `/gateway/keys/${encodeURIComponent(keyId)}`,
      { method: "DELETE" },
    );
  }
}
