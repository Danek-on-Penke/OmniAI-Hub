import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  buildSessionCredentials,
  claimDevicePairing,
  clearManualSession,
  fetchViteDevSession,
  HubApiClient,
  loadManualSession,
  saveManualSession,
  type SessionCredentials,
} from "./api/client";
import { HubWebSocketClient } from "./api/ws";
import { AnalyticsAuditView } from "./components/AnalyticsAuditView";
import { AuthGateModal } from "./components/AuthGateModal";
import { ChatView, type SendChatPayload } from "./components/ChatView";
import { HomeOverviewView } from "./components/HomeOverviewView";
import { MemorySkillsView } from "./components/MemorySkillsView";
import { OrchestratorView } from "./components/OrchestratorView";
import { PipelinesView } from "./components/PipelinesView";
import { SettingsModal } from "./components/SettingsModal";
import {
  Sidebar,
  type OrchestratorNavIndicator,
} from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import {
  ENABLE_PERSONAL_THEMES,
  NEW_CHAT_DRAFT_KEY,
  useHubStore,
  type MemoryTab,
} from "./store/useHubStore";
import smokedQuartzBg from "./assets/smoked-quartz-bg.jpg";
import type {
  ChatPromptRequest,
  SystemPreferencesUpdateRequest,
  TranslatorUpdateRequest,
  UserProfileUpdateRequest,
} from "./types/api";
import type { WsEventEnvelope } from "./types/ws";
import { initLiquidGlass } from "./utils/liquidGlass";

const PUBLIC_WALLPAPER_MODULES = import.meta.glob<string>(
  "./assets/{smoked-quartz-dark-bg,alabaster-optics-light-bg,alabaster-optics-dark-bg}.{jpg,jpeg,png,webp}",
  { eager: true, import: "default" },
);

function resolvePublicWallpaper(stem: string): string | null {
  const match = Object.entries(PUBLIC_WALLPAPER_MODULES).find(([filePath]) =>
    filePath.includes(`/${stem}.`),
  );
  return match?.[1] ?? null;
}

const smokedQuartzDarkBg = resolvePublicWallpaper("smoked-quartz-dark-bg");
const alabasterLightBg = resolvePublicWallpaper("alabaster-optics-light-bg");
const alabasterDarkBg = resolvePublicWallpaper("alabaster-optics-dark-bg");

