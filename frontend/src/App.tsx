import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ApiError,
  clearManualSession,
  fetchViteDevSession,
  HubApiClient,
  loadManualSession,
  type SessionCredentials,
} from "./api/client";
import { HubWebSocketClient } from "./api/ws";
import { AuthGateModal } from "./components/AuthGateModal";
import { ChatView } from "./components/ChatView";
import { SettingsModal } from "./components/SettingsModal";
import { Sidebar } from "./components/Sidebar";
import { TopBar } from "./components/TopBar";
import { useHubStore } from "./store/useHubStore";
import type { ChatPromptRequest, CostPreference } from "./types/api";
import type { WsEventEnvelope } from "./types/ws";

export function App() {
  const queryClient = useQueryClient();
  const [sendError, setSendError] = useState<string | null>(null);

  const {
    session,
    authStatus,
    authErrorMessage,
    wsStatus,
    lastWsSeq,
    activeConversationId,
    selectionMode,
    selectedProviderId,
    selectedModelId,
    costPreference,
    activeStreams,
    streamingByConversation,
    lastSystemError,
    settingsOpen,
    settingsTab,
    setSession,
    setWsStatus,
    setLastWsSeq,
    setActiveConversationId,
    setAutoRoute,
    setExplicitTarget,
    setCostPreference,
    beginStream,
    applyChatReceipt,
    applyChatDelta,
    applyChatCompleted,
    clearStream,
    setSystemError,
    openSettings,
    closeSettings,
  } = useHubStore();

  const bootstrapAuth = useCallback(async () => {
    setSession(null, "bootstrapping", null);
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
  }, [setSession]);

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
            break;
          case "circuit.changed":
            void queryClient.invalidateQueries({ queryKey: ["providers"] });
            break;
          case "system.error":
            setSystemError(event.payload);
            break;
          default:
            break;
        }
      },
    });

    wsClient.connect();
    return () => {
      wsClient.disconnect();
    };
  }, [
    session,
    authStatus,
    queryClient,
    setWsStatus,
    setLastWsSeq,
    applyChatReceipt,
    applyChatDelta,
    applyChatCompleted,
    clearStream,
    setSystemError,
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

  const conversationDetailQuery = useQuery({
    queryKey: ["conversation", activeConversationId],
    queryFn: () => apiClient!.getConversation(activeConversationId!),
    enabled: Boolean(apiClient && authStatus === "ready" && activeConversationId),
  });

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
      if (activeConversationId === deletedId) {
        setActiveConversationId(null);
      }
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });

  const sendChatMutation = useMutation({
    mutationFn: (prompt: string) => {
      const payload: ChatPromptRequest = {
        prompt,
        cost_preference: costPreference,
      };
      if (activeConversationId) {
        payload.conversation_id = activeConversationId;
      }
      if (
        selectionMode === "explicit" &&
        selectedProviderId &&
        selectedModelId
      ) {
        payload.explicit_provider_id = selectedProviderId;
        payload.explicit_model_id = selectedModelId;
      }
      return apiClient!.sendChatCompletion(payload);
    },
    onMutate: () => {
      setSendError(null);
      setSystemError(null);
    },
    onSuccess: (accepted) => {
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

  if (authStatus === "bootstrapping") {
    return (
      <div className="flex h-full items-center justify-center bg-hub-bg text-slate-300">
        <div className="flex items-center gap-2.5 text-sm">
          <Loader2 className="h-4 w-4 animate-spin text-hub-accent" />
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
  const conversations = conversationsQuery.data ?? [];
  const messages = conversationDetailQuery.data?.messages ?? [];
  const streamingMessageId = activeConversationId
    ? (streamingByConversation[activeConversationId] ?? null)
    : null;

  return (
    <div className="flex h-full overflow-hidden bg-hub-bg text-slate-100">
      <Sidebar
        conversations={conversations}
        activeConversationId={activeConversationId}
        providers={providers}
        analytics={analyticsQuery.data}
        onSelectConversation={(id) => {
          setActiveConversationId(id);
          setSendError(null);
        }}
        onCreateConversation={() => createConvMutation.mutate()}
        onDeleteConversation={(id) => deleteConvMutation.mutate(id)}
        onResetCircuit={(providerId) => resetCircuitMutation.mutate(providerId)}
        onOpenSettings={() => openSettings("providers")}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          providers={providers}
          selectionMode={selectionMode}
          selectedProviderId={selectedProviderId}
          selectedModelId={selectedModelId}
          costPreference={costPreference}
          wsStatus={wsStatus}
          lastWsSeq={lastWsSeq}
          onSelectAuto={setAutoRoute}
          onSelectModel={setExplicitTarget}
          onChangeCostPreference={(pref: CostPreference) =>
            setCostPreference(pref)
          }
          onOpenSettings={() => openSettings("providers")}
        />

        <ChatView
          conversationId={activeConversationId}
          messages={messages}
          activeStreams={activeStreams}
          streamingMessageId={streamingMessageId}
          isSending={sendChatMutation.isPending}
          sendError={sendError}
          lastSystemError={lastSystemError}
          onDismissErrors={() => {
            setSendError(null);
            setSystemError(null);
          }}
          onSendMessage={(prompt) => sendChatMutation.mutate(prompt)}
          onStopGeneration={(messageId) => stopMutation.mutate(messageId)}
          onEscalate={(receiptId, targetModelId) =>
            escalateMutation.mutate({ receiptId, targetModelId })
          }
          onOpenSettings={() => openSettings("providers")}
        />
      </div>

      <SettingsModal
        open={settingsOpen}
        activeTab={settingsTab}
        providers={providers}
        proxies={proxies}
        onTabChange={(tab) => openSettings(tab)}
        onClose={closeSettings}
        onToggleProvider={async (providerId, enabled) => {
          await apiClient.patchProvider(providerId, enabled);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
        }}
        onSaveSecret={async (providerId, secretValue) => {
          await apiClient.putProviderSecret(providerId, secretValue);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
        }}
        onDeleteSecret={async (providerId) => {
          await apiClient.deleteProviderSecret(providerId);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
        }}
        onPingProvider={async (providerId) => {
          const res = await apiClient.pingProvider(providerId);
          await queryClient.invalidateQueries({ queryKey: ["providers"] });
          return res;
        }}
        onResetCircuit={async (providerId) => {
          await apiClient.resetProviderCircuit(providerId);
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
      />
    </div>
  );
}

export default App;