export function App() {
  const queryClient = useQueryClient();
  const [sendError, setSendError] = useState<string | null>(null);

  const {
    session,
    authStatus,
    authErrorMessage,
    wsStatus,
    lastWsSeq,
    activeView,
    memoryTab,
    obsidianProgress,
    pendingApprovalsCount,
    activeConversationId,
    selectionMode,
    selectedProviderId,
    selectedModelId,
    costPreference,
    activeStreams,
    streamingByConversation,
    lastSystemError,
    webBridgeChallenge,
    settingsOpen,
    settingsTab,
    themeVariant,
    themeMode,
    savedNodes,
    activeNodeId,
    setSession,
    addSavedNode,
    removeSavedNode,
    setActiveNodeId,
    setWsStatus,
    setLastWsSeq,
    setActiveView,
    setMemoryTab,
    setDialogDraft,
    setObsidianProgress,
    setPendingApprovalsCount,
    setActiveConversationId,
    setExplicitTarget,
    setCostPreference,
    beginStream,
    applyChatReceipt,
    applyChatDelta,
    applyChatCompleted,
    clearStream,
    applyDagStatus,
    applyDagTaskUpdate,
    appendPtyOutput,
    applyPtyExit,
    applyPipelineStageUpdate,
    applyHandoffStatus,
    applyHandoffCapture,
    pipelineStageUpdates,
    setSystemError,
    setWebBridgeChallenge,
    openSettings,
    closeSettings,
    setThemeVariant,
    setThemeMode,
    clearDialogDraft,
    clearDialogOrgMeta,
    workspaceModeByDialogId,
    workbenchCollapsedByDialogId,
    setWorkbenchCollapsed,
    transferWorkspaceState,
    clearWorkspaceMode,
  } = useHubStore();

  const [memoryContextTarget, setMemoryContextTarget] = useState<string | null>(
    null,
  );
  const [nowClock, setNowClock] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => setNowClock(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const homeGreetingLabel = useMemo(() => {
    const hour = nowClock.getHours();
    const greeting =
      hour < 5
        ? "Доброй ночи"
        : hour < 12
          ? "Доброе утро"
          : hour < 18
            ? "Добрый день"
            : "Добрый вечер";
    const formattedDate = new Intl.DateTimeFormat("ru-RU", {
      weekday: "long",
      day: "numeric",
      month: "long",
    }).format(nowClock);
    return `${greeting} · ${formattedDate.charAt(0).toUpperCase()}${formattedDate.slice(1)}`;
  }, [nowClock]);
  const wsClientRef = useRef<HubWebSocketClient | null>(null);
  const wallRef = useRef<HTMLDivElement | null>(null);
  const [appleWalls, setAppleWalls] = useState<{
    light: string | null;
    dark: string | null;
  }>({ light: null, dark: null });

  useEffect(() => {
    if (!ENABLE_PERSONAL_THEMES) return;
    let active = true;
    void Promise.all([
      import("./assets/apple-liquid-light-bg.jpg"),
      import("./assets/apple-liquid-dark-bg.jpg"),
    ])
      .then(([lightMod, darkMod]) => {
        if (active) {
          setAppleWalls({ light: lightMod.default, dark: darkMod.default });
        }
      })
      .catch(() => {
        // Fallback to Apple CSS gradient when wallpaper asset is absent
      });
    return () => {
      active = false;
    };
  }, []);

  const activeAppleWall =
    themeVariant === "apple" ? appleWalls[themeMode] : null;

  const wallStyle = useMemo((): React.CSSProperties | undefined => {
    if (themeVariant === "smoked") {
      if (themeMode === "light") {
        return {
          backgroundColor: "#d3c9bc",
          backgroundImage: `url("${smokedQuartzBg}")`,
          backgroundPosition: "0 0",
          backgroundSize: "100% 100%",
          backgroundRepeat: "no-repeat",
          filter: "brightness(0.91) contrast(1.04)",
        };
      }
      return smokedQuartzDarkBg
        ? {
            backgroundColor: "#0e0a08",
            backgroundImage: `url("${smokedQuartzDarkBg}")`,
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          }
        : {
            backgroundColor: "#0d0907",
            backgroundImage:
              "radial-gradient(46% 52% at 14% 28%, rgba(196, 113, 66, 0.24), transparent 64%), radial-gradient(50% 40% at 86% 12%, rgba(230, 158, 112, 0.16), transparent 60%), radial-gradient(54% 44% at 54% 92%, rgba(142, 68, 32, 0.22), transparent 64%), linear-gradient(135deg, #16100d 0%, #0b0806 54%, #18110d 100%)",
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          };
    }

    if (themeVariant === "alabaster") {
      if (themeMode === "light") {
        return alabasterLightBg
          ? {
              backgroundColor: "#dce2e8",
              backgroundImage: `url("${alabasterLightBg}")`,
              backgroundPosition: "0 0",
              backgroundSize: "100% 100%",
              backgroundRepeat: "no-repeat",
            }
          : {
              backgroundColor: "#e3e8ee",
              backgroundImage:
                "radial-gradient(48% 52% at 16% 24%, rgba(120, 148, 178, 0.28), transparent 66%), radial-gradient(46% 42% at 86% 14%, rgba(255, 255, 255, 0.72), transparent 62%), linear-gradient(135deg, #eef2f6 0%, #dce3eb 54%, #cbd5e1 100%)",
              backgroundPosition: "0 0",
              backgroundSize: "100% 100%",
              backgroundRepeat: "no-repeat",
            };
      }
      return alabasterDarkBg
        ? {
            backgroundColor: "#0c0f14",
            backgroundImage: `url("${alabasterDarkBg}")`,
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          }
        : {
            backgroundColor: "#0e1116",
            backgroundImage:
              "radial-gradient(46% 52% at 16% 26%, rgba(88, 122, 158, 0.22), transparent 64%), radial-gradient(48% 40% at 86% 12%, rgba(148, 163, 184, 0.14), transparent 60%), linear-gradient(135deg, #141922 0%, #0b0e13 55%, #161b24 100%)",
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          };
    }

    if (themeVariant === "apple" && ENABLE_PERSONAL_THEMES) {
      if (themeMode === "light") {
        return appleWalls.light
          ? {
              backgroundColor: "#cfe0f5",
              backgroundImage: `url("${appleWalls.light}")`,
              backgroundPosition: "0 0",
              backgroundSize: "100% 100%",
              backgroundRepeat: "no-repeat",
            }
          : {
              backgroundColor: "#d8e6f8",
              backgroundImage:
                "radial-gradient(48% 52% at 18% 22%, rgba(51, 149, 255, 0.34), transparent 64%), radial-gradient(46% 44% at 82% 16%, rgba(130, 195, 255, 0.42), transparent 60%), radial-gradient(50% 46% at 52% 88%, rgba(168, 212, 255, 0.36), transparent 64%), linear-gradient(145deg, #eef5ff 0%, #d6e6fa 50%, #c5dbf8 100%)",
              backgroundPosition: "0 0",
              backgroundSize: "100% 100%",
              backgroundRepeat: "no-repeat",
            };
      }
      return appleWalls.dark
        ? {
            backgroundColor: "#080c18",
            backgroundImage: `url("${appleWalls.dark}")`,
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          }
        : {
            backgroundColor: "#090e1b",
            backgroundImage:
              "radial-gradient(48% 52% at 16% 24%, rgba(10, 132, 255, 0.30), transparent 64%), radial-gradient(46% 42% at 84% 14%, rgba(59, 155, 255, 0.20), transparent 60%), linear-gradient(145deg, #0d1529 0%, #070b14 56%, #0f1a33 100%)",
            backgroundPosition: "0 0",
            backgroundSize: "100% 100%",
            backgroundRepeat: "no-repeat",
          };
    }

    return undefined;
  }, [appleWalls, themeMode, themeVariant]);

  useEffect(() => {
    if (authStatus !== "ready") return;
    const wallEl = wallRef.current;
    if (!wallEl) return;
    return initLiquidGlass(wallEl, ".lg-glass");
  }, [authStatus, themeVariant, themeMode, activeAppleWall]);

  const handleSendPtyInput = useCallback(
    (runId: string, dagTaskId: string, data: string) =>
      wsClientRef.current?.sendPtyInput(runId, dagTaskId, data) ?? false,
    [],
  );

  const bootstrapAuth = useCallback(async () => {
    setSession(null, "bootstrapping", null);
    const { activeNodeId: currentNodeId, savedNodes: currentNodes } =
      useHubStore.getState();
    const savedRemote =
      currentNodeId !== "local"
        ? currentNodes.find((n) => n.id === currentNodeId)
        : undefined;

    if (savedRemote) {
      const remoteCreds = buildSessionCredentials(
        savedRemote.host,
        savedRemote.port,
        savedRemote.token,
        "manual",
      );
      try {
        const probe = new HubApiClient(remoteCreds);
        await probe.listProviders();
        setSession(remoteCreds, "ready", null);
        return;
      } catch {
        // Remote node unreachable -> fall back cleanly to local gateway
        setActiveNodeId("local");
      }
    }

    const devCreds = await fetchViteDevSession();
    const candidate = devCreds ?? loadManualSession();
    if (!candidate) {
      setSession(null, "needs_token", null);
      return;
    }
    try {
      const probe = new HubApiClient(candidate);
      await probe.listProviders();
      setSession(candidate, "ready", null);
    } catch (err) {
      if (candidate.source === "manual") {
        clearManualSession();
      }
      const msg =
        err instanceof ApiError
          ? `${err.errorCode}: ${err.message}`
          : "Сервер недоступен или токен устарел.";
      setSession(null, "auth_error", msg);
    }
  }, [setActiveNodeId, setSession]);

  useEffect(() => {
    void bootstrapAuth();
  }, [bootstrapAuth]);

  const apiClient = useMemo(
    () => (session ? new HubApiClient(session) : null),
    [session],
  );

  // WebSocket lifecycle bound to authenticated session
  useEffect(() => {
    if (!session || authStatus !== "ready") return;

    const wsClient = new HubWebSocketClient(session.wsUrl, session.token, {
      onStatusChange: (status) => setWsStatus(status),
      onSeqUpdate: (seq) => setLastWsSeq(seq),
      onEvent: (event: WsEventEnvelope) => {
        switch (event.event_type) {
          case "chat.receipt":
            applyChatReceipt(event.payload);
            break;
          case "chat.delta":
            applyChatDelta(event.payload);
            break;
          case "chat.completed": {
            const { conversation_id, message_id } = event.payload;
            applyChatCompleted(event.payload);
            void Promise.all([
              queryClient.invalidateQueries({ queryKey: ["conversations"] }),
              queryClient.invalidateQueries({ queryKey: ["providers"] }),
              queryClient.invalidateQueries({ queryKey: ["analytics"] }),
              queryClient.invalidateQueries({ queryKey: ["tokens-summary"] }),
              queryClient.invalidateQueries({
                queryKey: ["quotas-analytics"],
              }),
              queryClient.invalidateQueries({ queryKey: ["audit"] }),
              queryClient.refetchQueries({
                queryKey: ["conversation", conversation_id],
              }),
            ]).finally(() => {
              clearStream(message_id);
            });
            break;
          }
          case "quota.updated":
            void queryClient.invalidateQueries({ queryKey: ["providers"] });
            void queryClient.invalidateQueries({ queryKey: ["analytics"] });
            void queryClient.invalidateQueries({
              queryKey: ["quotas-analytics"],
            });
            void queryClient.invalidateQueries({
              queryKey: ["tokens-summary"],
            });
            break;
          case "circuit.changed":
            void queryClient.invalidateQueries({ queryKey: ["providers"] });
            void queryClient.invalidateQueries({ queryKey: ["analytics"] });
            void queryClient.invalidateQueries({ queryKey: ["audit"] });
            break;
          case "obsidian.index_progress":
            setObsidianProgress(event.payload);
            if (event.payload.sync_status === "IDLE") {
              void queryClient.invalidateQueries({
                queryKey: ["obsidian-status"],
              });
              void queryClient.invalidateQueries({
                queryKey: ["obsidian-notes"],
              });
            }
            break;
          case "approval.requested":
          case "approval.resolved":
            void queryClient.invalidateQueries({ queryKey: ["approvals"] });
            void queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
            void queryClient.invalidateQueries({ queryKey: ["audit"] });
            break;
          case "dag.status":
            applyDagStatus(event.payload);
            void queryClient.invalidateQueries({
              queryKey: ["orchestrator-runs"],
            });
            void queryClient.invalidateQueries({
              queryKey: ["orchestrator-run", event.payload.run_id],
            });
            void queryClient.invalidateQueries({ queryKey: ["approvals"] });
            void queryClient.invalidateQueries({ queryKey: ["audit"] });
            break;
          case "dag.task_update":
            applyDagTaskUpdate(event.payload);
            void queryClient.invalidateQueries({
              queryKey: ["orchestrator-run", event.payload.run_id],
            });
            void queryClient.invalidateQueries({
              queryKey: ["orchestrator-runs"],
            });
            break;
          case "pty.output":
            appendPtyOutput(event.payload, event.timestamp);
            break;
          case "pty.exit":
            applyPtyExit(event.payload);
            void queryClient.invalidateQueries({
              queryKey: ["orchestrator-run", event.payload.run_id],
            });
            break;
          case "pipeline.stage_update":
            applyPipelineStageUpdate(event.payload);
            void queryClient.invalidateQueries({
              queryKey: ["pipeline-runs"],
            });
            if (
              [
                "COMPLETED",
                "FAILED",
                "QUALITY_GATE_FAILED",
                "CANCELLED",
                "AWAITING_HANDOFF",
              ].includes(event.payload.status)
            ) {
              void Promise.all([
                queryClient.invalidateQueries({ queryKey: ["artifacts"] }),
                queryClient.invalidateQueries({ queryKey: ["analytics"] }),
                queryClient.invalidateQueries({ queryKey: ["audit"] }),
                queryClient.invalidateQueries({ queryKey: ["handoff-sessions"] }),
              ]);
            }
            break;
          case "handoff.status":
            applyHandoffStatus(event.payload);
            void Promise.all([
              queryClient.invalidateQueries({ queryKey: ["handoff-sessions"] }),
              queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] }),
            ]);
            break;
          case "handoff.capture":
            applyHandoffCapture(event.payload);
            void Promise.all([
              queryClient.invalidateQueries({ queryKey: ["handoff-sessions"] }),
              queryClient.invalidateQueries({ queryKey: ["pipeline-runs"] }),
              queryClient.invalidateQueries({ queryKey: ["artifacts"] }),
              queryClient.invalidateQueries({ queryKey: ["audit"] }),
            ]);
            break;
          case "web_bridge.challenge":
            setWebBridgeChallenge(event.payload);
            void Promise.all([
              queryClient.invalidateQueries({ queryKey: ["web-bridge-adapters"] }),
              queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
              queryClient.invalidateQueries({ queryKey: ["providers"] }),
              queryClient.invalidateQueries({ queryKey: ["audit"] }),
            ]);
            break;
          case "system.error":
            setSystemError(event.payload);
            void queryClient.invalidateQueries({ queryKey: ["audit"] });
            break;
          default:
            break;
        }
      },
    });

    wsClientRef.current = wsClient;
    wsClient.connect();
    return () => {
      if (wsClientRef.current === wsClient) {
        wsClientRef.current = null;
      }
      wsClient.disconnect();
    };
  }, [
    session,
    authStatus,
    queryClient,
    setWsStatus,
    setLastWsSeq,
    setObsidianProgress,
    applyChatReceipt,
    applyChatDelta,
    applyChatCompleted,
    clearStream,
    applyDagStatus,
    applyDagTaskUpdate,
    appendPtyOutput,
    applyPtyExit,
    applyPipelineStageUpdate,
    applyHandoffStatus,
    applyHandoffCapture,
    setSystemError,
    setWebBridgeChallenge,
  ]);

  const providersQuery = useQuery({
    queryKey: ["providers"],
    queryFn: () => apiClient!.listProviders(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const proxiesQuery = useQuery({
    queryKey: ["proxies"],
    queryFn: () => apiClient!.listProxies(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const handoffClientsQuery = useQuery({
    queryKey: ["handoff-clients"],
    queryFn: () => apiClient!.listHandoffClients(),
    enabled: Boolean(apiClient && authStatus === "ready"),
    refetchInterval:
      settingsOpen && settingsTab === "extension" ? 5000 : false,
  });

  const conversationsQuery = useQuery({
    queryKey: ["conversations"],
    queryFn: () => apiClient!.listConversations(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const analyticsQuery = useQuery({
    queryKey: ["analytics"],
    queryFn: () => apiClient!.getLlmOpsAnalytics(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const tokensSummaryQuery = useQuery({
    queryKey: ["tokens-summary"],
    queryFn: () => apiClient!.getTokensSummary(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const quotasQuery = useQuery({
    queryKey: ["quotas-analytics"],
    queryFn: () => apiClient!.getQuotasAnalytics(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const catalogSummaryQuery = useQuery({
    queryKey: ["providers-catalog-summary"],
    queryFn: () =>
      apiClient!.getProvidersCatalog({ limit: 1, enabled_only: true }),
    enabled: Boolean(apiClient && authStatus === "ready"),
    staleTime: 25_000,
  });

  const conversationDetailQuery = useQuery({
    queryKey: ["conversation", activeConversationId],
    queryFn: () => apiClient!.getConversation(activeConversationId!),
    enabled: Boolean(apiClient && authStatus === "ready" && activeConversationId),
  });

  const projectsQuery = useQuery({
    queryKey: ["projects"],
    queryFn: () => apiClient!.listProjects(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const skillsQuery = useQuery({
    queryKey: ["skills"],
    queryFn: () => apiClient!.listSkills(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const obsidianNotesQuery = useQuery({
    queryKey: ["obsidian-notes"],
    queryFn: () => apiClient!.listObsidianNotes(undefined, 50),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => apiClient!.getHealth(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const pendingApprovalsQuery = useQuery({
    queryKey: ["approvals", "PENDING"],
    queryFn: () => apiClient!.listApprovals("PENDING"),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const orchestratorRunsQuery = useQuery({
    queryKey: ["orchestrator-runs"],
    queryFn: () => apiClient!.listOrchestratorRuns(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const pipelineRunsQuery = useQuery({
    queryKey: ["pipeline-runs"],
    queryFn: () => apiClient!.listPipelineRuns({ limit: 50 }),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const translatorQuery = useQuery({
    queryKey: ["translator-config"],
    queryFn: () => apiClient!.getTranslatorStatus(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const updateTranslatorMutation = useMutation({
    mutationFn: (body: TranslatorUpdateRequest) =>
      apiClient!.updateTranslatorSettings(body),
    onSuccess: (updated) => {
      queryClient.setQueryData(["translator-config"], updated);
    },
  });

  const preferencesQuery = useQuery({
    queryKey: ["system-preferences"],
    queryFn: () => apiClient!.getPreferences(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const updatePreferencesMutation = useMutation({
    mutationFn: (body: SystemPreferencesUpdateRequest) =>
      apiClient!.updatePreferences(body),
    onSuccess: (updated) => {
      queryClient.setQueryData(["system-preferences"], updated);
    },
  });

  const profileQuery = useQuery({
    queryKey: ["user-profile"],
    queryFn: () => apiClient!.getProfile(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const updateProfileMutation = useMutation({
    mutationFn: (body: UserProfileUpdateRequest) =>
      apiClient!.updateProfile(body),
    onSuccess: (updated) => {
      queryClient.setQueryData(["user-profile"], updated);
    },
  });

  const devicesQuery = useQuery({
    queryKey: ["paired-devices"],
    queryFn: () => apiClient!.listPairedDevices(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const webBridgeStatusQuery = useQuery({
    queryKey: ["web-bridge-status"],
    queryFn: () => apiClient!.getWebBridgeStatus(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const webAdaptersQuery = useQuery({
    queryKey: ["web-bridge-adapters"],
    queryFn: () => apiClient!.listWebAdapters(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const gatewayKeysQuery = useQuery({
    queryKey: ["gateway-keys"],
    queryFn: () => apiClient!.listGatewayKeys(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const localMcpInfoQuery = useQuery({
    queryKey: ["mcp-local"],
    queryFn: () => apiClient!.getLocalMcpInfo(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const mcpServersQuery = useQuery({
    queryKey: ["mcp-servers"],
    queryFn: () => apiClient!.listMcpServers(),
    enabled: Boolean(apiClient && authStatus === "ready"),
  });

  const switchNode = useCallback(
    async (nodeId: string) => {
      let nextCreds: SessionCredentials | null = null;
      if (nodeId === "local") {
        nextCreds = (await fetchViteDevSession()) ?? loadManualSession();
      } else {
        const node = useHubStore
          .getState()
          .savedNodes.find((n) => n.id === nodeId);
        if (!node) {
          throw new Error("Узел не найден.");
        }
        nextCreds = buildSessionCredentials(
          node.host,
          node.port,
          node.token,
          "manual",
        );
      }
      if (!nextCreds) {
        setActiveNodeId("local");
        setSession(null, "needs_token", null);
        return;
      }
      const probe = new HubApiClient(nextCreds);
      await probe.listProviders();
      setActiveNodeId(nodeId);
      setActiveConversationId(null);
      if (nodeId !== "local") {
        saveManualSession(nextCreds);
      }
      setSession(nextCreds, "ready", null);
      await queryClient.invalidateQueries();
    },
    [queryClient, setActiveConversationId, setActiveNodeId, setSession],
  );

  const handleClaimRemoteNode = useCallback(
    async (params: {
      host: string;
      port: number;
      pairingCode: string;
      deviceName: string;
    }) => {
      const claimed = await claimDevicePairing(params);
      const nodeId = `remote:${claimed.device_id}`;
      const creds = buildSessionCredentials(
        params.host,
        params.port,
        claimed.device_token,
        "manual",
      );
      const probe = new HubApiClient(creds);
      await probe.listProviders();
      addSavedNode({
        id: nodeId,
        name: claimed.node_name || params.host.trim(),
        host: creds.host,
        port: params.port,
        token: claimed.device_token,
        isLocal: false,
        addedAt: claimed.created_at,
      });
      setActiveNodeId(nodeId);
      setActiveConversationId(null);
      saveManualSession(creds);
      setSession(creds, "ready", null);
      await queryClient.invalidateQueries();
    },
    [
      addSavedNode,
      queryClient,
      setActiveConversationId,
      setActiveNodeId,
      setSession,
    ],
  );

  useEffect(() => {
    setPendingApprovalsCount(pendingApprovalsQuery.data?.length ?? 0);
  }, [pendingApprovalsQuery.data, setPendingApprovalsCount]);

  // Stage 1 UX fix: in dev mode with mock enabled & Ollama offline, avoid defaulting to Auto (local_only)
  const providersData = providersQuery.data;
  useEffect(() => {
    const mode =
      healthQuery.data?.mode ??
      (session?.source === "vite_dev" ? "dev" : "prod");
    if (mode !== "dev" || !providersData || providersData.length === 0) return;
    const hasMock = providersData.some((p) => p.id === "mock" && p.enabled);
    const ollamaHealthy = providersData.some(
      (p) => p.id === "ollama_local" && p.health === "HEALTHY",
    );
    if (hasMock && !ollamaHealthy && costPreference === "local_only") {
      setCostPreference("balanced");
    }
  }, [
    costPreference,
    healthQuery.data?.mode,
    providersData,
    session?.source,
    setCostPreference,
  ]);

  // Select latest conversation on initial load if none is active
  useEffect(() => {
    if (
      !activeConversationId &&
      conversationsQuery.data &&
      conversationsQuery.data.length > 0
    ) {
      setActiveConversationId(conversationsQuery.data[0].id);
    }
  }, [activeConversationId, conversationsQuery.data, setActiveConversationId]);

  const createConvMutation = useMutation({
    mutationFn: () =>
      apiClient!.createConversation({ cost_preference: costPreference }),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      setActiveConversationId(created.id);
      setSendError(null);
    },
  });

  const deleteConvMutation = useMutation({
    mutationFn: (id: string) => apiClient!.deleteConversation(id),
    onSuccess: (_data, deletedId) => {
      clearDialogDraft(deletedId);
      clearDialogOrgMeta(deletedId);
      clearWorkspaceMode(deletedId);
      if (activeConversationId === deletedId) {
        setActiveConversationId(null);
      }
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      void queryClient.invalidateQueries({ queryKey: ["tokens-summary"] });
      void queryClient.invalidateQueries({ queryKey: ["analytics"] });
    },
  });

  const buildChatPromptPayload = useCallback(
    (
      arg: SendChatPayload & {
        overrideProviderId?: string;
        overrideModelId?: string;
      },
    ): ChatPromptRequest => {
      const targetProviderId =
        arg.overrideProviderId ??
        (selectionMode === "explicit" ? selectedProviderId : null);
      const targetModelId =
        arg.overrideModelId ??
        (selectionMode === "explicit" ? selectedModelId : null);
      const effectiveCostPref =
        arg.overrideProviderId === "mock" && costPreference === "local_only"
          ? "balanced"
          : costPreference;

      const payload: ChatPromptRequest = {
        prompt: arg.prompt,
        cost_preference: effectiveCostPref,
        mentioned_skills: arg.mentioned_skills,
        mentioned_obsidian_notes: arg.mentioned_obsidian_notes,
        mentioned_files: arg.mentioned_files,
        project_id: arg.project_id,
      };
      if (activeConversationId) {
        payload.conversation_id = activeConversationId;
      }
      if (targetProviderId && targetModelId) {
        payload.explicit_provider_id = targetProviderId;
        payload.explicit_model_id = targetModelId;
      }
      if (arg.translation_enabled !== undefined) {
        payload.translation_enabled = arg.translation_enabled;
      }
      return payload;
    },
    [
      activeConversationId,
      costPreference,
      selectedModelId,
      selectedProviderId,
      selectionMode,
    ],
  );

  const sendChatMutation = useMutation({
    mutationFn: (
      arg: SendChatPayload & {
        overrideProviderId?: string;
        overrideModelId?: string;
        draftKeyToClear?: string;
      },
    ) => apiClient!.sendChatCompletion(buildChatPromptPayload(arg)),
    onMutate: () => {
      setSendError(null);
      setSystemError(null);
    },
    onSuccess: (accepted, variables) => {
      if (variables.draftKeyToClear) {
        clearDialogDraft(variables.draftKeyToClear);
        if (
          variables.draftKeyToClear === NEW_CHAT_DRAFT_KEY &&
          accepted.conversation_id !== NEW_CHAT_DRAFT_KEY
        ) {
          transferWorkspaceState(NEW_CHAT_DRAFT_KEY, accepted.conversation_id);
        }
      }
      beginStream(accepted.conversation_id, accepted.message_id, accepted.receipt);
      setActiveConversationId(accepted.conversation_id);
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      void queryClient.invalidateQueries({
        queryKey: ["conversation", accepted.conversation_id],
      });
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 401) {
        void bootstrapAuth();
        return;
      }
      if (err instanceof ApiError && err.details?.reasons) {
        const reasons = err.details.reasons as string[];
        setSendError(`${err.message} (${reasons.join("; ")})`);
      } else {
        setSendError(err instanceof Error ? err.message : "Ошибка отправки");
      }
      void queryClient.invalidateQueries({ queryKey: ["providers"] });
    },
  });

  const stopMutation = useMutation({
    mutationFn: (messageId: string) => apiClient!.stopChatCompletion(messageId),
  });

  const escalateMutation = useMutation({
    mutationFn: ({
      receiptId,
      targetModelId,
    }: {
      receiptId: string;
      targetModelId?: string;
    }) =>
      apiClient!.escalateChat({
        receipt_id: receiptId,
        target_model_id: targetModelId,
      }),
    onSuccess: (accepted) => {
      beginStream(accepted.conversation_id, accepted.message_id, accepted.receipt);
      void queryClient.invalidateQueries({
        queryKey: ["conversation", accepted.conversation_id],
      });
    },
    onError: (err) => {
      setSendError(err instanceof Error ? err.message : "Ошибка эскалации");
    },
  });

  const resetCircuitMutation = useMutation({
    mutationFn: (providerId: string) =>
      apiClient!.resetProviderCircuit(providerId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["providers"] });
      setSendError(null);
    },
  });

  const activateProjectMutation = useMutation({
    mutationFn: (projectId: string) => apiClient!.activateProject(projectId),
    onSuccess: () => {
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: ["projects"] }),
        queryClient.invalidateQueries({ queryKey: ["workbench-files"] }),
        queryClient.invalidateQueries({ queryKey: ["workbench-file-content"] }),
      ]);
    },
  });

  if (authStatus === "bootstrapping") {
    return (
      <div className="app-ambient-canvas flex h-full items-center justify-center text-hub-textSecondary">
        <div className="glass-island flex items-center gap-2.5 rounded-2xl px-4 py-3 text-sm">
          <Loader2 className="h-4 w-4 animate-spin text-hub-accentText" />
          <span>Подключение к OmniAI Hub...</span>
        </div>
      </div>
    );
  }

  if (authStatus !== "ready" || !session || !apiClient) {
    return (
      <AuthGateModal
        errorMessage={authErrorMessage}
        onRetryAutoDev={bootstrapAuth}
        onAuthenticated={(creds: SessionCredentials) => {
          setSession(creds, "ready", null);
        }}
      />
    );
  }

  const providers = providersQuery.data ?? [];
  const proxies = proxiesQuery.data ?? [];
  const handoffClients = handoffClientsQuery.data ?? [];
  const conversations = conversationsQuery.data ?? [];
  const messages = conversationDetailQuery.data?.messages ?? [];
  const projects = projectsQuery.data ?? [];
  const activeProject = projects.find((p) => p.is_active) ?? null;
  const skills = skillsQuery.data ?? [];
  const obsidianNotes = obsidianNotesQuery.data ?? [];
  const orchestratorRuns = orchestratorRunsQuery.data ?? [];
  const pipelineRuns = pipelineRunsQuery.data ?? [];
  const pipelineActiveCount = pipelineRuns.filter((r) => {
    const effective = pipelineStageUpdates[r.id]?.status ?? r.status;
    return (
      effective === "PENDING" ||
      effective === "RUNNING" ||
      effective === "AWAITING_HANDOFF"
    );
  }).length;

  const orchestratorIndicator: OrchestratorNavIndicator = orchestratorRuns.some(
    (r) =>
      r.status === "AWAITING_PLAN_APPROVAL" ||
      r.status === "AWAITING_MERGE_APPROVAL",
  )
    ? "approval"
    : orchestratorRuns.some((r) =>
          [
            "PLANNING",
            "CONTRACT_FREEZING",
            "EXECUTING",
            "VERIFYING",
            "MERGING",
          ].includes(r.status),
        )
      ? "running"
      : "idle";

  const handleSelectMockAndSend = (payload: SendChatPayload) => {
    const mockProvider = providers.find((p) => p.id === "mock");
    const mockFastModel =
      mockProvider?.models.find((m) => m.id.includes("mock-fast"))?.id ??
      mockProvider?.models[0]?.id ??
      "mock/mock-fast";
    setExplicitTarget("mock", mockFastModel);
    if (costPreference === "local_only") {
      setCostPreference("balanced");
    }
    sendChatMutation.mutate({
      ...payload,
      overrideProviderId: "mock",
      overrideModelId: mockFastModel,
    });
  };

  const handleOpenMemoryTab = (tab: MemoryTab, target?: string) => {
    setMemoryTab(tab);
    setMemoryContextTarget(target ?? null);
    setActiveView("memory");
  };

  const handleSendObsidianToChat = (relPath: string, title: string) => {
    const targetDialogKey = activeConversationId ?? NEW_CHAT_DRAFT_KEY;
    const existingChips =
      useHubStore.getState().draftsByDialogId[targetDialogKey]?.chips ?? [];
    if (
      !existingChips.some((c) => c.kind === "obsidian" && c.id === relPath)
    ) {
      setDialogDraft(targetDialogKey, {
        chips: [
          ...existingChips,
          {
            kind: "obsidian",
            id: relPath,
            label: title || relPath,
            sublabel: relPath,
          },
        ],
      });
    }
    setSendError(null);
    setActiveView("chat");
  };
  const streamingMessageId = activeConversationId
    ? (streamingByConversation[activeConversationId] ?? null)
    : null;

  const currentDialogKey = activeConversationId ?? NEW_CHAT_DRAFT_KEY;
  const currentWorkspaceMode =
    workspaceModeByDialogId[currentDialogKey] ?? "chat";
  const currentWorkbenchCollapsed = Boolean(
    workbenchCollapsedByDialogId[currentDialogKey],
  );
  const viewLabelMap: Record<typeof activeView, string> = {
    home: "Обзор",
    chat: "Чат",
    memory: "Память и скиллы",
    orchestrator: "Оркестратор",
    pipelines: "Пайплайны",
    analytics: "Аналитика и аудит",
  };

  const topBarHeader = (
    <div className="relative z-30 shrink-0 rounded-t-[26px] border-b border-[#604430]/20 px-4 py-2">
      <TopBar
        pendingApprovalsCount={pendingApprovalsCount}
        webBridgeChallenge={webBridgeChallenge}
        onOpenWebBridgeAlert={() => {
          if (activeView !== "chat") {
            setActiveView("chat");
          } else {
            openSettings("extension");
          }
        }}
        isChatView={activeView === "chat"}
        isHomeView={activeView === "home"}
        workspaceMode={currentWorkspaceMode}
        workbenchCollapsed={currentWorkbenchCollapsed}
        activeViewLabel={viewLabelMap[activeView]}
        homeGreetingLabel={homeGreetingLabel}
        onRestoreWorkbench={() =>
          setWorkbenchCollapsed(currentDialogKey, false)
        }
        onOpenMemoryTab={(tab) => handleOpenMemoryTab(tab)}
        wsStatus={wsStatus}
        lastWsSeq={lastWsSeq}
      />
    </div>
  );

  return (
    <div className="relative h-screen w-screen overflow-hidden text-hub-text">
      <div
        id="wall"
        ref={wallRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-0"
        style={wallStyle}
      />

      <div className="relative z-[1] flex h-full w-full gap-5 overflow-hidden p-5">
      <Sidebar
        activeView={activeView}
        pendingApprovalsCount={pendingApprovalsCount}
        orchestratorIndicator={orchestratorIndicator}
        pipelineActiveCount={pipelineActiveCount}
        onChangeView={setActiveView}
        conversations={conversations}
        activeConversationId={activeConversationId}
        providers={providers}
        analytics={analyticsQuery.data}
        quotasAnalytics={quotasQuery.data}
        onSelectConversation={(id) => {
          setActiveConversationId(id);
          setSendError(null);
        }}
        onCreateConversation={() => createConvMutation.mutate()}
        onDeleteConversation={(id) => deleteConvMutation.mutate(id)}
        onResetCircuit={(providerId) => resetCircuitMutation.mutate(providerId)}
        onOpenSettings={(tab) => openSettings(tab ?? "providers")}
        userInitials={profileQuery.data?.avatar_initials ?? "OH"}
        userDisplayName={profileQuery.data?.display_name ?? "Профиль"}
        activeNodeLabel={
          activeNodeId === "local"
            ? "Локально"
            : `Туннель: ${
                savedNodes.find((n) => n.id === activeNodeId)?.name ??
                profileQuery.data?.node_name ??
                "ПК"
              }`
        }
        isTunnelNode={activeNodeId !== "local"}
      />

      <div className="flex min-w-0 flex-1 flex-col gap-4">
        {activeView === "chat" ? (
          <div
            key="view-chat"
            className="view-enter flex min-h-0 flex-1 flex-col"
          >
            <ChatView
              headerSlot={topBarHeader}
              apiClient={apiClient}
              providers={providers}
              orchestratorRuns={orchestratorRuns}
              systemPreferences={preferencesQuery.data}
              mockEnabled={healthQuery.data?.mode === "dev"}
              conversationId={activeConversationId}
              messages={messages}
              activeStreams={activeStreams}
              streamingMessageId={streamingMessageId}
              isSending={sendChatMutation.isPending}
              sendError={sendError}
              lastSystemError={lastSystemError}
              activeProject={activeProject}
              projects={projects}
              onSelectProject={(projectId) =>
                activateProjectMutation.mutate(projectId)
              }
              isActivatingProject={activateProjectMutation.isPending}
              skills={skills}
              obsidianNotes={obsidianNotes}
              onFetchObsidianSuggestions={(q) =>
                apiClient!.listObsidianNotes(q, 15)
              }
              onFetchProjectFileSuggestions={(projectId, q) =>
                apiClient!.listProjectFiles(projectId, q, 20)
              }
              onDismissErrors={() => {
                setSendError(null);
                setSystemError(null);
              }}
              onSendMessage={(payload) => sendChatMutation.mutate(payload)}
              onSelectMockAndSend={handleSelectMockAndSend}
              onStopGeneration={(messageId) => stopMutation.mutate(messageId)}
              onEscalate={(receiptId, targetModelId) =>
                escalateMutation.mutate({ receiptId, targetModelId })
              }
              onPreviewTriage={(payload) =>
                apiClient.previewTriage(buildChatPromptPayload(payload))
              }
              onOpenSettings={() => openSettings("providers")}
              onNavigateToMemory={(tab, target) =>
                handleOpenMemoryTab(tab, target)
              }
              onNavigateToOrchestrator={() => setActiveView("orchestrator")}
            />
          </div>
        ) : (
          <div className="glass-window lg-glass flex min-h-0 flex-1 flex-col rounded-[26px]">
            {topBarHeader}
            <main
              key={activeView}
              className="view-enter flex min-h-0 flex-1 flex-col overflow-hidden rounded-b-[26px] bg-transparent"
            >
              {activeView === "home" ? (
                <HomeOverviewView
                  apiClient={apiClient}
                  analytics={analyticsQuery.data}
                  tokensSummary={tokensSummaryQuery.data}
                  quotasAnalytics={quotasQuery.data}
                  providers={providers}
                  conversations={conversations}
                  orchestratorRuns={orchestratorRuns}
                  pendingApprovalsCount={pendingApprovalsCount}
                  onNavigateChat={(convId) => {
                    if (convId) {
                      setActiveConversationId(convId);
                    }
                    setSendError(null);
                    setActiveView("chat");
                  }}
                  onStartNewDialog={() => {
                    createConvMutation.mutate();
                    setSendError(null);
                    setActiveView("chat");
                  }}
                  onOpenMemoryTab={(tab) => handleOpenMemoryTab(tab)}
                  onOpenObsidianNote={(relPath) =>
                    handleOpenMemoryTab("obsidian", relPath)
                  }
                  onSendObsidianToChat={handleSendObsidianToChat}
                  onOpenOrchestrator={() => setActiveView("orchestrator")}
                  onOpenAnalytics={() => setActiveView("analytics")}
                  onOpenSettings={(tab) => openSettings(tab ?? "providers")}
                />
              ) : activeView === "memory" ? (
                <MemorySkillsView
                  apiClient={apiClient}
                  activeTab={memoryTab}
                  onChangeTab={setMemoryTab}
                  obsidianProgress={obsidianProgress}
                  pendingApprovalsCount={pendingApprovalsCount}
                  initialContextTarget={memoryContextTarget}
                  onClearContextTarget={() => setMemoryContextTarget(null)}
                  onSendObsidianToChat={handleSendObsidianToChat}
                />
              ) : activeView === "orchestrator" ? (
                <OrchestratorView
                  apiClient={apiClient}
                  projects={projects}
                  activeProject={activeProject}
                  providers={providers}
                  runs={orchestratorRuns}
                  onSendPtyInput={handleSendPtyInput}
                  onNavigateToProjects={() => handleOpenMemoryTab("projects")}
                />
              ) : activeView === "pipelines" ? (
                <PipelinesView
                  apiClient={apiClient}
                  activeProject={activeProject}
                />
              ) : (
                <AnalyticsAuditView
                  apiClient={apiClient}
                  analytics={analyticsQuery.data}
                  tokensSummary={tokensSummaryQuery.data}
                  quotasAnalytics={quotasQuery.data}
                  isLoadingAnalytics={analyticsQuery.isFetching}
                  providers={providers}
                  onResetCircuit={(providerId) =>
                    resetCircuitMutation.mutate(providerId)
                  }
                  onRefreshAnalytics={() => {
                    void queryClient.invalidateQueries({
                      queryKey: ["analytics"],
                    });
                    void queryClient.invalidateQueries({
                      queryKey: ["tokens-summary"],
                    });
                    void queryClient.invalidateQueries({
                      queryKey: ["quotas-analytics"],
                    });
                  }}
                />
              )}
            </main>
          </div>
        )}
      </div>

      <SettingsModal
        open={settingsOpen}
        activeTab={settingsTab}
        providers={providers}
        quotasAnalytics={quotasQuery.data}
        proxies={proxies}
        handoffClients={handoffClients}
        translatorStatus={translatorQuery.data}
        onUpdateTranslator={(body) =>
          updateTranslatorMutation.mutateAsync(body)
        }
        systemPreferences={preferencesQuery.data}
        onUpdatePreferences={(body) =>
          updatePreferencesMutation.mutateAsync(body)
        }
        userProfile={profileQuery.data}
        onUpdateProfile={(body) => updateProfileMutation.mutateAsync(body)}
        pairedDevices={devicesQuery.data ?? []}
        onIssueDevicePairCode={() => apiClient.issueDevicePairCode()}
        onRevokePairedDevice={async (deviceId) => {
          await apiClient.revokePairedDevice(deviceId);
          await queryClient.invalidateQueries({ queryKey: ["paired-devices"] });
        }}
        onClaimRemoteNode={handleClaimRemoteNode}
        savedNodes={savedNodes}
        activeNodeId={activeNodeId}
        onSwitchNode={switchNode}
        onRemoveSavedNode={(nodeId) => removeSavedNode(nodeId)}
        themeVariant={themeVariant}
        themeMode={themeMode}
        onChangeThemeVariant={setThemeVariant}
        onChangeThemeMode={setThemeMode}
        onTabChange={(tab) => openSettings(tab)}
        onClose={closeSettings}
        onToggleProvider={async (providerId, enabled) => {
          await apiClient.patchProvider(providerId, enabled);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
        }}
        onSaveSecret={async (providerId, secretValue) => {
          await apiClient.putProviderSecret(providerId, secretValue);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
        }}
        onDeleteSecret={async (providerId) => {
          await apiClient.deleteProviderSecret(providerId);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
        }}
        catalogSummary={catalogSummaryQuery.data}
        onSyncCatalog={async (providerId) => {
          const res = await apiClient.syncProvidersCatalog(providerId);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onToggleCatalogModel={async (modelId, enabled) => {
          const res = await apiClient.toggleCatalogModel(modelId, enabled);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onIngestCustomProvider={async (body) => {
          const res = await apiClient.ingestCustomProvider(body);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onSaveProviderKeys={async (providerId, apiKeys, append) => {
          const res = await apiClient.putProviderKeys(
            providerId,
            apiKeys,
            append,
          );
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onDeleteProviderKeySlot={async (providerId, keySlot) => {
          const res = await apiClient.deleteProviderKeySlot(
            providerId,
            keySlot,
          );
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({ queryKey: ["quotas-analytics"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onPingProvider={async (providerId) => {
          const res = await apiClient.pingProvider(providerId);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
          return res;
        }}
        onResetCircuit={async (providerId) => {
          await apiClient.resetProviderCircuit(providerId);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
          await queryClient.invalidateQueries({
            queryKey: ["quotas-analytics"],
          });
        }}
        onUpdateProviderLimits={async (providerId, limits) => {
          await apiClient.updateProviderLimits(providerId, limits);
          await queryClient.invalidateQueries({
            queryKey: ["quotas-analytics"],
          });
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
        }}
        onCheckAllGeo={async (profileId) => {
          const res = await apiClient.checkProxiesGeo(profileId);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["proxies"] }),
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
          ]);
          return res;
        }}
        onStartExtensionPairing={async () => {
          const res = await apiClient.startExtensionPairing();
          void queryClient.invalidateQueries({ queryKey: ["handoff-clients"] });
          return res;
        }}
        onRevokeHandoffClient={async (clientId) => {
          await apiClient.revokeHandoffClient(clientId);
          await queryClient.invalidateQueries({ queryKey: ["handoff-clients"] });
        }}
        onRefreshHandoffClients={async () => {
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["handoff-clients"] }),
            queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
          ]);
        }}
        webBridgeStatus={webBridgeStatusQuery.data}
        webAdapters={webAdaptersQuery.data ?? []}
        onUpdateWebBridgeSettings={async (body) => {
          const res = await apiClient.updateWebBridgeSettings(body);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
            queryClient.invalidateQueries({ queryKey: ["web-bridge-adapters"] }),
          ]);
          return res;
        }}
        onCheckPlaywrightReadiness={() => apiClient.checkPlaywrightReadiness()}
        onUpsertWebAdapter={async (body) => {
          const res = await apiClient.upsertWebAdapter(body);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["web-bridge-adapters"] }),
            queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onPatchWebAdapter={async (adapterId, body) => {
          const res = await apiClient.patchWebAdapter(adapterId, body);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["web-bridge-adapters"] }),
            queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
          return res;
        }}
        onDeleteWebAdapter={async (adapterId) => {
          await apiClient.deleteWebAdapter(adapterId);
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["web-bridge-adapters"] }),
            queryClient.invalidateQueries({ queryKey: ["web-bridge-status"] }),
            queryClient.invalidateQueries({ queryKey: ["providers"] }),
            queryClient.invalidateQueries({
              queryKey: ["providers-catalog-summary"],
            }),
          ]);
        }}
        onTestWebAdapter={(adapterId) => apiClient.testWebAdapter(adapterId)}
        gatewayKeysData={gatewayKeysQuery.data}
        onCreateGatewayKey={async (body) => {
          const res = await apiClient.createGatewayKey(body);
          await queryClient.invalidateQueries({ queryKey: ["gateway-keys"] });
          return res;
        }}
        onRevokeGatewayKey={async (keyId) => {
          const res = await apiClient.revokeGatewayKey(keyId);
          await queryClient.invalidateQueries({ queryKey: ["gateway-keys"] });
          return res;
        }}
        onRefreshGatewayKeys={async () => {
          await queryClient.invalidateQueries({ queryKey: ["gateway-keys"] });
        }}
        localMcpInfo={localMcpInfoQuery.data}
        mcpServers={mcpServersQuery.data ?? []}
        onRegisterMcpServer={async (body) => {
          const res = await apiClient.registerMcpServer(body);
          await queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
          return res;
        }}
        onDeleteMcpServer={async (serverId) => {
          await apiClient.deleteMcpServer(serverId);
          await queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
        }}
        onSyncMcpServer={async (serverId) => {
          const res = await apiClient.syncMcpServer(serverId);
          await queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
          return res;
        }}
        onPatchMcpTool={async (toolId, body) => {
          const res = await apiClient.patchMcpTool(toolId, body);
          await queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
          return res;
        }}
        onCallMcpTool={(body) => apiClient.callMcpToolDirect(body)}
        onRefreshMcpHub={async () => {
          await Promise.all([
            queryClient.invalidateQueries({ queryKey: ["mcp-local"] }),
            queryClient.invalidateQueries({ queryKey: ["mcp-servers"] }),
          ]);
        }}
      />
      </div>
    </div>
  );
}

export default App;
