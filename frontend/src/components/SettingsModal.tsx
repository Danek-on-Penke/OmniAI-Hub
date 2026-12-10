/** Settings glass modal: Keyring secrets, proxy Geo-Drift checks, MV3 extension pairing, and Liquid Glass theme appearance. */

import {
  Activity,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Code2,
  Copy,
  Cpu,
  Database,
  Globe,
  KeyRound,
  Languages,
  Laptop,
  Lock,
  Moon,
  Palette,
  Plug,
  Plus,
  Puzzle,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  Terminal,
  Trash2,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { GlassCheckbox } from "./GlassCheckbox";
import { GlassSelect, type GlassSelectOption } from "./GlassSelect";
import {
  ENABLE_PERSONAL_THEMES,
  type SavedNodeEntry,
  type SettingsTab,
  type ThemeMode,
  type ThemeVariant,
} from "../store/useHubStore";
import type {
  CatalogListResponse,
  CatalogSyncResponse,
  Contour,
  CustomProviderIngestRequest,
  CustomProviderIngestResponse,
  DevicePairCodeResponse,
  DiscoveredModelItem,
  GatewayDefaultProfile,
  GatewayKeyCreatedResponse,
  GatewayKeyCreateRequest,
  GatewayKeyInfo,
  GatewayKeyListResponse,
  GeoCheckResult,
  HandoffClientInfo,
  LocalMcpServerInfo,
  McpServerCreateRequest,
  McpServerStatus,
  McpToolCallResult,
  McpToolInfo,
  McpToolPatchRequest,
  McpToolsCallDirectRequest,
  McpTransport,
  OriginCountryCode,
  PairedDeviceInfo,
  PairingStartResponse,
  PingResult,
  ProviderKeysStatusResponse,
  ProviderLimitProfileUpdate,
  ProviderStatus,
  ProxyPolicy,
  ProxyProfileStatus,
  QuotasAnalyticsResponse,
  SystemPreferencesResponse,
  SystemPreferencesUpdateRequest,
  TranslatorStatusResponse,
  TranslatorUpdateRequest,
  UserProfileResponse,
  UserProfileUpdateRequest,
  WebAdapterPatchRequest,
  WebAdapterStatus,
  WebAdapterTestResponse,
  WebAdapterUpsertRequest,
  WebBridgeArbiterPolicy,
  WebBridgePlaywrightTransportStatus,
  WebBridgeSettingsUpdateRequest,
  WebBridgeStatusResponse,
} from "../types/api";

interface SettingsModalProps {
  open: boolean;
  activeTab: SettingsTab;
  providers: ProviderStatus[];
  quotasAnalytics?: QuotasAnalyticsResponse;
  proxies: ProxyProfileStatus[];
  handoffClients: HandoffClientInfo[];
  translatorStatus?: TranslatorStatusResponse;
  onUpdateTranslator?: (
    body: TranslatorUpdateRequest,
  ) => Promise<TranslatorStatusResponse>;
  systemPreferences?: SystemPreferencesResponse;
  onUpdatePreferences?: (
    body: SystemPreferencesUpdateRequest,
  ) => Promise<SystemPreferencesResponse>;
  userProfile?: UserProfileResponse;
  onUpdateProfile?: (
    body: UserProfileUpdateRequest,
  ) => Promise<UserProfileResponse>;
  pairedDevices?: PairedDeviceInfo[];
  onIssueDevicePairCode?: () => Promise<DevicePairCodeResponse>;
  onRevokePairedDevice?: (deviceId: string) => Promise<void>;
  onClaimRemoteNode?: (params: {
    host: string;
    port: number;
    pairingCode: string;
    deviceName: string;
  }) => Promise<void>;
  savedNodes?: SavedNodeEntry[];
  activeNodeId?: string;
  onSwitchNode?: (nodeId: string) => Promise<void>;
  onRemoveSavedNode?: (nodeId: string) => void;
  themeVariant: ThemeVariant;
  themeMode: ThemeMode;
  onChangeThemeVariant: (variant: ThemeVariant) => void;
  onChangeThemeMode: (mode: ThemeMode) => void;
  onTabChange: (tab: SettingsTab) => void;
  onClose: () => void;
  onToggleProvider: (providerId: string, enabled: boolean) => Promise<void>;
  onSaveSecret: (providerId: string, secretValue: string) => Promise<void>;
  onDeleteSecret: (providerId: string) => Promise<void>;
  onPingProvider: (providerId: string) => Promise<PingResult>;
  onResetCircuit: (providerId: string) => Promise<void>;
  onUpdateProviderLimits?: (
    providerId: string,
    limits: ProviderLimitProfileUpdate,
  ) => Promise<void>;
  onCheckAllGeo: (profileId?: string) => Promise<GeoCheckResult[]>;
  onStartExtensionPairing: () => Promise<PairingStartResponse>;
  onRevokeHandoffClient: (clientId: string) => Promise<void>;
  onRefreshHandoffClients: () => Promise<void>;
  catalogSummary?: CatalogListResponse;
  onSyncCatalog?: (providerId?: string) => Promise<CatalogSyncResponse>;
  onToggleCatalogModel?: (
    modelId: string,
    enabled: boolean,
  ) => Promise<DiscoveredModelItem>;
  onIngestCustomProvider?: (
    body: CustomProviderIngestRequest,
  ) => Promise<CustomProviderIngestResponse>;
  onSaveProviderKeys?: (
    providerId: string,
    apiKeys: string[],
    append: boolean,
  ) => Promise<ProviderKeysStatusResponse>;
  onDeleteProviderKeySlot?: (
    providerId: string,
    keySlot: string,
  ) => Promise<ProviderKeysStatusResponse>;
  webBridgeStatus?: WebBridgeStatusResponse;
  webAdapters?: WebAdapterStatus[];
  onUpdateWebBridgeSettings?: (
    body: WebBridgeSettingsUpdateRequest,
  ) => Promise<WebBridgeStatusResponse>;
  onCheckPlaywrightReadiness?: () => Promise<WebBridgePlaywrightTransportStatus>;
  onUpsertWebAdapter?: (
    body: WebAdapterUpsertRequest,
  ) => Promise<WebAdapterStatus>;
  onPatchWebAdapter?: (
    adapterId: string,
    body: WebAdapterPatchRequest,
  ) => Promise<WebAdapterStatus>;
  onDeleteWebAdapter?: (adapterId: string) => Promise<void>;
  onTestWebAdapter?: (adapterId: string) => Promise<WebAdapterTestResponse>;
  gatewayKeysData?: GatewayKeyListResponse;
  onCreateGatewayKey?: (
    body: GatewayKeyCreateRequest,
  ) => Promise<GatewayKeyCreatedResponse>;
  onRevokeGatewayKey?: (keyId: string) => Promise<GatewayKeyInfo>;
  onRefreshGatewayKeys?: () => Promise<void>;
  localMcpInfo?: LocalMcpServerInfo;
  mcpServers?: McpServerStatus[];
  onRegisterMcpServer?: (
    body: McpServerCreateRequest,
  ) => Promise<McpServerStatus>;
  onDeleteMcpServer?: (serverId: string) => Promise<void>;
  onSyncMcpServer?: (serverId: string) => Promise<McpServerStatus>;
  onPatchMcpTool?: (
    toolId: string,
    body: McpToolPatchRequest,
  ) => Promise<McpToolInfo>;
  onCallMcpTool?: (
    body: McpToolsCallDirectRequest,
  ) => Promise<McpToolCallResult>;
  onRefreshMcpHub?: () => Promise<void>;
}

const DEFAULT_CUSTOM_WEB_RECIPE_YAML = `schema_version: "1.0"
id: "custom_chat_web"
display_name: "Custom Web Chat"
base_url: "https://example.com/chat"
origin_country: "US"
tier: "local_free"
enabled: true
antibot_strictness: "medium"
models:
  - slug: "custom-llm-web"
    display_name: "Custom LLM (Web)"
    context_length: 128000
    quality_rank: 82
selectors:
  input:
    - "textarea"
    - "div[contenteditable='true']"
  submit_button:
    - "button[type='submit']"
  stop_button:
    - "button[aria-label*='Stop']"
  response_container:
    - ".markdown-body"
    - "main article"
  new_chat_button:
    - "a[href='/']"
  captcha_indicators:
    - "iframe[src*='challenges.cloudflare.com']"
    - "#cf-turnstile"
network_intercept:
  sse_url_patterns:
    - "/api/chat/completions"
human_behavior:
  typing_mode: "paste_with_jitter"
  min_delay_ms: 140
  max_delay_ms: 420
  cooldown_between_requests_sec: 4
  max_requests_per_hour: 30`;

const GATEWAY_PROFILE_OPTIONS: GlassSelectOption<GatewayDefaultProfile>[] = [
  {
    value: "balanced",
    label: "Сбалансированный (omni/auto)",
    description: "Адаптивный выбор модели под сложность задачи",
  },
  {
    value: "eco_first",
    label: "Экономичный · Сначала бесплатные (omni/eco)",
    description: "Приоритет бесплатных API и локальных моделей",
  },
  {
    value: "quality_first",
    label: "Флагманский (omni/max)",
    description: "Максимальное качество рассуждений",
  },
  {
    value: "code",
    label: "Код-специалист (omni/code)",
    description: "Программирование для Cursor, Continue, Cline, Aider",
  },
  {
    value: "local_only",
    label: "Только локальные (Ollama / LM Studio)",
    description: "Без отправки запросов во внешние облака",
  },
];

const ARBITER_POLICY_OPTIONS: {
  id: WebBridgeArbiterPolicy;
  label: string;
  hint: string;
}[] = [
  {
    id: "auto",
    label: "Авто (выгоднее и безопаснее)",
    hint: "Бесплатный API → живое Расширение для строгого антибота → фоновый Playwright при оффлайн-браузере.",
  },
  {
    id: "prefer_extension",
    label: "Приоритет Расширения",
    hint: "Предпочитать живой браузер (MV3) с резервированием на Playwright/CDP.",
  },
  {
    id: "prefer_playwright",
    label: "Приоритет Playwright",
    hint: "Предпочитать фоновый Playwright/CDP воркер с резервированием на Расширение.",
  },
  {
    id: "api_only",
    label: "Только API",
    hint: "Отключить автоматический выбор веб-чатов (использовать только прямые и локальные API).",
  },
];

function formatCompactTokens(tokens: number): string {
  if (tokens >= 1_000_000_000) {
    return `${(tokens / 1_000_000_000).toFixed(2)}B`;
  }
  if (tokens >= 1_000_000) {
    return `${(tokens / 1_000_000).toFixed(1)}M`;
  }
  if (tokens >= 1_000) {
    return `${Math.round(tokens / 1_000)}K`;
  }
  return String(tokens);
}

function formatCtxShort(ctx: number): string {
  if (!ctx || ctx <= 0) return "—";
  if (ctx >= 1_000_000) {
    const m = ctx / 1_000_000;
    return `${Number.isInteger(m) ? m : m.toFixed(1)}M`;
  }
  return `${Math.max(1, Math.round(ctx / 1000))}K`;
}

const CONTOUR_HUMAN: Record<Contour, string> = {
  direct_api: "Direct API",
  local_runtime: "Локальный рантайм",
  cli_agent_bridge: "CLI-агент",
  web_handoff: "Web Handoff",
};

const PROXY_HUMAN: Record<ProxyPolicy, string> = {
  DIRECT: "Прямой канал",
  STATIC_PINNED_PROXY: "Фиксированный прокси",
  PROXY_POOL: "Пул прокси",
};

interface ThemeStyleCardSpec {
  id: ThemeVariant;
  name: string;
  subtitle: string;
  personal?: boolean;
  preview: Record<
    ThemeMode,
    {
      canvas: string;
      sidebar: string;
      sidebarBorder: string;
      surface: string;
      surfaceBorder: string;
      accent: string;
      textLine: string;
    }
  >;
}

const THEME_STYLE_CARDS: ThemeStyleCardSpec[] = [
  {
    id: "alabaster",
    name: "Alabaster Optics",
    subtitle: "Кристально-стальное стекло и строгий графитовый акцент",
    preview: {
      light: {
        canvas: "#E6ECF2",
        sidebar: "rgba(24,27,32,0.90)",
        sidebarBorder: "#B8C4D4",
        surface: "rgba(246,248,250,0.88)",
        surfaceBorder: "#CBD4DF",
        accent: "#2E435A",
        textLine: "#BAC4D0",
      },
      dark: {
        canvas: "#0E1116",
        sidebar: "rgba(10,12,16,0.92)",
        sidebarBorder: "#4B5D73",
        surface: "#151921",
        surfaceBorder: "#2D3644",
        accent: "#587A9E",
        textLine: "#434E5E",
      },
    },
  },
  {
    id: "smoked",
    name: "Smoked Quartz & Amber",
    subtitle: "Контраст материалов: светлый холст и дымчато-кварцевый сайдбар с медью",
    preview: {
      light: {
        canvas: "#DED6CD",
        sidebar: "rgba(38,28,24,0.88)",
        sidebarBorder: "#B56840",
        surface: "rgba(248,245,240,0.86)",
        surfaceBorder: "#CCBEB0",
        accent: "#B56840",
        textLine: "#C8BBB0",
      },
      dark: {
        canvas: "#12100E",
        sidebar: "rgba(38,33,30,0.84)",
        sidebarBorder: "#D98A42",
        surface: "#1C1916",
        surfaceBorder: "#3E342C",
        accent: "#D98A42",
        textLine: "#4F453C",
      },
    },
  },
  ...(ENABLE_PERSONAL_THEMES
    ? [
        {
          id: "apple" as ThemeVariant,
          name: "Apple Liquid Glass",
          subtitle:
            "Ультрапрозрачное преломление iOS 26 / macOS Tahoe и оптика System Blue",
          personal: true,
          preview: {
            light: {
              canvas: "#DCE8F7",
              sidebar: "rgba(255,255,255,0.68)",
              sidebarBorder: "rgba(255,255,255,0.94)",
              surface: "rgba(255,255,255,0.78)",
              surfaceBorder: "rgba(255,255,255,0.88)",
              accent: "#007AFF",
              textLine: "#9FB2CA",
            },
            dark: {
              canvas: "#0B111E",
              sidebar: "rgba(18,22,32,0.84)",
              sidebarBorder: "rgba(255,255,255,0.34)",
              surface: "rgba(24,30,44,0.82)",
              surfaceBorder: "rgba(255,255,255,0.22)",
              accent: "#0A84FF",
              textLine: "#4D5E79",
            },
          },
        },
      ]
    : []),
];

export function SettingsModal({
  open,
  activeTab,
  providers,
  quotasAnalytics,
  proxies,
  handoffClients,
  translatorStatus,
  onUpdateTranslator,
  systemPreferences,
  onUpdatePreferences,
  userProfile,
  onUpdateProfile,
  pairedDevices = [],
  onIssueDevicePairCode,
  onRevokePairedDevice,
  onClaimRemoteNode,
  savedNodes = [],
  activeNodeId = "local",
  onSwitchNode,
  onRemoveSavedNode,
  themeVariant,
  themeMode,
  onChangeThemeVariant,
  onChangeThemeMode,
  onTabChange,
  onClose,
  onToggleProvider,
  onSaveSecret,
  onDeleteSecret,
  onPingProvider,
  onResetCircuit,
  onUpdateProviderLimits,
  onCheckAllGeo,
  onStartExtensionPairing,
  onRevokeHandoffClient,
  onRefreshHandoffClients,
  catalogSummary,
  onSyncCatalog,
  onToggleCatalogModel,
  onIngestCustomProvider,
  onSaveProviderKeys,
  onDeleteProviderKeySlot,
  webBridgeStatus,
  webAdapters = [],
  onUpdateWebBridgeSettings,
  onCheckPlaywrightReadiness,
  onUpsertWebAdapter,
  onPatchWebAdapter,
  onDeleteWebAdapter,
  onTestWebAdapter,
  gatewayKeysData,
  onCreateGatewayKey,
  onRevokeGatewayKey,
  onRefreshGatewayKeys,
  localMcpInfo,
  mcpServers = [],
  onRegisterMcpServer,
  onDeleteMcpServer,
  onSyncMcpServer,
  onPatchMcpTool,
  onCallMcpTool,
  onRefreshMcpHub,
}: SettingsModalProps) {
  const [secretDrafts, setSecretDrafts] = useState<Record<string, string>>({});
  const [busyProviderId, setBusyProviderId] = useState<string | null>(null);
  const [pingResults, setPingResults] = useState<Record<string, PingResult>>(
    {},
  );
  const [geoChecking, setGeoChecking] = useState(false);
  const [geoResults, setGeoResults] = useState<GeoCheckResult[] | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pairingInfo, setPairingInfo] = useState<PairingStartResponse | null>(
    null,
  );
  const [pairingSecondsLeft, setPairingSecondsLeft] = useState<number>(0);
  const [pairingBusy, setPairingBusy] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [revokingClientId, setRevokingClientId] = useState<string | null>(null);
  const [expandedLimitsId, setExpandedLimitsId] = useState<string | null>(null);
  const [limitDrafts, setLimitDrafts] = useState<
    Record<string, ProviderLimitProfileUpdate>
  >({});
  const [savingLimitsId, setSavingLimitsId] = useState<string | null>(null);
  const [savedLimitsOkId, setSavedLimitsOkId] = useState<string | null>(null);
  const [translatorBusy, setTranslatorBusy] = useState(false);
  const [yandexKeyDraft, setYandexKeyDraft] = useState("");
  const [prefsBusy, setPrefsBusy] = useState(false);
  const [profileNameDraft, setProfileNameDraft] = useState("");
  const [profileInitialsDraft, setProfileInitialsDraft] = useState("");
  const [profileNodeDraft, setProfileNodeDraft] = useState("");
  const [profileSaving, setProfileSaving] = useState(false);
  const [devicePairInfo, setDevicePairInfo] =
    useState<DevicePairCodeResponse | null>(null);
  const [devicePairSecondsLeft, setDevicePairSecondsLeft] = useState(0);
  const [devicePairBusy, setDevicePairBusy] = useState(false);
  const [revokingDeviceId, setRevokingDeviceId] = useState<string | null>(null);
  const [remoteHostDraft, setRemoteHostDraft] = useState("");
  const [remotePortDraft, setRemotePortDraft] = useState("18470");
  const [remoteDeviceNameDraft, setRemoteDeviceNameDraft] = useState("Ноутбук");
  const [remotePairCodeDraft, setRemotePairCodeDraft] = useState("");
  const [claimingRemote, setClaimingRemote] = useState(false);
  const [remoteStatusOk, setRemoteStatusOk] = useState<string | null>(null);
  const [catalogSyncing, setCatalogSyncing] = useState(false);
  const [catalogBanner, setCatalogBanner] = useState<string | null>(null);
  const [ingestModalOpen, setIngestModalOpen] = useState(false);
  const [ingestName, setIngestName] = useState("");
  const [ingestBaseUrl, setIngestBaseUrl] = useState("");
  const [ingestKeysText, setIngestKeysText] = useState("");
  const [ingestFreeTier, setIngestFreeTier] = useState(true);
  const [ingestOrigin, setIngestOrigin] = useState<"" | OriginCountryCode>("");
  const [ingestBusy, setIngestBusy] = useState(false);
  const [multiKeyOpenByProvider, setMultiKeyOpenByProvider] = useState<
    Record<string, boolean>
  >({});
  const [expandedModelsProviderId, setExpandedModelsProviderId] = useState<
    string | null
  >(null);
  const [providerModelSearch, setProviderModelSearch] = useState<
    Record<string, string>
  >({});
  const [togglingModelId, setTogglingModelId] = useState<string | null>(null);
  const [wbSettingsBusy, setWbSettingsBusy] = useState(false);
  const [pwCheckResult, setPwCheckResult] =
    useState<WebBridgePlaywrightTransportStatus | null>(null);
  const [pwProfileOverride, setPwProfileOverride] = useState<string | null>(
    null,
  );
  const [pwCdpOverride, setPwCdpOverride] = useState<string | null>(null);
  const [pwMaxTabsOverride, setPwMaxTabsOverride] = useState<string | null>(
    null,
  );
  const [addRecipeOpen, setAddRecipeOpen] = useState(false);
  const [rawRecipeDraft, setRawRecipeDraft] = useState(
    DEFAULT_CUSTOM_WEB_RECIPE_YAML,
  );
  const [addingRecipeBusy, setAddingRecipeBusy] = useState(false);
  const [adapterBusyId, setAdapterBusyId] = useState<string | null>(null);
  const [adapterTestResults, setAdapterTestResults] = useState<
    Record<string, WebAdapterTestResponse>
  >({});
  const [gwKeyName, setGwKeyName] = useState("");
  const [gwDefaultProfile, setGwDefaultProfile] =
    useState<GatewayDefaultProfile>("balanced");
  const [gwRpmLimit, setGwRpmLimit] = useState("60");
  const [gwAllowWebBridge, setGwAllowWebBridge] = useState(false);
  const [gwCreating, setGwCreating] = useState(false);
  const [createdGatewayKey, setCreatedGatewayKey] =
    useState<GatewayKeyCreatedResponse | null>(null);
  const [revokingGatewayKeyId, setRevokingGatewayKeyId] = useState<
    string | null
  >(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [openSnippets, setOpenSnippets] = useState<Record<string, boolean>>({
    python: true,
    ide: false,
    cli: false,
  });

  // MCP Hub (Stage 7B) state
  const [mcpIdeTab, setMcpIdeTab] = useState<"cursor" | "vscode" | "antigravity">(
    "cursor",
  );
  const [mcpAddOpen, setMcpAddOpen] = useState(false);
  const [mcpName, setMcpName] = useState("");
  const [mcpTransport, setMcpTransport] = useState<McpTransport>("stdio");
  const [mcpCommandOrUrl, setMcpCommandOrUrl] = useState("");
  const [mcpArgsText, setMcpArgsText] = useState("");
  const [mcpSecretRows, setMcpSecretRows] = useState<
    { id: string; key: string; value: string }[]
  >([]);
  const [mcpMutatingText, setMcpMutatingText] = useState("");
  const [mcpSaving, setMcpSaving] = useState(false);
  const [mcpBanner, setMcpBanner] = useState<string | null>(null);
  const [syncingMcpId, setSyncingMcpId] = useState<string | null>(null);
  const [deletingMcpId, setDeletingMcpId] = useState<string | null>(null);
  const [expandedMcpServers, setExpandedMcpServers] = useState<
    Record<string, boolean>
  >({});
  const [patchingToolId, setPatchingToolId] = useState<string | null>(null);
  const [testToolTarget, setTestToolTarget] = useState<{
    serverId: string;
    toolName: string;
    toolId?: string | null;
  } | null>(null);
  const [testArgsDraft, setTestArgsDraft] = useState("{}");
  const [testCallBusy, setTestCallBusy] = useState(false);
  const [testCallResult, setTestCallResult] =
    useState<McpToolCallResult | null>(null);

  const liveCatalogCounters = useMemo(() => {
    let provTotal = 0;
    let provFree = 0;
    for (const p of providers) {
      if (p.id === "mock" || p.id === "mock_cli") continue;
      for (const m of p.models) {
        provTotal += 1;
        if (m.is_free || m.cost_tier === "local_free") {
          provFree += 1;
        }
      }
    }
    return {
      totalModels: Math.max(
        provTotal,
        catalogSummary?.total_catalog_models ?? 0,
      ),
      freeModels: Math.max(
        provFree,
        catalogSummary?.available_free_models ?? 0,
      ),
      freeTokensPool: catalogSummary?.available_free_tokens_pool ?? 0,
    };
  }, [catalogSummary, providers]);

  const mcpServerSnippetText = useMemo(() => {
    const endpoint =
      localMcpInfo?.tailscale_http_endpoints?.[0] ??
      localMcpInfo?.http_endpoint ??
      "http://127.0.0.1:18470/mcp";
    const keyPlaceholder = createdGatewayKey?.api_key ?? "<SK_OMNI_API_KEY>";
    const rawFromServer = localMcpInfo?.ide_snippets?.[mcpIdeTab];
    if (rawFromServer) {
      return rawFromServer.replace("<SK_OMNI_API_KEY>", keyPlaceholder);
    }
    if (mcpIdeTab === "vscode") {
      return JSON.stringify(
        {
          servers: {
            "omniai-hub": {
              type: "http",
              url: endpoint,
              headers: { Authorization: `Bearer ${keyPlaceholder}` },
            },
          },
        },
        null,
        2,
      );
    }
    if (mcpIdeTab === "antigravity") {
      return JSON.stringify(
        {
          mcpServers: {
            "omniai-hub": {
              serverUrl: endpoint,
              headers: { Authorization: `Bearer ${keyPlaceholder}` },
            },
          },
        },
        null,
        2,
      );
    }
    return JSON.stringify(
      {
        mcpServers: {
          "omniai-hub": {
            url: endpoint,
            headers: { Authorization: `Bearer ${keyPlaceholder}` },
          },
        },
      },
      null,
      2,
    );
  }, [createdGatewayKey, localMcpInfo, mcpIdeTab]);

  useEffect(() => {
    if (!userProfile) return;
    setProfileNameDraft(userProfile.display_name);
    setProfileInitialsDraft(userProfile.avatar_initials);
    setProfileNodeDraft(userProfile.node_name);
  }, [userProfile]);

  useEffect(() => {
    if (!open || !devicePairInfo) return;
    const expiresMs = Date.parse(devicePairInfo.expires_at);
    const tick = () => {
      if (Number.isNaN(expiresMs)) {
        setDevicePairSecondsLeft(0);
        return;
      }
      setDevicePairSecondsLeft(
        Math.max(0, Math.ceil((expiresMs - Date.now()) / 1000)),
      );
    };
    tick();
    const timer = window.setInterval(tick, 500);
    return () => window.clearInterval(timer);
  }, [open, devicePairInfo]);

  useEffect(() => {
    if (!open) return;
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [open, onClose]);

  useEffect(() => {
    if (!open || !pairingInfo) return;
    const expiresMs = Date.parse(pairingInfo.expires_at);
    const tick = () => {
      if (Number.isNaN(expiresMs)) {
        setPairingSecondsLeft(0);
        return;
      }
      const left = Math.max(0, Math.ceil((expiresMs - Date.now()) / 1000));
      setPairingSecondsLeft(left);
    };
    const timer = window.setInterval(tick, 250);
    return () => window.clearInterval(timer);
  }, [open, pairingInfo]);

  if (!open) return null;

  const handleSaveKey = async (providerId: string, appendMode = false) => {
    const raw = secretDrafts[providerId] ?? "";
    const lines = raw
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (lines.length === 0) return;
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      if (onSaveProviderKeys && (lines.length > 1 || appendMode)) {
        await onSaveProviderKeys(providerId, lines, appendMode);
      } else {
        await onSaveSecret(providerId, lines.join("\n"));
      }
      setSecretDrafts((prev) => ({ ...prev, [providerId]: "" }));
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка сохранения ключей",
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleRemoveKeySlot = async (providerId: string, keySlot: string) => {
    if (!onDeleteProviderKeySlot) return;
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      await onDeleteProviderKeySlot(providerId, keySlot);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка удаления слота ключа",
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleSyncCatalogClick = async () => {
    if (!onSyncCatalog) return;
    setCatalogSyncing(true);
    setActionError(null);
    setCatalogBanner(null);
    try {
      const res = await onSyncCatalog();
      setCatalogBanner(
        `Синхронизировано каналов: ${res.synced_providers} · В каталоге: ${res.total_discovered} мод. · Бесплатных: ${res.available_free_models}`,
      );
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка синхронизации каталога",
      );
    } finally {
      setCatalogSyncing(false);
    }
  };

  const handleIngestSubmit = async () => {
    if (!onIngestCustomProvider) return;
    const cleanName = ingestName.trim();
    const cleanUrl = ingestBaseUrl.trim();
    if (!cleanName || !cleanUrl) {
      setActionError("Укажите название провайдера и Base URL");
      return;
    }
    const keys = ingestKeysText
      .split(/\r?\n/)
      .map((k) => k.trim())
      .filter(Boolean);
    setIngestBusy(true);
    setActionError(null);
    try {
      const res = await onIngestCustomProvider({
        name: cleanName,
        base_url: cleanUrl,
        api_keys: keys,
        is_free_tier: ingestFreeTier,
        origin_country: ingestOrigin || null,
      });
      setCatalogBanner(
        `Подключён «${res.provider.display_name}»: импортировано ${res.imported_models_count} мод. (${res.free_models_count} free), активных ключей: ${res.active_keys_count}`,
      );
      setIngestName("");
      setIngestBaseUrl("");
      setIngestKeysText("");
      setIngestModalOpen(false);
    } catch (err) {
      setActionError(
        err instanceof Error
          ? err.message
          : "Ошибка подключения OpenAI-совместимого URL",
      );
    } finally {
      setIngestBusy(false);
    }
  };

  const handleToggleModelItem = async (modelId: string, enabled: boolean) => {
    if (!onToggleCatalogModel) return;
    setTogglingModelId(modelId);
    setActionError(null);
    try {
      await onToggleCatalogModel(modelId, enabled);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка переключения модели",
      );
    } finally {
      setTogglingModelId(null);
    }
  };

  const handleDeleteKey = async (providerId: string) => {
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      await onDeleteSecret(providerId);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка удаления ключа",
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handlePing = async (providerId: string) => {
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      const res = await onPingProvider(providerId);
      setPingResults((prev) => ({ ...prev, [providerId]: res }));
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка проверки соединения",
      );
    } finally {
      setBusyProviderId(null);
    }
  };

  const handleSaveLimits = async (
    providerId: string,
    draft: ProviderLimitProfileUpdate,
  ) => {
    if (!onUpdateProviderLimits) return;
    setSavingLimitsId(providerId);
    setActionError(null);
    setSavedLimitsOkId(null);
    try {
      await onUpdateProviderLimits(providerId, draft);
      setSavedLimitsOkId(providerId);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка сохранения лимитов",
      );
    } finally {
      setSavingLimitsId(null);
    }
  };

  const handleCheckGeo = async (profileId?: string) => {
    setGeoChecking(true);
    setActionError(null);
    try {
      const results = await onCheckAllGeo(profileId);
      setGeoResults(results);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка проверки прокси",
      );
    } finally {
      setGeoChecking(false);
    }
  };

  const handleStartPairing = async () => {
    setPairingBusy(true);
    setActionError(null);
    setCopiedCode(false);
    try {
      const started = await onStartExtensionPairing();
      setPairingInfo(started);
      setPairingSecondsLeft(started.ttl_seconds);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка генерации кода сопряжения",
      );
    } finally {
      setPairingBusy(false);
    }
  };

  const handleCopyCode = async () => {
    if (!pairingInfo?.pairing_code) return;
    try {
      await navigator.clipboard.writeText(pairingInfo.pairing_code);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      setActionError("Не удалось скопировать код в буфер обмена");
    }
  };

  const handleRevokeClient = async (clientId: string) => {
    setRevokingClientId(clientId);
    setActionError(null);
    try {
      await onRevokeHandoffClient(clientId);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка отзыва расширения",
      );
    } finally {
      setRevokingClientId(null);
    }
  };

  const handleCopyText = async (copyKey: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(copyKey);
      window.setTimeout(() => {
        setCopiedId((prev) => (prev === copyKey ? null : prev));
      }, 1800);
    } catch {
      setActionError("Не удалось скопировать в буфер обмена");
    }
  };

  const handleCreateGatewayKeyClick = async () => {
    if (!onCreateGatewayKey) return;
    const cleanName = gwKeyName.trim();
    if (!cleanName) {
      setActionError("Укажите имя клиента для внешнего API-ключа");
      return;
    }
    const parsedRpm = Number.parseInt(gwRpmLimit, 10);
    const rpmLimit = Number.isFinite(parsedRpm)
      ? Math.max(0, Math.min(10000, parsedRpm))
      : 60;
    setGwCreating(true);
    setActionError(null);
    try {
      const created = await onCreateGatewayKey({
        name: cleanName,
        default_profile: gwDefaultProfile,
        rpm_limit: rpmLimit,
        allow_web_bridge: gwAllowWebBridge,
      });
      setCreatedGatewayKey(created);
      setGwKeyName("");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка создания ключа шлюза",
      );
    } finally {
      setGwCreating(false);
    }
  };

  const handleRevokeGatewayKeyClick = async (keyId: string) => {
    if (!onRevokeGatewayKey) return;
    setRevokingGatewayKeyId(keyId);
    setActionError(null);
    try {
      await onRevokeGatewayKey(keyId);
      setCreatedGatewayKey((prev) => (prev?.id === keyId ? null : prev));
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка отзыва API-ключа",
      );
    } finally {
      setRevokingGatewayKeyId(null);
    }
  };

  const gatewayKeys = gatewayKeysData?.items ?? [];
  const activeGatewayKeysCount = gatewayKeys.filter((k) => !k.is_revoked).length;
  const gatewayBaseUrl =
    gatewayKeysData?.base_url ?? "http://127.0.0.1:18470/v1";
  const tailscaleGatewayUrls = gatewayKeysData?.tailscale_base_urls ?? [];
  const snippetApiKey = createdGatewayKey?.api_key ?? "sk-omni-ВАШ_КЛЮЧ";

  const gatewaySnippets: {
    id: string;
    title: string;
    subtitle: string;
    code: string;
  }[] = [
    {
      id: "python",
      title: "Python (openai SDK)",
      subtitle: "Drop-in замена OpenAI Python SDK с поддержкой streaming и tools",
      code: `from openai import OpenAI

client = OpenAI(
    base_url="${gatewayBaseUrl}",
    api_key="${snippetApiKey}",
)

stream = client.chat.completions.create(
    model="omni/auto",  # или omni/eco, omni/max, omni/code, openrouter/...
    messages=[{"role": "user", "content": "Проверь архитектуру модуля"}],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta.content or ""
    print(delta, end="", flush=True)`,
    },
    {
      id: "ide",
      title: "Cursor / VS Code (Continue / Cline)",
      subtitle: "Настройка OpenAI-Compatible провайдера в IDE-агентах",
      code: `// Cursor: Settings -> Models -> OpenAI API Key + Override OpenAI Base URL
// VS Code Cline: API Provider = OpenAI Compatible
{
  "baseUrl": "${gatewayBaseUrl}",
  "apiKey": "${snippetApiKey}",
  "model": "omni/code"
}

# Continue (~/.continue/config.yaml)
models:
  - name: OmniAI Hub Code
    provider: openai
    model: omni/code
    apiBase: ${gatewayBaseUrl}
    apiKey: ${snippetApiKey}`,
    },
    {
      id: "cli",
      title: "Aider / curl",
      subtitle: "Подключение CLI-агентов и прямая проверка через curl",
      code: `# PowerShell (Aider)
$env:OPENAI_API_BASE = "${gatewayBaseUrl}"
$env:OPENAI_API_KEY = "${snippetApiKey}"
aider --model openai/omni/code

# curl проверка /v1/chat/completions
curl ${gatewayBaseUrl}/chat/completions \\
  -H "Authorization: Bearer ${snippetApiKey}" \\
  -H "Content-Type: application/json" \\
  -d "{\\"model\\":\\"omni/eco\\",\\"messages\\":[{\\"role\\":\\"user\\",\\"content\\":\\"Hello\\"}]}"`,
    },
  ];

  const externalMcpServers = mcpServers.filter((s) => s.direction === "client");

  const applyMcpPreset = (
    preset: "filesystem" | "github" | "fetch" | "sqlite",
  ) => {
    setActionError(null);
    setMcpBanner(null);
    setMcpAddOpen(true);
    if (preset === "filesystem") {
      setMcpName("filesystem");
      setMcpTransport("stdio");
      setMcpCommandOrUrl("npx");
      setMcpArgsText("-y @modelcontextprotocol/server-filesystem C:/dev");
      setMcpSecretRows([]);
      setMcpMutatingText("write_file, edit_file, create_directory, move_file");
    } else if (preset === "github") {
      setMcpName("github");
      setMcpTransport("stdio");
      setMcpCommandOrUrl("npx");
      setMcpArgsText("-y @modelcontextprotocol/server-github");
      setMcpSecretRows([
        {
          id: "gh-token",
          key: "GITHUB_PERSONAL_ACCESS_TOKEN",
          value: "",
        },
      ]);
      setMcpMutatingText(
        "create_issue, create_pull_request, push_files, merge_pull_request",
      );
    } else if (preset === "fetch") {
      setMcpName("fetch");
      setMcpTransport("stdio");
      setMcpCommandOrUrl("uvx");
      setMcpArgsText("mcp-server-fetch");
      setMcpSecretRows([]);
      setMcpMutatingText("");
    } else {
      setMcpName("sqlite");
      setMcpTransport("stdio");
      setMcpCommandOrUrl("uvx");
      setMcpArgsText("mcp-server-sqlite --db-path C:/dev/data.db");
      setMcpSecretRows([]);
      setMcpMutatingText("write_query, create_table");
    }
  };

  const handleSaveNewMcpServer = async () => {
    if (!onRegisterMcpServer) return;
    if (!mcpName.trim() || !mcpCommandOrUrl.trim()) {
      setActionError("Укажите имя и команду (или URL) MCP-сервера.");
      return;
    }
    setActionError(null);
    setMcpBanner(null);
    setMcpSaving(true);
    try {
      const parsedArgs = mcpArgsText
        .split(/\r?\n|\s+/)
        .map((a) => a.trim())
        .filter(Boolean);
      const parsedMutating = mcpMutatingText
        .split(/[,\r\n]+/)
        .map((m) => m.trim())
        .filter(Boolean);
      const secretMap: Record<string, string> = {};
      for (const row of mcpSecretRows) {
        const k = row.key.trim();
        const v = row.value.trim();
        if (k && v) {
          secretMap[k] = v;
        }
      }
      const created = await onRegisterMcpServer({
        name: mcpName.trim(),
        transport: mcpTransport,
        command_or_url: mcpCommandOrUrl.trim(),
        args: mcpTransport === "stdio" ? parsedArgs : [],
        env: mcpTransport === "stdio" ? secretMap : {},
        headers: mcpTransport !== "stdio" ? secretMap : {},
        mutating_tools: parsedMutating,
      });
      setMcpAddOpen(false);
      setMcpName("");
      setMcpCommandOrUrl("");
      setMcpArgsText("");
      setMcpSecretRows([]);
      setMcpMutatingText("");
      setExpandedMcpServers((prev) => ({ ...prev, [created.id]: true }));
      setMcpBanner(
        `MCP-сервер «${created.name}» добавлен. Секреты сохранены в SecretVault.`,
      );
      if (onSyncMcpServer) {
        setSyncingMcpId(created.id);
        try {
          const synced = await onSyncMcpServer(created.id);
          setMcpBanner(
            `MCP-сервер «${synced.name}» подключён: найдено ${synced.tools_count} инструментов.`,
          );
        } finally {
          setSyncingMcpId(null);
        }
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setMcpSaving(false);
    }
  };

  const handleSyncMcpClick = async (serverId: string) => {
    if (!onSyncMcpServer) return;
    setActionError(null);
    setMcpBanner(null);
    setSyncingMcpId(serverId);
    try {
      const synced = await onSyncMcpServer(serverId);
      setExpandedMcpServers((prev) => ({ ...prev, [serverId]: true }));
      if (synced.health_status === "CONNECTED") {
        setMcpBanner(
          `Синхронизирован «${synced.name}»: доступно ${synced.tools_count} инструментов.`,
        );
      } else {
        setActionError(
          synced.last_error ||
            `Не удалось синхронизировать MCP-сервер «${synced.name}».`,
        );
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncingMcpId(null);
    }
  };

  const handleDeleteMcpClick = async (serverId: string) => {
    if (!onDeleteMcpServer) return;
    setActionError(null);
    setMcpBanner(null);
    setDeletingMcpId(serverId);
    try {
      await onDeleteMcpServer(serverId);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setDeletingMcpId(null);
    }
  };

  const handleToggleMcpToolFlag = async (
    tool: McpToolInfo,
    patch: McpToolPatchRequest,
  ) => {
    if (!onPatchMcpTool || !tool.id) return;
    setActionError(null);
    setPatchingToolId(tool.id);
    try {
      await onPatchMcpTool(tool.id, patch);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setPatchingToolId(null);
    }
  };

  const handleRunTestMcpCall = async () => {
    if (!onCallMcpTool || !testToolTarget) return;
    setActionError(null);
    setTestCallBusy(true);
    setTestCallResult(null);
    try {
      let parsedArgs: Record<string, unknown> = {};
      if (testArgsDraft.trim()) {
        const parsed = JSON.parse(testArgsDraft) as unknown;
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          parsedArgs = parsed as Record<string, unknown>;
        } else {
          throw new Error("Аргументы должны быть JSON-объектом {}.");
        }
      }
      const res = await onCallMcpTool(
        testToolTarget.toolId
          ? { tool_id: testToolTarget.toolId, arguments: parsedArgs }
          : {
              server_id: testToolTarget.serverId,
              tool_name: testToolTarget.toolName,
              arguments: parsedArgs,
            },
      );
      setTestCallResult(res);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setTestCallBusy(false);
    }
  };

  const tabs: {
    id: SettingsTab;
    label: string;
    icon: typeof KeyRound;
    count?: number;
  }[] = [
    {
      id: "providers",
      label: "Провайдеры и ключи",
      icon: KeyRound,
      count: providers.length,
    },
    {
      id: "proxies",
      label: "Прокси и Geo-Drift",
      icon: Globe,
      count: proxies.length,
    },
    {
      id: "extension",
      label: "Веб-мост (Контур D)",
      icon: Puzzle,
      count:
        webAdapters.length > 0
          ? webAdapters.filter((a) => a.enabled).length
          : handoffClients.length,
    },
    {
      id: "openai_gateway",
      label: "Внешний API (OpenAI)",
      icon: Plug,
      count: activeGatewayKeysCount > 0 ? activeGatewayKeysCount : undefined,
    },
    {
      id: "mcp_hub",
      label: "MCP Hub",
      icon: Server,
      count:
        externalMcpServers.length > 0 ? externalMcpServers.length : undefined,
    },
    {
      id: "profile",
      label: "Профиль и синхронизация",
      icon: UserCheck,
      count: savedNodes.length > 0 ? savedNodes.length + 1 : undefined,
    },
    {
      id: "appearance",
      label: "Внешний вид",
      icon: Palette,
    },
  ];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1C1510]/40 p-4 backdrop-blur-md"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-modal-title"
        className="glass-modal flex max-h-[86vh] w-full max-w-4xl flex-col overflow-hidden rounded-[26px] text-hub-text"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#B8A898]/30 px-6 py-4">
          <div>
            <h2
              id="settings-modal-title"
              className="text-sm font-semibold tracking-tight text-hub-text"
            >
              Настройки шлюза и интерфейса
            </h2>
            <p className="mt-0.5 text-xs text-hub-textMuted">
              Ключи провайдеров хранятся локально в Windows Credential Manager и
              не передаются в браузер.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть настройки"
            className="topbar-glass-pill tactile-btn rounded-full p-1.5 text-hub-textSecondary hover:text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B56840]/35"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Segmented Tabs */}
        <div className="border-b border-[#B8A898]/25 px-6 py-2.5">
          <div
            role="tablist"
            aria-label="Разделы настроек"
            className="glass-segmented inline-flex flex-wrap gap-1 rounded-2xl p-1"
          >
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onTabChange(tab.id)}
                  className={`tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B56840]/35 ${
                    active
                      ? "glass-segmented-tab-active"
                      : "text-hub-textSecondary hover:text-hub-text"
                  }`}
                >
                  <Icon
                    className={`h-3.5 w-3.5 ${
                      active ? "text-[#8C4A28]" : "text-hub-textMuted"
                    }`}
                  />
                  <span>{tab.label}</span>
                  {tab.count !== undefined && (
                    <span
                      className={`tabular-nums rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                        active
                          ? "bg-[rgba(181,104,64,0.14)] text-[#8C4A28]"
                          : "bg-white/45 text-hub-textMuted"
                      }`}
                    >
                      {tab.count}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {actionError && (
          <div className="border-b border-hub-err/25 bg-hub-errBg/90 px-6 py-2 text-xs text-hub-err">
            {actionError}
          </div>
        )}

        {/* Body (strictly mutually exclusive per activeTab) */}
        <div className="flex-1 overflow-y-auto bg-transparent p-6">
          {activeTab === "providers" && (
            <div className="space-y-4">
              {/* Stage 6A: Dynamic 500+ Model Catalog Sync & 1-Click Auto-Ingest */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]">
                        <Database className="h-4 w-4" />
                      </span>
                      <h3 className="text-xs font-semibold text-hub-text">
                        Динамический каталог нейросетей и бесплатный пул
                      </h3>
                      <span className="tabular-nums rounded-full border border-[#B56840]/35 bg-[rgba(181,104,64,0.12)] px-2.5 py-0.5 text-[11px] font-semibold text-[#8C4A28]">
                        Найдено моделей: {liveCatalogCounters.totalModels} ·
                        Бесплатных: {liveCatalogCounters.freeModels}
                      </span>
                      {liveCatalogCounters.freeTokensPool > 0 && (
                        <span className="tabular-nums rounded-full border border-hub-ok/30 bg-hub-okBg px-2.5 py-0.5 text-[11px] font-semibold text-hub-ok">
                          Бесплатный пул:{" "}
                          {formatCompactTokens(
                            liveCatalogCounters.freeTokensPool,
                          )}{" "}
                          ток.
                        </span>
                      )}
                    </div>
                    <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-hub-textMuted">
                      Авто-дискавери <code className="font-mono">/v1/models</code>{" "}
                      и <code className="font-mono">/api/tags</code> по OpenRouter
                      (<code className="font-mono">:free</code>), Groq, Cerebras,
                      SambaNova, NVIDIA NIM, Hugging Face, GitHub Models, Mistral,
                      Together, DeepInfra, Chutes, Ollama и LM Studio.
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={catalogSyncing || !onSyncCatalog}
                      onClick={() => void handleSyncCatalogClick()}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${
                          catalogSyncing ? "animate-spin" : ""
                        }`}
                      />
                      <span>
                        {catalogSyncing
                          ? "Синхронизация..."
                          : "Синхронизировать каталог (500+ моделей)"}
                      </span>
                    </button>

                    <button
                      type="button"
                      onClick={() => setIngestModalOpen((prev) => !prev)}
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs font-medium text-hub-text"
                    >
                      <Plus className="h-3.5 w-3.5 text-[#8C4A28]" />
                      <span>+ Подключить OpenAI-совместимый URL</span>
                    </button>
                  </div>
                </div>

                {catalogBanner && (
                  <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-hub-ok/30 bg-hub-okBg/90 px-3 py-2 text-xs text-hub-ok">
                    <div className="flex items-center gap-2">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                      <span>{catalogBanner}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setCatalogBanner(null)}
                      aria-label="Скрыть уведомление каталога"
                      className="rounded-full p-0.5 hover:bg-black/5"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}

                {ingestModalOpen && (
                  <div className="mt-3.5 rounded-2xl border border-[#B56840]/35 bg-white/55 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-xs font-semibold text-hub-text">
                        1-клик Auto-Ingest OpenAI-совместимого провайдера
                      </div>
                      <button
                        type="button"
                        onClick={() => setIngestModalOpen(false)}
                        className="rounded-full p-1 text-hub-textMuted hover:bg-black/5 hover:text-hub-text"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                      <label className="flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary">
                        <span>Название провайдера</span>
                        <input
                          type="text"
                          value={ingestName}
                          onChange={(e) => setIngestName(e.target.value)}
                          placeholder="Напр.: Chutes Multi-Key / Local vLLM"
                          className="glass-input rounded-xl px-3 py-1.5 text-xs text-hub-text"
                        />
                      </label>

                      <label className="flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary">
                        <span>Base URL (проверяется через GET /models)</span>
                        <input
                          type="url"
                          value={ingestBaseUrl}
                          onChange={(e) => setIngestBaseUrl(e.target.value)}
                          placeholder="https://llm.chutes.ai/v1 или http://127.0.0.1:8000/v1"
                          className="glass-input rounded-xl px-3 py-1.5 font-mono text-xs text-hub-text"
                        />
                      </label>
                    </div>

                    <label className="mt-3 flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary">
                      <span>
                        Пачка API-ключей (построчно, сохраняются в SecretVault)
                      </span>
                      <textarea
                        rows={3}
                        value={ingestKeysText}
                        onChange={(e) => setIngestKeysText(e.target.value)}
                        placeholder={"sk-key-1...\nsk-key-2...\nsk-key-3..."}
                        className="glass-input rounded-xl px-3 py-2 font-mono text-xs text-hub-text placeholder:text-hub-textMuted"
                      />
                    </label>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex flex-wrap items-center gap-4">
                        <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-hub-text">
                          <GlassCheckbox
                            checked={ingestFreeTier}
                            disabled={ingestBusy}
                            onChange={(checked) => setIngestFreeTier(checked)}
                            ariaLabel="Пометить все модели провайдера как бесплатный тир"
                          />
                          <span>Бесплатный пул (is_free_tier)</span>
                        </label>

                        <label className="flex items-center gap-1.5 text-xs text-hub-textSecondary">
                          <span>Регион:</span>
                          <select
                            value={ingestOrigin}
                            onChange={(e) =>
                              setIngestOrigin(
                                e.target.value as "" | OriginCountryCode,
                              )
                            }
                            className="glass-input rounded-lg px-2 py-1 text-xs text-hub-text"
                          >
                            <option value="">Авто по модели</option>
                            <option value="US">US</option>
                            <option value="CN">CN</option>
                            <option value="EU">EU</option>
                            <option value="RU">RU</option>
                            <option value="LOCAL">LOCAL</option>
                          </select>
                        </label>
                      </div>

                      <button
                        type="button"
                        disabled={
                          ingestBusy ||
                          !ingestName.trim() ||
                          !ingestBaseUrl.trim()
                        }
                        onClick={() => void handleIngestSubmit()}
                        className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                      >
                        <Server className="h-3.5 w-3.5" />
                        <span>
                          {ingestBusy
                            ? "Проверка /models..."
                            : "Проверить и импортировать"}
                        </span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
              {translatorStatus && onUpdateTranslator && (
                <div className="glass-inner-card rounded-[20px] p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]">
                          <Languages className="h-4 w-4" />
                        </span>
                        <h3 className="text-xs font-semibold text-hub-text">
                          Перевод промптов RU ⇄ EN (Code-Safe)
                        </h3>
                      </div>
                      <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-hub-textMuted">
                        Блоки кода, инлайн-код, URL, пути к файлам, ключи JSON и
                        теги @skill/@obsidian/@file маскируются перед переводом и
                        возвращаются без искажений. GigaChat и YandexGPT
                        пропускаются автоматически.
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center gap-3">
                      <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-hub-text">
                        <GlassCheckbox
                          checked={translatorStatus.enabled}
                          disabled={translatorBusy}
                          onChange={(checked) => {
                            setTranslatorBusy(true);
                            setActionError(null);
                            void onUpdateTranslator({ enabled: checked })
                              .catch((err) =>
                                setActionError(
                                  err instanceof Error
                                    ? err.message
                                    : String(err),
                                ),
                              )
                              .finally(() => setTranslatorBusy(false));
                          }}
                          ariaLabel="Включить автоперевод RU-EN по умолчанию"
                        />
                        <span>Автоперевод RU → EN</span>
                      </label>

                      <label
                        className={`flex items-center gap-2 text-xs font-medium ${
                          translatorStatus.enabled
                            ? "cursor-pointer text-hub-text"
                            : "cursor-not-allowed text-hub-textMuted opacity-65"
                        }`}
                      >
                        <GlassCheckbox
                          checked={translatorStatus.round_trip}
                          disabled={translatorBusy || !translatorStatus.enabled}
                          onChange={(checked) => {
                            setTranslatorBusy(true);
                            setActionError(null);
                            void onUpdateTranslator({ round_trip: checked })
                              .catch((err) =>
                                setActionError(
                                  err instanceof Error
                                    ? err.message
                                    : String(err),
                                ),
                              )
                              .finally(() => setTranslatorBusy(false));
                          }}
                          ariaLabel="Включить полный круг RU-EN-RU"
                        />
                        <span>Полный круг RU → EN → RU</span>
                      </label>
                    </div>
                  </div>

                  {/* Triple engine tactile card switcher */}
                  <div className="mt-3.5 grid grid-cols-1 gap-3 md:grid-cols-3">
                    {/* 1. External Google / Yandex Translate */}
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() => {
                        if (
                          translatorBusy ||
                          translatorStatus.engine === "external"
                        ) {
                          return;
                        }
                        setTranslatorBusy(true);
                        setActionError(null);
                        void onUpdateTranslator({ engine: "external" })
                          .catch((err) =>
                            setActionError(
                              err instanceof Error ? err.message : String(err),
                            ),
                          )
                          .finally(() => setTranslatorBusy(false));
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          if (
                            !translatorBusy &&
                            translatorStatus.engine !== "external"
                          ) {
                            setTranslatorBusy(true);
                            void onUpdateTranslator({
                              engine: "external",
                            }).finally(() => setTranslatorBusy(false));
                          }
                        }
                      }}
                      className={`tactile-card cursor-pointer rounded-2xl p-3 text-left transition ${
                        translatorStatus.engine === "external"
                          ? "border-[#B56840]/60 bg-[rgba(255,250,244,0.88)] ring-2 ring-[#B56840]/25"
                          : "border-[#B8A898]/40 bg-white/45 hover:bg-white/65"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-hub-text">
                          <Globe className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Google / Yandex Translate</span>
                        </div>
                        {translatorStatus.engine === "external" && (
                          <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-b from-[#D9956E] to-[#B56840] text-[#1C100A]">
                            <Check className="h-3 w-3" strokeWidth={2.5} />
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] leading-snug text-hub-textMuted">
                        Облачный переводчик с мягким офлайн-фолбэком при потере
                        сети.
                      </p>

                      <div
                        className="mt-2.5 flex items-center gap-1.5"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {(["google", "yandex"] as const).map((sub) => {
                          const subActive =
                            translatorStatus.external_provider === sub;
                          return (
                            <button
                              key={sub}
                              type="button"
                              disabled={translatorBusy}
                              onClick={() => {
                                setTranslatorBusy(true);
                                setActionError(null);
                                void onUpdateTranslator({
                                  engine: "external",
                                  external_provider: sub,
                                })
                                  .catch((err) =>
                                    setActionError(
                                      err instanceof Error
                                        ? err.message
                                        : String(err),
                                    ),
                                  )
                                  .finally(() => setTranslatorBusy(false));
                              }}
                              className={`tactile-btn rounded-lg px-2 py-1 text-[10px] font-medium transition ${
                                subActive
                                  ? "bg-[#9E522A] text-white"
                                  : "border border-[#B8A898]/40 bg-white/75 text-hub-textSecondary hover:bg-white"
                              }`}
                            >
                              {sub === "google" ? "Google" : "Yandex"}
                            </button>
                          );
                        })}
                      </div>

                      {translatorStatus.external_provider === "yandex" && (
                        <div
                          className="mt-2 flex items-center gap-1.5"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="password"
                            value={yandexKeyDraft}
                            onChange={(e) => setYandexKeyDraft(e.target.value)}
                            placeholder={
                              translatorStatus.has_yandex_key
                                ? "Ключ Yandex в Keyring"
                                : "Yandex API-ключ (опц.)"
                            }
                            className="glass-input min-w-0 flex-1 rounded-lg px-2 py-1 font-mono text-[10px] text-hub-text"
                          />
                          <button
                            type="button"
                            disabled={translatorBusy || !yandexKeyDraft.trim()}
                            onClick={() => {
                              const clean = yandexKeyDraft.trim();
                              if (!clean) return;
                              setTranslatorBusy(true);
                              void onUpdateTranslator({
                                yandex_api_key: clean,
                              })
                                .then(() => setYandexKeyDraft(""))
                                .finally(() => setTranslatorBusy(false));
                            }}
                            className="tactile-btn rounded-lg bg-[#9E522A] px-2 py-1 text-[10px] font-medium text-white disabled:opacity-45"
                          >
                            Key
                          </button>
                        </div>
                      )}
                    </div>

                    {/* 2. Offline CPU Translator */}
                    <button
                      type="button"
                      disabled={translatorBusy}
                      onClick={() => {
                        if (translatorStatus.engine === "offline_cpu") return;
                        setTranslatorBusy(true);
                        setActionError(null);
                        void onUpdateTranslator({ engine: "offline_cpu" })
                          .catch((err) =>
                            setActionError(
                              err instanceof Error ? err.message : String(err),
                            ),
                          )
                          .finally(() => setTranslatorBusy(false));
                      }}
                      className={`tactile-card rounded-2xl p-3 text-left transition ${
                        translatorStatus.engine === "offline_cpu"
                          ? "border-[#B56840]/60 bg-[rgba(255,250,244,0.88)] ring-2 ring-[#B56840]/25"
                          : "border-[#B8A898]/40 bg-white/45 hover:bg-white/65"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-hub-text">
                          <Cpu className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Офлайн переводчик (CPU)</span>
                        </div>
                        {translatorStatus.engine === "offline_cpu" && (
                          <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-b from-[#D9956E] to-[#B56840] text-[#1C100A]">
                            <Check className="h-3 w-3" strokeWidth={2.5} />
                          </span>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] leading-snug text-hub-textMuted">
                        Приватный перевод на устройстве без отправки данных в
                        сеть (Argos / Opus-MT).
                      </p>
                      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                        <span
                          title={translatorStatus.offline_cpu_status}
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                            translatorStatus.offline_cpu_ready
                              ? "bg-hub-okBg text-hub-ok"
                              : "bg-hub-warnBg text-hub-warn"
                          }`}
                        >
                          {translatorStatus.offline_cpu_ready
                            ? "Готов локально"
                            : "Локальный адаптер"}
                        </span>
                        <span className="text-[10px] text-hub-textMuted">
                          {translatorStatus.offline_cpu_status}
                        </span>
                      </div>
                    </button>

                    {/* 3. Reserved Local LLM Slot */}
                    <button
                      type="button"
                      disabled
                      aria-disabled="true"
                      className="tactile-card cursor-not-allowed rounded-2xl border-[#B8A898]/35 bg-[#EFE8DF]/55 p-3 text-left opacity-70"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-hub-textSecondary">
                          <Lock className="h-3.5 w-3.5 text-hub-textMuted" />
                          <span>Локальная нейронка</span>
                        </div>
                        <span className="rounded-full bg-[#EAE3DA] px-2 py-0.5 text-[10px] font-medium text-hub-textSecondary">
                          В разработке
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] leading-snug text-hub-textMuted">
                        Зарезервированный слот для встроенной компактной
                        модели перевода.
                      </p>
                      <div className="mt-2.5 inline-flex items-center gap-1 rounded-full border border-[#B8A898]/40 bg-white/60 px-2 py-0.5 text-[10px] font-medium text-hub-textMuted">
                        Нет подключения
                      </div>
                    </button>
                  </div>
                </div>
              )}

              {systemPreferences && onUpdatePreferences && (
                <div className="glass-inner-card rounded-[20px] p-4">
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="flex items-start gap-2.5">
                      <span className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]">
                        <Sparkles className="h-3.5 w-3.5" />
                      </span>
                      <div className="min-w-0 flex-1">
                        <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-hub-text">
                          <GlassCheckbox
                            checked={systemPreferences.auto_megaprompt_short_complex}
                            disabled={prefsBusy}
                            onChange={(checked) => {
                              setPrefsBusy(true);
                              setActionError(null);
                              void onUpdatePreferences({
                                auto_megaprompt_short_complex: checked,
                              })
                                .catch((err) =>
                                  setActionError(
                                    err instanceof Error
                                      ? err.message
                                      : String(err),
                                  ),
                                )
                                .finally(() => setPrefsBusy(false));
                            }}
                            ariaLabel="Авто-мегапромпт для сложных коротких задач"
                          />
                          <span>Авто-мегапромпт для сложных коротких задач</span>
                        </label>
                        <p className="mt-1 text-[11px] leading-snug text-hub-textMuted">
                          При сложности ≥ 4 и коротком запросе (до 160 симв.)
                          шлюз сам запустит 2-шаговый Промпт-архитектор. Ручной
                          запуск — через <code className="font-mono">@megaprompt</code>.
                        </p>
                      </div>
                    </div>

                    <div className="flex items-start gap-2.5">
                      <span className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-emerald-600/30 bg-emerald-500/15 text-emerald-700">
                        <ShieldCheck className="h-3.5 w-3.5" />
                      </span>
                      <div className="min-w-0 flex-1 space-y-2">
                        <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-hub-text">
                          <GlassCheckbox
                            checked={systemPreferences.dlp_enabled}
                            disabled={prefsBusy}
                            onChange={(checked) => {
                              setPrefsBusy(true);
                              setActionError(null);
                              void onUpdatePreferences({ dlp_enabled: checked })
                                .catch((err) =>
                                  setActionError(
                                    err instanceof Error
                                      ? err.message
                                      : String(err),
                                  ),
                                )
                                .finally(() => setPrefsBusy(false));
                            }}
                            ariaLabel="Включить DLP-маскировку секретов"
                          />
                          <span>DLP Secret Scrubber (защита от утечек)</span>
                        </label>
                        <label
                          className={`flex items-center gap-2 text-[11px] font-medium ${
                            systemPreferences.dlp_enabled
                              ? "cursor-pointer text-hub-textSecondary"
                              : "cursor-not-allowed text-hub-textMuted opacity-60"
                          }`}
                        >
                          <GlassCheckbox
                            checked={
                              systemPreferences.dlp_allow_paid_zero_retention
                            }
                            disabled={prefsBusy || !systemPreferences.dlp_enabled}
                            onChange={(checked) => {
                              setPrefsBusy(true);
                              setActionError(null);
                              void onUpdatePreferences({
                                dlp_allow_paid_zero_retention: checked,
                              })
                                .catch((err) =>
                                  setActionError(
                                    err instanceof Error
                                      ? err.message
                                      : String(err),
                                  ),
                                )
                                .finally(() => setPrefsBusy(false));
                            }}
                            ariaLabel="Пропускать DLP для платных Zero-Retention API"
                          />
                          <span>
                            Пропускать DLP для платных Zero-Retention API (локальные модели Контура B всегда без масок)
                          </span>
                        </label>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {providers.map((prov) => {
                const draft = secretDrafts[prov.id] ?? "";
                const ping = pingResults[prov.id];
                const isBusy = busyProviderId === prov.id;
                const supportsSecret =
                  prov.contour === "direct_api" && prov.id !== "mock";

                return (
                  <div
                    key={prov.id}
                    className="glass-inner-card rounded-[18px] p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-3">
                        <GlassCheckbox
                          checked={prov.enabled}
                          onChange={(checked) =>
                            void onToggleProvider(prov.id, checked)
                          }
                          ariaLabel={`Включить провайдера ${prov.display_name}`}
                          title="Включить или отключить провайдера"
                        />
                        <div>
                          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold text-hub-text">
                            <span>{prov.display_name}</span>
                            <span
                              title={`Технический контур: ${prov.contour}`}
                              className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2 py-0.5 text-[11px] font-normal text-hub-textSecondary"
                            >
                              {CONTOUR_HUMAN[prov.contour]}
                            </span>
                            <span
                              title={`Политика прокси: ${prov.proxy_policy}`}
                              className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2 py-0.5 text-[11px] font-normal text-hub-textSecondary"
                            >
                              {PROXY_HUMAN[prov.proxy_policy]}
                              {prov.geo_pin_country
                                ? ` · ${prov.geo_pin_country}`
                                : ""}
                            </span>
                          </div>
                          <div
                            title={
                              prov.base_url ??
                              prov.runtime_endpoint ??
                              "Локальный адаптер"
                            }
                            className="mt-0.5 truncate font-mono text-[11px] text-hub-textMuted"
                          >
                            {prov.base_url ??
                              prov.runtime_endpoint ??
                              "Локальный адаптер"}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {prov.circuit_state !== "CLOSED" && (
                          <button
                            type="button"
                            onClick={() => void onResetCircuit(prov.id)}
                            className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-warn/30 bg-hub-warnBg px-2.5 py-1.5 text-xs font-medium text-hub-warn hover:opacity-90"
                          >
                            <RotateCcw className="h-3 w-3" />
                            <span>Сбросить паузу ({prov.circuit_state})</span>
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handlePing(prov.id)}
                          className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Activity className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Проверить соединение</span>
                        </button>
                      </div>
                    </div>

                    {supportsSecret &&
                      (() => {
                        const keyPool = prov.key_pool ?? [];
                        const totalKeys =
                          prov.total_key_count ??
                          (keyPool.length > 0
                            ? keyPool.length
                            : prov.has_secret
                              ? 1
                              : 0);
                        const activeKeys =
                          prov.active_key_count ??
                          (keyPool.length > 0
                            ? keyPool.filter((k) => k.is_active).length
                            : prov.has_secret
                              ? 1
                              : 0);
                        const isMultiOpen = Boolean(
                          multiKeyOpenByProvider[prov.id],
                        );

                        return (
                          <div className="mt-3 space-y-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className={`tabular-nums rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                                  activeKeys > 0
                                    ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                                    : totalKeys > 0
                                      ? "border-hub-warn/30 bg-hub-warnBg text-hub-warn"
                                      : "border-[#B8A898]/40 bg-[#EAE3DA]/70 text-hub-textMuted"
                                }`}
                              >
                                {totalKeys > 0
                                  ? activeKeys === totalKeys
                                    ? `Активно ключей: ${activeKeys}`
                                    : `Активно ключей: ${activeKeys} / ${totalKeys}`
                                  : "Ключ не задан"}
                              </span>

                              {!isMultiOpen && (
                                <input
                                  type="password"
                                  value={draft}
                                  onChange={(e) =>
                                    setSecretDrafts((prev) => ({
                                      ...prev,
                                      [prov.id]: e.target.value,
                                    }))
                                  }
                                  placeholder={
                                    totalKeys > 0
                                      ? "Новый API-ключ для добавления или замены..."
                                      : "Вставьте API-ключ..."
                                  }
                                  className="glass-input min-w-[200px] flex-1 rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
                                />
                              )}

                              <button
                                type="button"
                                onClick={() =>
                                  setMultiKeyOpenByProvider((prev) => ({
                                    ...prev,
                                    [prov.id]: !isMultiOpen,
                                  }))
                                }
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs font-medium text-hub-text"
                              >
                                <KeyRound className="h-3.5 w-3.5 text-[#8C4A28]" />
                                <span>
                                  {isMultiOpen
                                    ? "Одиночный ввод"
                                    : "+ Пачка ключей"}
                                </span>
                              </button>

                              {!isMultiOpen && (
                                <>
                                  {totalKeys > 0 && onSaveProviderKeys && (
                                    <button
                                      type="button"
                                      disabled={!draft.trim() || isBusy}
                                      onClick={() =>
                                        void handleSaveKey(prov.id, true)
                                      }
                                      className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-45"
                                    >
                                      + В пул
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    disabled={!draft.trim() || isBusy}
                                    onClick={() =>
                                      void handleSaveKey(prov.id, false)
                                    }
                                    className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                                  >
                                    Сохранить в Keyring
                                  </button>
                                </>
                              )}

                              {prov.has_secret && (
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => void handleDeleteKey(prov.id)}
                                  title="Удалить все ключи провайдера из Windows Credential Manager"
                                  className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1.5 text-xs font-medium text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                  <span>Очистить</span>
                                </button>
                              )}
                            </div>

                            {keyPool.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5">
                                {keyPool.map((slot) => (
                                  <span
                                    key={slot.key_slot}
                                    title={
                                      slot.cooldown_until
                                        ? `Cooldown до ${slot.cooldown_until}`
                                        : slot.last_error_code ?? "Готов к ротации"
                                    }
                                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] font-medium ${
                                      slot.is_active
                                        ? "border-hub-ok/25 bg-hub-okBg/80 text-hub-ok"
                                        : "border-hub-warn/30 bg-hub-warnBg text-hub-warn"
                                    }`}
                                  >
                                    <span>
                                      {slot.key_slot}:{" "}
                                      {slot.is_active ? "OK" : slot.state}
                                    </span>
                                    {onDeleteProviderKeySlot && (
                                      <button
                                        type="button"
                                        disabled={isBusy}
                                        onClick={() =>
                                          void handleRemoveKeySlot(
                                            prov.id,
                                            slot.key_slot,
                                          )
                                        }
                                        aria-label={`Удалить слот ${slot.key_slot}`}
                                        className="rounded-full p-0.5 hover:bg-black/10"
                                      >
                                        <X className="h-2.5 w-2.5" />
                                      </button>
                                    )}
                                  </span>
                                ))}
                              </div>
                            )}

                            {isMultiOpen && (
                              <div className="rounded-xl border border-[#B8A898]/40 bg-white/50 p-3">
                                <textarea
                                  rows={3}
                                  value={draft}
                                  onChange={(e) =>
                                    setSecretDrafts((prev) => ({
                                      ...prev,
                                      [prov.id]: e.target.value,
                                    }))
                                  }
                                  placeholder={
                                    "Вставьте несколько API-ключей построчно (по одному на строку):\nsk-key-1...\nsk-key-2...\nsk-key-3..."
                                  }
                                  className="glass-input w-full rounded-xl px-3 py-2 font-mono text-xs text-hub-text placeholder:text-hub-textMuted"
                                />
                                <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-[10px] text-hub-textMuted">
                                    При 429 Rate Limit или исчерпании квоты шлюз
                                    мгновенно переключится на следующий ключ пула.
                                  </span>
                                  <div className="flex items-center gap-2">
                                    {totalKeys > 0 && (
                                      <button
                                        type="button"
                                        disabled={!draft.trim() || isBusy}
                                        onClick={() =>
                                          void handleSaveKey(prov.id, true)
                                        }
                                        className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1 text-xs font-medium text-hub-text disabled:opacity-45"
                                      >
                                        Добавить к пулу ({totalKeys})
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      disabled={!draft.trim() || isBusy}
                                      onClick={() =>
                                        void handleSaveKey(prov.id, false)
                                      }
                                      className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1 text-xs disabled:opacity-45"
                                    >
                                      Заменить пул в Keyring
                                    </button>
                                  </div>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })()}

                    {ping && (
                      <div
                        className={`mt-2.5 flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${
                          ping.ok
                            ? "border-hub-ok/25 bg-hub-okBg/90 text-hub-ok"
                            : "border-hub-err/25 bg-hub-errBg/90 text-hub-err"
                        }`}
                      >
                        {ping.ok ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 shrink-0" />
                        )}
                        <span className="tabular-nums">
                          <strong>{ping.health}</strong> ({ping.latency_ms} мс)
                          {ping.egress_country
                            ? ` · Выход: ${ping.egress_country} (${ping.egress_ip ?? "—"})`
                            : ""}
                          {" — "}
                          {ping.detail}
                        </span>
                      </div>
                    )}

                    {onUpdateProviderLimits &&
                      (() => {
                        const qStatus = quotasAnalytics?.providers.find(
                          (q) => q.provider_id === prov.id,
                        );
                        const baseLimits: ProviderLimitProfileUpdate =
                          limitDrafts[prov.id] ?? {
                            limit_5h_tokens:
                              qStatus?.limits.limit_5h_tokens ?? 0,
                            limit_7d_tokens:
                              qStatus?.limits.limit_7d_tokens ?? 0,
                            limit_30d_tokens:
                              qStatus?.limits.limit_30d_tokens ?? 0,
                            rpm_limit: qStatus?.limits.rpm_limit ?? 0,
                            rpd_requests: qStatus?.limits.rpd_requests ?? 0,
                          };
                        const isLimitsOpen = expandedLimitsId === prov.id;
                        const cappedWindows = (qStatus?.windows ?? []).filter(
                          (w) => w.limit > 0,
                        );

                        return (
                          <div className="mt-2.5 border-t border-[#B8A898]/25 pt-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                                <span className="font-medium text-hub-textSecondary">
                                  Скользящие лимиты:
                                </span>
                                {cappedWindows.length === 0 ? (
                                  <span className="text-hub-textMuted">
                                    Без ограничений (∞)
                                  </span>
                                ) : (
                                  cappedWindows.map((w) => (
                                    <span
                                      key={w.window_key}
                                      className={`tabular-nums rounded-full border px-2 py-0.5 font-mono ${
                                        w.exhausted
                                          ? "quota-window-pill-exhausted"
                                          : "quota-window-pill"
                                      }`}
                                    >
                                      {w.window_key}:{" "}
                                      {Math.round(w.pct_remaining ?? 100)}% ост.
                                    </span>
                                  ))
                                )}
                              </div>

                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedLimitsId(
                                    isLimitsOpen ? null : prov.id,
                                  )
                                }
                                className="topbar-glass-pill tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium text-hub-text"
                              >
                                {isLimitsOpen
                                  ? "Скрыть лимиты"
                                  : "Лимиты 5ч / 7д / 30д"}
                              </button>
                            </div>

                            {isLimitsOpen && (
                              <div className="mt-2.5 rounded-xl border border-[#B8A898]/35 bg-white/45 p-3">
                                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5">
                                  {(
                                    [
                                      {
                                        key: "limit_5h_tokens",
                                        label: "5ч (ток.)",
                                      },
                                      {
                                        key: "limit_7d_tokens",
                                        label: "7д (ток.)",
                                      },
                                      {
                                        key: "limit_30d_tokens",
                                        label: "30д (ток.)",
                                      },
                                      {
                                        key: "rpm_limit",
                                        label: "RPM (1м)",
                                      },
                                      {
                                        key: "rpd_requests",
                                        label: "RPD (24ч)",
                                      },
                                    ] as const
                                  ).map((fld) => (
                                    <label
                                      key={fld.key}
                                      className="flex flex-col gap-1 text-[10px] text-hub-textSecondary"
                                    >
                                      <span>{fld.label}</span>
                                      <input
                                        type="number"
                                        min={0}
                                        value={baseLimits[fld.key]}
                                        onChange={(e) => {
                                          const num = Math.max(
                                            0,
                                            Number.parseInt(
                                              e.target.value || "0",
                                              10,
                                            ) || 0,
                                          );
                                          setLimitDrafts((prev) => ({
                                            ...prev,
                                            [prov.id]: {
                                              ...baseLimits,
                                              [fld.key]: num,
                                            },
                                          }));
                                        }}
                                        className="glass-input tabular-nums rounded-lg px-2 py-1 font-mono text-xs text-hub-text"
                                      />
                                    </label>
                                  ))}
                                </div>

                                <div className="mt-2.5 flex items-center justify-between gap-2">
                                  <span className="text-[10px] text-hub-textMuted">
                                    Значение 0 отключает лимит (∞).{" "}
                                    {savedLimitsOkId === prov.id && (
                                      <strong className="text-hub-ok">
                                        Сохранено!
                                      </strong>
                                    )}
                                  </span>
                                  <button
                                    type="button"
                                    disabled={savingLimitsId === prov.id}
                                    onClick={() =>
                                      void handleSaveLimits(prov.id, baseLimits)
                                    }
                                    className="btn-amber-glass tactile-btn rounded-lg px-3 py-1 text-[11px] disabled:opacity-50"
                                  >
                                    {savingLimitsId === prov.id
                                      ? "Сохранение..."
                                      : "Сохранить лимиты"}
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })()}

                    {/* Stage 6A: Collapsible Discovered Models List with Enable/Disable Toggles */}
                    {prov.models.length > 0 &&
                      (() => {
                        const isModelsOpen =
                          expandedModelsProviderId === prov.id;
                        const enabledCount = prov.models.filter(
                          (m) => m.enabled,
                        ).length;
                        const freeCount = prov.models.filter(
                          (m) => m.is_free || m.cost_tier === "local_free",
                        ).length;
                        const searchVal = (
                          providerModelSearch[prov.id] ?? ""
                        )
                          .trim()
                          .toLowerCase();
                        const filteredModels = searchVal
                          ? prov.models.filter(
                              (m) =>
                                m.display_name
                                  .toLowerCase()
                                  .includes(searchVal) ||
                                m.model_slug
                                  .toLowerCase()
                                  .includes(searchVal) ||
                                (m.origin_country ?? "")
                                  .toLowerCase()
                                  .includes(searchVal),
                            )
                          : prov.models;
                        const displayedModels = filteredModels.slice(0, 80);

                        return (
                          <div className="mt-2.5 border-t border-[#B8A898]/25 pt-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-hub-textSecondary">
                                <span>
                                  Модели в каталоге:{" "}
                                  <strong className="tabular-nums text-hub-text">
                                    {enabledCount} / {prov.models.length}
                                  </strong>
                                </span>
                                {freeCount > 0 && (
                                  <span className="tabular-nums rounded-full border border-hub-ok/30 bg-hub-okBg px-2 py-0.5 text-[10px] font-semibold text-hub-ok">
                                    FREE: {freeCount}
                                  </span>
                                )}
                              </div>

                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedModelsProviderId(
                                    isModelsOpen ? null : prov.id,
                                  )
                                }
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium text-hub-text"
                              >
                                <span>
                                  {isModelsOpen
                                    ? "Скрыть модели"
                                    : `Модели (${prov.models.length})`}
                                </span>
                                {isModelsOpen ? (
                                  <ChevronUp className="h-3.5 w-3.5" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5" />
                                )}
                              </button>
                            </div>

                            {isModelsOpen && (
                              <div className="mt-2.5 rounded-xl border border-[#B8A898]/35 bg-white/45 p-3">
                                {prov.models.length > 6 && (
                                  <div className="mb-2 flex items-center gap-2 rounded-lg border border-[#B8A898]/40 bg-white/80 px-2.5 py-1">
                                    <Search className="h-3.5 w-3.5 text-hub-textMuted" />
                                    <input
                                      type="text"
                                      value={providerModelSearch[prov.id] ?? ""}
                                      onChange={(e) =>
                                        setProviderModelSearch((prev) => ({
                                          ...prev,
                                          [prov.id]: e.target.value,
                                        }))
                                      }
                                      placeholder={`Фильтр по ${prov.models.length} моделям ${prov.display_name}...`}
                                      className="w-full bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                                    />
                                  </div>
                                )}

                                <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
                                  {displayedModels.map((mod) => {
                                    const isModFree = Boolean(
                                      mod.is_free ||
                                        mod.cost_tier === "local_free",
                                    );
                                    return (
                                      <div
                                        key={mod.id}
                                        className="flex items-center justify-between gap-2 rounded-lg border border-[#B8A898]/25 bg-white/65 px-2.5 py-1.5 text-xs"
                                      >
                                        <div className="flex min-w-0 items-center gap-2">
                                          <GlassCheckbox
                                            checked={mod.enabled}
                                            disabled={
                                              togglingModelId === mod.id ||
                                              !onToggleCatalogModel
                                            }
                                            onChange={(checked) =>
                                              void handleToggleModelItem(
                                                mod.id,
                                                checked,
                                              )
                                            }
                                            ariaLabel={`Переключить модель ${mod.display_name}`}
                                          />
                                          <div className="min-w-0">
                                            <div className="flex items-center gap-1.5">
                                              <span className="truncate font-medium text-hub-text">
                                                {mod.display_name}
                                              </span>
                                              {isModFree && (
                                                <span className="shrink-0 rounded-full border border-hub-ok/30 bg-hub-okBg px-1.5 py-0.2 font-mono text-[9px] font-bold text-hub-ok">
                                                  FREE
                                                </span>
                                              )}
                                            </div>
                                            <div className="truncate font-mono text-[10px] text-hub-textMuted">
                                              {mod.model_slug}
                                            </div>
                                          </div>
                                        </div>

                                        <div className="flex shrink-0 items-center gap-1.5 font-mono text-[10px]">
                                          {mod.origin_country && (
                                            <span className="rounded border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-1.5 py-0.5 text-hub-textSecondary">
                                              {mod.origin_country}
                                            </span>
                                          )}
                                          <span className="tabular-nums rounded border border-[#B8A898]/35 bg-white/80 px-1.5 py-0.5 text-hub-textSecondary">
                                            {formatCtxShort(mod.context_window)}
                                          </span>
                                          {mod.avg_ttft_ms &&
                                          mod.avg_ttft_ms > 0 ? (
                                            <span className="tabular-nums rounded border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-1.5 py-0.5 text-[#8C4A28]">
                                              {Math.round(mod.avg_ttft_ms)}мс
                                            </span>
                                          ) : null}
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>

                                {filteredModels.length >
                                  displayedModels.length && (
                                  <div className="mt-2 text-center text-[10px] text-hub-textMuted">
                                    Показано {displayedModels.length} из{" "}
                                    {filteredModels.length} моделей — используйте
                                    фильтр выше
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })()}
                  </div>
                );
              })}
            </div>
          )}

          {activeTab === "proxies" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="max-w-xl text-xs text-hub-textSecondary">
                  Контроль Geo-Drift гарантирует, что запросы к провайдерам с
                  географическими ограничениями не уйдут без совпадения страны
                  выхода.
                </p>
                <button
                  type="button"
                  disabled={geoChecking}
                  onClick={() => void handleCheckGeo()}
                  className="btn-amber-glass tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Globe className="h-3.5 w-3.5" />
                  <span>
                    {geoChecking ? "Проверка..." : "Проверить все прокси"}
                  </span>
                </button>
              </div>

              {proxies.map((px) => (
                <div
                  key={px.id}
                  className="glass-inner-card rounded-[18px] p-4 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2 font-semibold text-hub-text">
                        <span>{px.name}</span>
                        <span
                          title={`Политика: ${px.proxy_policy}`}
                          className="rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/70 px-2 py-0.5 text-[11px] font-normal text-hub-textSecondary"
                        >
                          {PROXY_HUMAN[px.proxy_policy]}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-hub-textMuted">
                        {px.proxy_policy === "DIRECT"
                          ? "Прямое соединение без системных переменных прокси"
                          : px.proxy_policy === "PROXY_POOL"
                            ? `Нод в пуле: ${px.pool_nodes_count}`
                            : `${px.scheme ?? "socks5h"}://${px.host ?? "?"}:${px.port ?? "?"}`}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                          px.is_healthy
                            ? "bg-hub-okBg text-hub-ok"
                            : "bg-hub-errBg text-hub-err"
                        }`}
                      >
                        {px.is_healthy ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <ShieldAlert className="h-3 w-3" />
                        )}
                        <span>
                          {px.is_healthy ? "Исправен" : "Ошибка / Geo-блок"}
                        </span>
                      </span>
                      <button
                        type="button"
                        disabled={geoChecking}
                        onClick={() => void handleCheckGeo(px.id)}
                        className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1 text-xs font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        Проверить
                      </button>
                    </div>
                  </div>
                  {(px.expected_country ||
                    px.last_egress_country ||
                    px.last_egress_ip) && (
                    <div className="mt-2 font-mono text-[11px] text-hub-textMuted">
                      Ожидаемая страна: {px.expected_country ?? "—"} · Последний
                      IP: {px.last_egress_ip ?? "—"} (
                      {px.last_egress_country ?? "—"})
                    </div>
                  )}
                </div>
              ))}

              {geoResults && (
                <div className="glass-code-surface rounded-[18px] p-4 text-xs">
                  <div className="mb-1.5 font-semibold text-hub-text">
                    Результаты последней проверки
                  </div>
                  <ul className="space-y-1 font-mono text-[11px]">
                    {geoResults.map((r) => (
                      <li
                        key={r.proxy_profile_id}
                        className={r.is_healthy ? "text-hub-ok" : "text-hub-err"}
                      >
                        {r.proxy_profile_id}: {r.is_healthy ? "OK" : "FAIL"} ·
                        страна {r.actual_country ?? "—"} (ожидалась{" "}
                        {r.expected_country ?? "—"}) · {r.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          {activeTab === "extension" && (
            <div className="space-y-4">
              {/* 1. Dual Transport Status Panel: MV3 Extension + Playwright/CDP Worker */}
              <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
                {/* Transport A: Browser Extension */}
                <div className="glass-inner-card rounded-[18px] p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <Puzzle className="h-4 w-4 text-[#8C4A28]" />
                        <h3 className="text-xs font-semibold text-hub-text">
                          Браузерное расширение (MV3)
                        </h3>
                      </div>
                      <p className="mt-1 text-[11px] text-hub-textMuted">
                        Живой браузер пользователя с минимальным риском антибота,
                        перехватом SSE и DOM fallback.
                      </p>
                    </div>
                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                        webBridgeStatus?.extension.online
                          ? "bg-hub-okBg text-hub-ok"
                          : "bg-[#EAE3DA]/80 text-hub-textMuted"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          webBridgeStatus?.extension.online
                            ? "bg-hub-ok"
                            : "bg-hub-textMuted"
                        }`}
                      />
                      <span>
                        {webBridgeStatus?.extension.online
                          ? "Онлайн"
                          : "Оффлайн"}
                      </span>
                    </span>
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px] text-hub-textSecondary">
                    <span className="rounded-lg border border-[#B8A898]/35 bg-white/40 px-2.5 py-1 font-mono">
                      Активных WS:{" "}
                      {webBridgeStatus?.extension.connected_clients ?? 0}
                    </span>
                    <span className="rounded-lg border border-[#B8A898]/35 bg-white/40 px-2.5 py-1 font-mono">
                      Сопряжено:{" "}
                      {webBridgeStatus?.extension.paired_clients ??
                        handoffClients.filter((c) => !c.is_revoked).length}
                    </span>
                  </div>
                </div>

                {/* Transport B: Background Playwright/CDP Worker */}
                <div className="glass-inner-card rounded-[18px] p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <Laptop className="h-4 w-4 text-[#8C4A28]" />
                        <h3 className="text-xs font-semibold text-hub-text">
                          Фоновый Playwright/CDP воркер
                        </h3>
                      </div>
                      <p className="mt-1 text-[11px] text-hub-textMuted">
                        Автономный воркер с локальным профилем Chromium или
                        внешним CDP-портом (работает даже по Tailscale).
                      </p>
                    </div>

                    <div className="flex items-center gap-2">
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          (pwCheckResult ?? webBridgeStatus?.playwright)?.ready
                            ? "bg-hub-okBg text-hub-ok"
                            : (pwCheckResult ?? webBridgeStatus?.playwright)
                                  ?.installed
                              ? "bg-hub-warnBg text-hub-warn"
                              : "bg-[#EAE3DA]/80 text-hub-textMuted"
                        }`}
                      >
                        {(pwCheckResult ?? webBridgeStatus?.playwright)?.ready
                          ? "Готов"
                          : (pwCheckResult ?? webBridgeStatus?.playwright)
                                ?.installed
                            ? "Выключен"
                            : "Не установлен"}
                      </span>

                      {onUpdateWebBridgeSettings && (
                        <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-hub-text">
                          <GlassCheckbox
                            checked={Boolean(
                              webBridgeStatus?.settings.playwright_enabled,
                            )}
                            disabled={wbSettingsBusy}
                            onChange={(checked) => {
                              setWbSettingsBusy(true);
                              setActionError(null);
                              void onUpdateWebBridgeSettings({
                                playwright_enabled: checked,
                              })
                                .catch((err) =>
                                  setActionError(
                                    err instanceof Error
                                      ? err.message
                                      : String(err),
                                  ),
                                )
                                .finally(() => setWbSettingsBusy(false));
                            }}
                            ariaLabel="Включить фоновый Playwright/CDP воркер"
                          />
                          <span>Вкл</span>
                        </label>
                      )}
                    </div>
                  </div>

                  <div className="mt-3 space-y-2 text-xs">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <div className="sm:col-span-2">
                        <label className="mb-0.5 block text-[10px] font-medium text-hub-textMuted">
                          Путь профиля Chromium (user_data_dir)
                        </label>
                        <input
                          type="text"
                          value={
                            pwProfileOverride ??
                            webBridgeStatus?.settings
                              .playwright_user_data_dir ??
                            ""
                          }
                          onChange={(e) => setPwProfileOverride(e.target.value)}
                          placeholder="%LOCALAPPDATA%\OmniAIHub\browser_profile"
                          className="glass-input w-full rounded-xl px-2.5 py-1 font-mono text-[11px]"
                        />
                      </div>
                      <div>
                        <label className="mb-0.5 block text-[10px] font-medium text-hub-textMuted">
                          Внешний CDP URL (опц.)
                        </label>
                        <input
                          type="text"
                          value={
                            pwCdpOverride ??
                            webBridgeStatus?.settings.playwright_cdp_url ??
                            ""
                          }
                          onChange={(e) => setPwCdpOverride(e.target.value)}
                          placeholder="http://127.0.0.1:9222"
                          className="glass-input w-full rounded-xl px-2.5 py-1 font-mono text-[11px]"
                        />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <div
                          role="group"
                          aria-label="Режим окна Playwright"
                          className="glass-segmented inline-flex rounded-xl p-0.5 text-[11px]"
                        >
                          <button
                            type="button"
                            disabled={
                              wbSettingsBusy || !onUpdateWebBridgeSettings
                            }
                            onClick={() => {
                              if (!onUpdateWebBridgeSettings) return;
                              setWbSettingsBusy(true);
                              void onUpdateWebBridgeSettings({
                                playwright_headless: false,
                              }).finally(() => setWbSettingsBusy(false));
                            }}
                            className={`rounded-lg px-2.5 py-1 font-medium ${
                              !webBridgeStatus?.settings.playwright_headless
                                ? "glass-segmented-tab-active text-hub-text"
                                : "text-hub-textMuted"
                            }`}
                          >
                            Headed
                          </button>
                          <button
                            type="button"
                            disabled={
                              wbSettingsBusy || !onUpdateWebBridgeSettings
                            }
                            onClick={() => {
                              if (!onUpdateWebBridgeSettings) return;
                              setWbSettingsBusy(true);
                              void onUpdateWebBridgeSettings({
                                playwright_headless: true,
                              }).finally(() => setWbSettingsBusy(false));
                            }}
                            className={`rounded-lg px-2.5 py-1 font-medium ${
                              webBridgeStatus?.settings.playwright_headless
                                ? "glass-segmented-tab-active text-hub-text"
                                : "text-hub-textMuted"
                            }`}
                          >
                            Headless
                          </button>
                        </div>

                        <label className="inline-flex items-center gap-1 text-[11px] text-hub-textSecondary">
                          <span>Вкладок:</span>
                          <input
                            type="number"
                            min={1}
                            max={8}
                            value={
                              pwMaxTabsOverride ??
                              String(
                                webBridgeStatus?.settings
                                  .playwright_max_concurrent_tabs ?? 2,
                              )
                            }
                            onChange={(e) =>
                              setPwMaxTabsOverride(e.target.value)
                            }
                            className="glass-input w-12 rounded-lg px-1.5 py-0.5 text-center font-mono text-[11px]"
                          />
                        </label>
                      </div>

                      <div className="flex items-center gap-1.5">
                        {onUpdateWebBridgeSettings &&
                          (pwProfileOverride !== null ||
                            pwCdpOverride !== null ||
                            pwMaxTabsOverride !== null) && (
                            <button
                              type="button"
                              disabled={wbSettingsBusy}
                              onClick={() => {
                                setWbSettingsBusy(true);
                                setActionError(null);
                                void onUpdateWebBridgeSettings({
                                  playwright_user_data_dir:
                                    pwProfileOverride ?? undefined,
                                  playwright_cdp_url:
                                    pwCdpOverride ?? undefined,
                                  playwright_max_concurrent_tabs:
                                    pwMaxTabsOverride !== null
                                      ? Math.max(
                                          1,
                                          Math.min(
                                            8,
                                            Number.parseInt(
                                              pwMaxTabsOverride,
                                              10,
                                            ) || 2,
                                          ),
                                        )
                                      : undefined,
                                })
                                  .then(() => {
                                    setPwProfileOverride(null);
                                    setPwCdpOverride(null);
                                    setPwMaxTabsOverride(null);
                                  })
                                  .catch((err) =>
                                    setActionError(
                                      err instanceof Error
                                        ? err.message
                                        : String(err),
                                    ),
                                  )
                                  .finally(() => setWbSettingsBusy(false));
                              }}
                              className="btn-amber-glass tactile-btn rounded-xl px-2.5 py-1 text-[11px]"
                            >
                              Сохранить
                            </button>
                          )}

                        {onCheckPlaywrightReadiness && (
                          <button
                            type="button"
                            disabled={wbSettingsBusy}
                            onClick={() => {
                              setWbSettingsBusy(true);
                              setActionError(null);
                              void onCheckPlaywrightReadiness()
                                .then((res) => setPwCheckResult(res))
                                .catch((err) =>
                                  setActionError(
                                    err instanceof Error
                                      ? err.message
                                      : String(err),
                                  ),
                                )
                                .finally(() => setWbSettingsBusy(false));
                            }}
                            className="topbar-glass-pill tactile-btn rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text"
                          >
                            Проверить готовность
                          </button>
                        )}
                      </div>
                    </div>

                    {(pwCheckResult ?? webBridgeStatus?.playwright) && (
                      <div className="rounded-xl border border-[#B8A898]/30 bg-white/40 px-2.5 py-1.5 font-mono text-[10px] text-hub-textSecondary">
                        {(pwCheckResult ?? webBridgeStatus?.playwright)?.detail}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* 2. ChannelArbiter Policy Selector */}
              <div className="glass-inner-card rounded-[18px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Политика Арбитра выбора канала (ChannelArbiter)
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Все промпты перед отправкой в веб-мост обязательно проходят
                      через DLP Secret Scrubber и Code-Safe автоперевод RU ⇄ EN.
                    </p>
                  </div>
                </div>

                <div
                  role="radiogroup"
                  aria-label="Политика Арбитра выбора канала"
                  className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4"
                >
                  {ARBITER_POLICY_OPTIONS.map((opt) => {
                    const currentPolicy =
                      webBridgeStatus?.settings.arbiter_policy ?? "auto";
                    const selected = currentPolicy === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        disabled={wbSettingsBusy || !onUpdateWebBridgeSettings}
                        onClick={() => {
                          if (!onUpdateWebBridgeSettings) return;
                          setWbSettingsBusy(true);
                          setActionError(null);
                          void onUpdateWebBridgeSettings({
                            arbiter_policy: opt.id,
                          })
                            .catch((err) =>
                              setActionError(
                                err instanceof Error
                                  ? err.message
                                  : String(err),
                              ),
                            )
                            .finally(() => setWbSettingsBusy(false));
                        }}
                        className={`tactile-btn flex flex-col justify-between rounded-2xl border p-3 text-left transition ${
                          selected
                            ? "border-[#8C4A28]/55 bg-[rgba(181,104,64,0.14)] shadow-sm"
                            : "border-[#B8A898]/35 bg-white/35 hover:bg-white/55"
                        }`}
                      >
                        <div className="text-xs font-semibold text-hub-text">
                          {opt.label}
                        </div>
                        <div className="mt-1 text-[10px] leading-snug text-hub-textMuted">
                          {opt.hint}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 3. Declarative Site Adapters List + Add YAML/JSON Recipe */}
              <div className="glass-inner-card rounded-[18px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Подключённые Site Adapters ({webAdapters.length})
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Декларативные рецепты веб-чатов (
                      <code className="font-mono">configs/web_adapters/*.yaml</code>{" "}
                      и пользовательские рецепты) со строгой валидацией по{" "}
                      <code className="font-mono">web-adapter.schema.json</code>.
                    </p>
                  </div>

                  {onUpsertWebAdapter && (
                    <button
                      type="button"
                      onClick={() => setAddRecipeOpen((prev) => !prev)}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      <span>+ Добавить рецепт YAML/JSON</span>
                    </button>
                  )}
                </div>

                {addRecipeOpen && onUpsertWebAdapter && (
                  <div className="mt-3 rounded-2xl border border-[#B56840]/35 bg-white/55 p-3.5">
                    <div className="mb-2 flex items-center justify-between">
                      <span className="text-xs font-semibold text-hub-text">
                        Новый декларативный рецепт веб-чата (YAML или JSON)
                      </span>
                      <button
                        type="button"
                        onClick={() => setAddRecipeOpen(false)}
                        className="rounded-full p-1 text-hub-textMuted hover:bg-black/5"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <textarea
                      rows={11}
                      value={rawRecipeDraft}
                      onChange={(e) => setRawRecipeDraft(e.target.value)}
                      className="glass-input w-full rounded-xl p-3 font-mono text-[11px] leading-relaxed text-hub-text"
                    />
                    <div className="mt-2.5 flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setAddRecipeOpen(false)}
                        className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1.5 text-xs text-hub-textSecondary"
                      >
                        Отмена
                      </button>
                      <button
                        type="button"
                        disabled={addingRecipeBusy || !rawRecipeDraft.trim()}
                        onClick={() => {
                          setAddingRecipeBusy(true);
                          setActionError(null);
                          void onUpsertWebAdapter({
                            raw_recipe: rawRecipeDraft,
                          })
                            .then(() => {
                              setAddRecipeOpen(false);
                            })
                            .catch((err) =>
                              setActionError(
                                err instanceof Error
                                  ? err.message
                                  : String(err),
                              ),
                            )
                            .finally(() => setAddingRecipeBusy(false));
                        }}
                        className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:opacity-50"
                      >
                        {addingRecipeBusy
                          ? "Проверка схемы..."
                          : "Валидировать и добавить"}
                      </button>
                    </div>
                  </div>
                )}

                <div className="mt-3 grid grid-cols-1 gap-2.5 md:grid-cols-2">
                  {webAdapters.map((adapter) => {
                    const testRes = adapterTestResults[adapter.id];
                    const busy = adapterBusyId === adapter.id;
                    const strictnessBadge =
                      adapter.antibot_strictness === "high"
                        ? "border-amber-700/35 bg-amber-50/85 text-amber-900"
                        : adapter.antibot_strictness === "medium"
                          ? "border-[#8C4A28]/30 bg-[rgba(181,104,64,0.12)] text-[#7C3B1A]"
                          : "border-emerald-700/25 bg-emerald-50/85 text-emerald-800";

                    return (
                      <div
                        key={adapter.id}
                        className="rounded-2xl border border-[#B8A898]/35 bg-white/40 p-3.5 text-xs"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-hub-text">
                                {adapter.display_name}
                              </span>
                              <span className="rounded-full border border-[#B8A898]/35 px-1.5 py-0.5 font-mono text-[10px] text-hub-textMuted">
                                {adapter.origin_country}
                              </span>
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${strictnessBadge}`}
                              >
                                Антибот: {adapter.antibot_strictness}
                              </span>
                              {!adapter.is_builtin && (
                                <span className="rounded-full border border-sky-700/30 bg-sky-50/85 px-2 py-0.5 text-[10px] font-semibold text-sky-900">
                                  Custom
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 truncate font-mono text-[10px] text-hub-textMuted">
                              {adapter.id} · {adapter.base_url}
                            </div>
                          </div>

                          {onPatchWebAdapter && (
                            <GlassCheckbox
                              checked={adapter.enabled}
                              disabled={busy}
                              onChange={(checked) => {
                                setAdapterBusyId(adapter.id);
                                setActionError(null);
                                void onPatchWebAdapter(adapter.id, {
                                  enabled: checked,
                                })
                                  .catch((err) =>
                                    setActionError(
                                      err instanceof Error
                                        ? err.message
                                        : String(err),
                                    ),
                                  )
                                  .finally(() => setAdapterBusyId(null));
                              }}
                              ariaLabel={`Включить веб-адаптер ${adapter.display_name}`}
                            />
                          )}
                        </div>

                        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px]">
                          <span className="tabular-nums rounded-lg border border-[#B8A898]/30 bg-white/55 px-2 py-0.5 font-mono text-hub-textSecondary">
                            Лимит: {adapter.requests_last_hour}/
                            {adapter.human_behavior.max_requests_per_hour}{" "}
                            запр./ч
                          </span>
                          <span className="rounded-lg border border-[#B8A898]/30 bg-white/55 px-2 py-0.5 font-mono text-hub-textSecondary">
                            Моделей: {adapter.models.length}
                          </span>
                          {adapter.preferred_transport && (
                            <span className="rounded-lg border border-hub-ok/30 bg-hub-okBg px-2 py-0.5 font-mono text-hub-ok">
                              Канал: {adapter.preferred_transport}
                            </span>
                          )}
                          {adapter.in_cooldown && (
                            <span className="rounded-lg border border-hub-warn/35 bg-hub-warnBg px-2 py-0.5 font-mono text-hub-warn">
                              Cooldown ({adapter.last_error_code ?? "ACTIVE"})
                            </span>
                          )}
                        </div>

                        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {onTestWebAdapter && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => {
                                  setAdapterBusyId(adapter.id);
                                  setActionError(null);
                                  void onTestWebAdapter(adapter.id)
                                    .then((res) =>
                                      setAdapterTestResults((prev) => ({
                                        ...prev,
                                        [adapter.id]: res,
                                      })),
                                    )
                                    .catch((err) =>
                                      setActionError(
                                        err instanceof Error
                                          ? err.message
                                          : String(err),
                                      ),
                                    )
                                    .finally(() => setAdapterBusyId(null));
                                }}
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text"
                              >
                                <Activity className="h-3 w-3 text-[#8C4A28]" />
                                <span>Тест</span>
                              </button>
                            )}

                            {adapter.in_cooldown && onPatchWebAdapter && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => {
                                  setAdapterBusyId(adapter.id);
                                  void onPatchWebAdapter(adapter.id, {
                                    reset_cooldown: true,
                                  }).finally(() => setAdapterBusyId(null));
                                }}
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-[11px] text-hub-warn"
                              >
                                <RotateCcw className="h-3 w-3" />
                                <span>Сбросить cooldown</span>
                              </button>
                            )}
                          </div>

                          {!adapter.is_builtin && onDeleteWebAdapter && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setAdapterBusyId(adapter.id);
                                setActionError(null);
                                void onDeleteWebAdapter(adapter.id)
                                  .catch((err) =>
                                    setActionError(
                                      err instanceof Error
                                        ? err.message
                                        : String(err),
                                    ),
                                  )
                                  .finally(() => setAdapterBusyId(null));
                              }}
                              className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1 text-[11px] font-medium text-hub-err"
                            >
                              <Trash2 className="h-3 w-3" />
                              <span>Удалить</span>
                            </button>
                          )}
                        </div>

                        {testRes && (
                          <div
                            className={`mt-2 rounded-xl border px-2.5 py-1.5 text-[10px] ${
                              testRes.ok
                                ? "border-hub-ok/30 bg-hub-okBg/90 text-hub-ok"
                                : "border-hub-warn/30 bg-hub-warnBg/90 text-hub-warn"
                            }`}
                          >
                            <div className="font-semibold">
                              {testRes.arbiter_reason}
                            </div>
                            <div className="mt-0.5 opacity-90">
                              {testRes.detail}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 4. MV3 Extension Pairing Ceremony */}
              <div className="glass-inner-card rounded-[18px] p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Сопряжение браузерного расширения MV3 (Контур D)
                    </h3>
                    <p className="mt-1 max-w-xl text-xs text-hub-textSecondary">
                      Установите расширение из папки{" "}
                      <code className="rounded bg-[#EAE3DA] px-1.5 py-0.5 font-mono text-[11px] text-hub-text">
                        extension/
                      </code>{" "}
                      (Chrome / Яндекс Браузер → Режим разработчика → Загрузить
                      распакованное), затем сгенерируйте одноразовый код и
                      введите его в popup-окне расширения.
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={pairingBusy}
                    onClick={() => void handleStartPairing()}
                    className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Puzzle className="h-3.5 w-3.5" />
                    <span>
                      {pairingBusy
                        ? "Генерация..."
                        : pairingInfo && pairingSecondsLeft > 0
                          ? "Новый код"
                          : "Сгенерировать код сопряжения"}
                    </span>
                  </button>
                </div>

                {pairingInfo && (
                  <div className="glass-code-surface mt-3 rounded-2xl p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5">
                        <span className="text-xs text-hub-textSecondary">
                          Код сопряжения:
                        </span>
                        <code className="tabular-nums rounded-xl border border-hub-ok/30 bg-hub-okBg px-3 py-1 font-mono text-base font-bold tracking-widest text-hub-ok">
                          {pairingInfo.pairing_code}
                        </code>
                        <button
                          type="button"
                          onClick={() => void handleCopyCode()}
                          className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-xs text-hub-text"
                        >
                          {copiedCode ? (
                            <Check className="h-3.5 w-3.5 text-hub-ok" />
                          ) : (
                            <Copy className="h-3.5 w-3.5 text-[#8C4A28]" />
                          )}
                          <span>{copiedCode ? "Скопировано" : "Копировать"}</span>
                        </button>
                      </div>

                      <div
                        className={`tabular-nums inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                          pairingSecondsLeft > 15
                            ? "bg-hub-okBg text-hub-ok"
                            : pairingSecondsLeft > 0
                              ? "bg-hub-warnBg text-hub-warn"
                              : "bg-hub-errBg text-hub-err"
                        }`}
                      >
                        <Clock className="h-3 w-3" />
                        <span>
                          {pairingSecondsLeft > 0
                            ? `Действителен: ${pairingSecondsLeft} сек`
                            : "Срок действия истёк — сгенерируйте новый код"}
                        </span>
                      </div>
                    </div>

                    <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-[#DED5CB]">
                      <div
                        className={`h-full transition-all duration-200 ${
                          pairingSecondsLeft > 15
                            ? "bg-hub-ok"
                            : pairingSecondsLeft > 0
                              ? "bg-hub-warn"
                              : "bg-hub-err"
                        }`}
                        style={{
                          width: `${Math.min(
                            100,
                            Math.max(
                              0,
                              Math.round(
                                (pairingSecondsLeft /
                                  Math.max(1, pairingInfo.ttl_seconds)) *
                                  100,
                              ),
                            ),
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="glass-inner-card rounded-[18px] p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Сопряжённые клиенты ({handoffClients.length})
                    </h3>
                    <p className="text-xs text-hub-textMuted">
                      Защищённая привязка расширения браузера по ID.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void onRefreshHandoffClients()}
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text"
                  >
                    <RefreshCw className="h-3.5 w-3.5 text-[#8C4A28]" />
                    <span>Обновить список</span>
                  </button>
                </div>

                {handoffClients.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-[#B8A898]/50 bg-white/25 px-4 py-6 text-center text-xs text-hub-textMuted">
                    Пока нет сопряжённых расширений браузера.
                  </div>
                ) : (
                  <div className="glass-code-surface overflow-x-auto rounded-2xl">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="border-b border-[#B8A898]/30 bg-[#EAE3DA]/50 text-[11px] text-hub-textSecondary">
                        <tr>
                          <th className="px-3.5 py-2.5 font-medium">Клиент</th>
                          <th className="px-3.5 py-2.5 font-medium">
                            Extension ID
                          </th>
                          <th className="px-3.5 py-2.5 font-medium">
                            Последняя активность
                          </th>
                          <th className="px-3.5 py-2.5 font-medium">Статус</th>
                          <th className="px-3.5 py-2.5 text-right font-medium">
                            Действие
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#B8A898]/25">
                        {handoffClients.map((client) => (
                          <tr
                            key={client.id}
                            className="transition hover:bg-white/35"
                          >
                            <td className="px-3.5 py-2.5">
                              <div
                                title={`ID клиента: ${client.id}`}
                                className="font-medium text-hub-text"
                              >
                                {client.name}
                              </div>
                            </td>
                            <td className="px-3.5 py-2.5 font-mono text-[11px] text-hub-textSecondary">
                              {client.pinned_extension_id}
                            </td>
                            <td className="tabular-nums px-3.5 py-2.5 text-[11px] text-hub-textMuted">
                              {client.last_seen_at
                                ? new Date(client.last_seen_at).toLocaleString(
                                    "ru-RU",
                                  )
                                : new Date(client.created_at).toLocaleString(
                                    "ru-RU",
                                  )}
                            </td>
                            <td className="px-3.5 py-2.5">
                              {client.is_revoked ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-hub-errBg px-2 py-0.5 text-[11px] font-medium text-hub-err">
                                  <XCircle className="h-3 w-3" />
                                  Отозван
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-hub-okBg px-2 py-0.5 text-[11px] font-medium text-hub-ok">
                                  <CheckCircle2 className="h-3 w-3" />
                                  Активен
                                </span>
                              )}
                            </td>
                            <td className="px-3.5 py-2.5 text-right">
                              <button
                                type="button"
                                disabled={
                                  client.is_revoked ||
                                  revokingClientId === client.id
                                }
                                onClick={() => void handleRevokeClient(client.id)}
                                className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1 text-[11px] font-medium text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                              >
                                <Trash2 className="h-3 w-3" />
                                <span>
                                  {revokingClientId === client.id
                                    ? "Отзыв..."
                                    : "Отозвать"}
                                </span>
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === "openai_gateway" && (
            <div className="space-y-4">
              {/* 1. Base URL & Virtual Models */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]">
                        <Plug className="h-4 w-4" />
                      </span>
                      <h3 className="text-xs font-semibold text-hub-text">
                        OpenAI-совместимый шлюз (/v1/*)
                      </h3>
                      <span className="rounded-full bg-hub-okBg px-2.5 py-0.5 text-[10px] font-semibold text-hub-ok">
                        DLP + Self-Healing Proxy активны
                      </span>
                    </div>
                    <p className="mt-1 max-w-2xl text-[11px] leading-relaxed text-hub-textMuted">
                      Подключайте Cursor, VS Code (Continue / Cline), Aider,
                      Telegram-ботов и любые OpenAI SDK скрипты. Все запросы
                      проходят через Triage-маршрутизатор, Multi-Key ротацию,
                      DLP Secret Scrubber и авто-фэйловер прокси.
                    </p>
                  </div>
                </div>

                <div className="mt-3 space-y-2">
                  <div className="glass-code-surface flex flex-wrap items-center justify-between gap-2 rounded-2xl px-3.5 py-2.5">
                    <div className="min-w-0">
                      <div className="text-[10px] font-medium uppercase tracking-wider text-hub-textMuted">
                        Локальный Base URL
                      </div>
                      <code className="block truncate font-mono text-xs font-semibold text-hub-text">
                        {gatewayBaseUrl}
                      </code>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        void handleCopyText("gw-base-url", gatewayBaseUrl)
                      }
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text"
                    >
                      {copiedId === "gw-base-url" ? (
                        <Check className="h-3.5 w-3.5 text-hub-ok" />
                      ) : (
                        <Copy className="h-3.5 w-3.5 text-[#8C4A28]" />
                      )}
                      <span>
                        {copiedId === "gw-base-url"
                          ? "Скопировано"
                          : "Копировать"}
                      </span>
                    </button>
                  </div>

                  {tailscaleGatewayUrls.map((tsUrl) => (
                    <div
                      key={tsUrl}
                      className="glass-code-surface flex flex-wrap items-center justify-between gap-2 rounded-2xl px-3.5 py-2.5"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-wider text-hub-textMuted">
                          <span>Tailscale / LAN Base URL</span>
                          <span className="rounded-full bg-hub-okBg px-1.5 py-0.5 text-[9px] font-semibold normal-case text-hub-ok">
                            Туннель активен
                          </span>
                        </div>
                        <code className="block truncate font-mono text-xs font-semibold text-hub-text">
                          {tsUrl}
                        </code>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          void handleCopyText(`gw-ts-${tsUrl}`, tsUrl)
                        }
                        className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text"
                      >
                        {copiedId === `gw-ts-${tsUrl}` ? (
                          <Check className="h-3.5 w-3.5 text-hub-ok" />
                        ) : (
                          <Copy className="h-3.5 w-3.5 text-[#8C4A28]" />
                        )}
                        <span>
                          {copiedId === `gw-ts-${tsUrl}`
                            ? "Скопировано"
                            : "Копировать"}
                        </span>
                      </button>
                    </div>
                  ))}
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px] text-hub-textMuted">
                  <span>Виртуальные модели:</span>
                  {["omni/auto", "omni/eco", "omni/max", "omni/code"].map(
                    (virt) => (
                      <code
                        key={virt}
                        className="rounded-lg border border-[#B8A898]/30 bg-white/45 px-2 py-0.5 font-mono text-[10px] font-medium text-hub-text"
                      >
                        {virt}
                      </code>
                    ),
                  )}
                  <span className="text-[10px] text-hub-textMuted">
                    + любая модель из каталога (например,{" "}
                    <code className="font-mono">openrouter/...</code>)
                  </span>
                </div>
              </div>

              {/* 2. Create API Key Form + One-Time Reveal */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Создать внешний ключ доступа (sk-omni-*)
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Ключи строго ограничены эндпоинтами{" "}
                      <code className="font-mono">/v1/*</code> и не дают доступа
                      к настройкам, терминалу и хранилищу секретов. В SQLite
                      хранится только SHA-256 хэш.
                    </p>
                  </div>
                </div>

                <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12">
                  <label className="flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary md:col-span-4">
                    <span>Имя клиента</span>
                    <input
                      type="text"
                      value={gwKeyName}
                      onChange={(e) => setGwKeyName(e.target.value)}
                      placeholder="Cursor IDE / Continue / Python Bot"
                      maxLength={80}
                      className="glass-input rounded-xl px-3 py-1.5 text-xs text-hub-text"
                    />
                  </label>

                  <div className="flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary md:col-span-5">
                    <span>Профиль по умолчанию</span>
                    <GlassSelect
                      value={gwDefaultProfile}
                      onChange={(val) => setGwDefaultProfile(val)}
                      options={GATEWAY_PROFILE_OPTIONS}
                      ariaLabel="Профиль маршрутизации по умолчанию"
                      size="sm"
                      className="w-full"
                    />
                  </div>

                  <label className="flex flex-col gap-1 text-[11px] font-medium text-hub-textSecondary md:col-span-3">
                    <span>Лимит RPM (0 = ∞)</span>
                    <input
                      type="number"
                      min={0}
                      max={10000}
                      value={gwRpmLimit}
                      onChange={(e) => setGwRpmLimit(e.target.value)}
                      className="glass-input tabular-nums rounded-xl px-3 py-1.5 font-mono text-xs text-hub-text"
                    />
                  </label>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={gwAllowWebBridge}
                      aria-label="Разрешить Web-Bridge"
                      disabled={gwCreating}
                      onClick={() => setGwAllowWebBridge((prev) => !prev)}
                      className={`relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B56840]/40 disabled:cursor-not-allowed disabled:opacity-50 ${
                        gwAllowWebBridge
                          ? "border-transparent bg-[rgb(var(--hub-accent))]"
                          : "border-[#B8A898]/45 bg-[#9E8E7E]/30"
                      }`}
                    >
                      <span
                        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-sm transition-transform duration-200 ${
                          gwAllowWebBridge
                            ? "translate-x-4"
                            : "translate-x-0.5"
                        }`}
                      />
                    </button>
                    <div>
                      <span className="block text-xs font-medium text-hub-text">
                        Разрешить Web-Bridge
                      </span>
                      <span className="block text-[10px] text-hub-textMuted">
                        Разрешает запросам с этим ключом использовать веб-чаты
                        Контура D
                      </span>
                    </div>
                  </div>

                  <button
                    type="button"
                    disabled={
                      gwCreating || !gwKeyName.trim() || !onCreateGatewayKey
                    }
                    onClick={() => void handleCreateGatewayKeyClick()}
                    className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>
                      {gwCreating
                        ? "Генерация..."
                        : "Выпустить ключ sk-omni-*"}
                    </span>
                  </button>
                </div>

                {createdGatewayKey && (
                  <div className="glass-code-surface mt-3.5 rounded-2xl border border-hub-warn/35 p-3.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex items-start gap-2">
                        <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-hub-warn" />
                        <div>
                          <div className="text-xs font-semibold text-hub-text">
                            Ключ «{createdGatewayKey.name}» создан — скопируйте
                            сейчас
                          </div>
                          <p className="mt-0.5 text-[11px] text-hub-textMuted">
                            Этот секрет показывается один раз. После закрытия
                            баннера восстановить его невозможно.
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setCreatedGatewayKey(null)}
                        aria-label="Скрыть новый ключ"
                        className="topbar-glass-pill tactile-btn rounded-xl px-2.5 py-1 text-[11px] text-hub-textSecondary hover:text-hub-text"
                      >
                        Я сохранил
                      </button>
                    </div>

                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#B8A898]/30 bg-white/45 px-3 py-2">
                      <code className="min-w-0 flex-1 break-all font-mono text-xs font-semibold text-hub-ok select-all">
                        {createdGatewayKey.api_key}
                      </code>
                      <button
                        type="button"
                        onClick={() =>
                          void handleCopyText(
                            "gw-new-key",
                            createdGatewayKey.api_key,
                          )
                        }
                        className="btn-amber-glass tactile-btn inline-flex shrink-0 items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
                      >
                        {copiedId === "gw-new-key" ? (
                          <Check className="h-3.5 w-3.5" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                        <span>
                          {copiedId === "gw-new-key"
                            ? "Скопировано"
                            : "Копировать ключ"}
                        </span>
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* 3. Active & Revoked Keys Table */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Внешние ключи ({gatewayKeys.length})
                    </h3>
                    <p className="text-[11px] text-hub-textMuted">
                      Активных: {activeGatewayKeysCount} · Мгновенный отзыв и
                      счётчики расхода по каждому клиенту.
                    </p>
                  </div>
                  {onRefreshGatewayKeys && (
                    <button
                      type="button"
                      onClick={() => void onRefreshGatewayKeys()}
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text"
                    >
                      <RefreshCw className="h-3.5 w-3.5 text-[#8C4A28]" />
                      <span>Обновить</span>
                    </button>
                  )}
                </div>

                {gatewayKeys.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-[#B8A898]/50 bg-white/25 px-4 py-6 text-center text-xs text-hub-textMuted">
                    Пока нет выпущенных ключей <code className="font-mono">sk-omni-*</code>.
                    Создайте ключ выше для подключения Cursor, Continue, Cline,
                    Aider или Python SDK.
                  </div>
                ) : (
                  <div className="glass-code-surface overflow-x-auto rounded-2xl">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="border-b border-[#B8A898]/30 bg-[#EAE3DA]/50 text-[11px] text-hub-textSecondary">
                        <tr>
                          <th className="px-3.5 py-2.5 font-medium">
                            Клиент / Ключ
                          </th>
                          <th className="px-3 py-2.5 font-medium">Профиль</th>
                          <th className="px-3 py-2.5 font-medium">Запросы</th>
                          <th className="px-3 py-2.5 font-medium">Токены</th>
                          <th className="px-3 py-2.5 font-medium">
                            Последнее исп.
                          </th>
                          <th className="px-3 py-2.5 font-medium">Статус</th>
                          <th className="px-3.5 py-2.5 text-right font-medium">
                            Действие
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#B8A898]/25">
                        {gatewayKeys.map((gk) => (
                          <tr
                            key={gk.id}
                            className="transition hover:bg-white/35"
                          >
                            <td className="px-3.5 py-2.5">
                              <div className="font-medium text-hub-text">
                                {gk.name}
                              </div>
                              <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                                <code className="font-mono text-[10px] text-hub-textMuted">
                                  {gk.key_prefix}
                                </code>
                                <span className="rounded-full bg-white/45 px-1.5 py-0.5 text-[9px] text-hub-textSecondary">
                                  {gk.rpm_limit > 0
                                    ? `${gk.rpm_limit} RPM`
                                    : "Без RPM"}
                                </span>
                                {gk.allow_web_bridge && (
                                  <span className="rounded-full bg-[rgba(181,104,64,0.14)] px-1.5 py-0.5 text-[9px] font-medium text-[#8C4A28]">
                                    Web-Bridge
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="px-3 py-2.5 font-mono text-[11px] text-hub-textSecondary">
                              {gk.default_profile}
                            </td>
                            <td className="tabular-nums px-3 py-2.5 font-mono text-[11px] text-hub-text">
                              {gk.total_requests}
                            </td>
                            <td
                              title={`${gk.total_tokens} токенов`}
                              className="tabular-nums px-3 py-2.5 font-mono text-[11px] text-hub-text"
                            >
                              {formatCompactTokens(gk.total_tokens)}
                            </td>
                            <td className="tabular-nums px-3 py-2.5 text-[11px] text-hub-textMuted">
                              {gk.last_used_at
                                ? new Date(gk.last_used_at).toLocaleString(
                                    "ru-RU",
                                  )
                                : "Не использовался"}
                            </td>
                            <td className="px-3 py-2.5">
                              {gk.is_revoked ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-hub-errBg px-2 py-0.5 text-[10px] font-medium text-hub-err">
                                  <XCircle className="h-3 w-3" />
                                  Отозван
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-hub-okBg px-2 py-0.5 text-[10px] font-medium text-hub-ok">
                                  <CheckCircle2 className="h-3 w-3" />
                                  Активен
                                </span>
                              )}
                            </td>
                            <td className="px-3.5 py-2.5 text-right">
                              <button
                                type="button"
                                disabled={
                                  gk.is_revoked ||
                                  revokingGatewayKeyId === gk.id ||
                                  !onRevokeGatewayKey
                                }
                                onClick={() =>
                                  void handleRevokeGatewayKeyClick(gk.id)
                                }
                                className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1 text-[11px] font-medium text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
                              >
                                <Trash2 className="h-3 w-3" />
                                <span>
                                  {revokingGatewayKeyId === gk.id
                                    ? "Отзыв..."
                                    : "Отозвать"}
                                </span>
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* 4. Collapsible Connection Snippets */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="mb-3 flex items-center gap-2">
                  <Code2 className="h-4 w-4 text-[#8C4A28]" />
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Готовые сниппеты подключения
                    </h3>
                    <p className="text-[11px] text-hub-textMuted">
                      Раскройте нужный клиент и скопируйте конфигурацию с вашим
                      Base URL.
                    </p>
                  </div>
                </div>

                <div className="space-y-2.5">
                  {gatewaySnippets.map((snippet) => {
                    const isOpen = Boolean(openSnippets[snippet.id]);
                    const snippetCopyKey = `gw-snippet-${snippet.id}`;
                    return (
                      <div
                        key={snippet.id}
                        className="rounded-2xl border border-[#B8A898]/30 bg-white/35"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
                          <button
                            type="button"
                            aria-expanded={isOpen}
                            onClick={() =>
                              setOpenSnippets((prev) => ({
                                ...prev,
                                [snippet.id]: !prev[snippet.id],
                              }))
                            }
                            className="flex min-w-0 flex-1 items-center gap-2 text-left"
                          >
                            {snippet.id === "cli" ? (
                              <Terminal className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
                            ) : (
                              <Code2 className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
                            )}
                            <div className="min-w-0">
                              <div className="text-xs font-semibold text-hub-text">
                                {snippet.title}
                              </div>
                              <div className="truncate text-[10px] text-hub-textMuted">
                                {snippet.subtitle}
                              </div>
                            </div>
                            <span className="ml-1 shrink-0 text-hub-textMuted">
                              {isOpen ? (
                                <ChevronUp className="h-3.5 w-3.5" />
                              ) : (
                                <ChevronDown className="h-3.5 w-3.5" />
                              )}
                            </span>
                          </button>

                          <button
                            type="button"
                            onClick={() =>
                              void handleCopyText(snippetCopyKey, snippet.code)
                            }
                            className="topbar-glass-pill tactile-btn inline-flex shrink-0 items-center gap-1 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text"
                          >
                            {copiedId === snippetCopyKey ? (
                              <Check className="h-3 w-3 text-hub-ok" />
                            ) : (
                              <Copy className="h-3 w-3 text-[#8C4A28]" />
                            )}
                            <span>
                              {copiedId === snippetCopyKey
                                ? "Скопировано"
                                : "Копировать"}
                            </span>
                          </button>
                        </div>

                        {isOpen && (
                          <div className="border-t border-[#B8A898]/25 p-3">
                            <pre className="glass-code-surface overflow-x-auto rounded-xl p-3 font-mono text-[11px] leading-relaxed select-all">
                              <code>{snippet.code}</code>
                            </pre>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}

          {activeTab === "mcp_hub" && (
            <div className="space-y-4">
              {/* 1. Встроенный MCP-сервер OmniAI (для IDE) */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-xs font-semibold text-hub-text">
                        MCP-сервер OmniAI (для IDE)
                      </h3>
                      <span className="inline-flex items-center gap-1 rounded-full bg-hub-ok/15 px-2.5 py-0.5 text-[10px] font-semibold text-hub-ok">
                        <Activity className="h-3 w-3" />
                        Онлайн · Streamable HTTP / JSON-RPC 2.0
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-hub-textMuted">
                      Подключите Cursor, VS Code или Antigravity к вашей базе
                      знаний Obsidian, скиллам и роутеру 500+ моделей через ключи{" "}
                      <code className="rounded bg-black/5 px-1 font-mono text-[10px]">
                        sk-omni-*
                      </code>
                      .
                    </p>
                  </div>

                  {onRefreshMcpHub && (
                    <button
                      type="button"
                      onClick={() => void onRefreshMcpHub()}
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text"
                    >
                      <RefreshCw className="h-3 w-3" />
                      <span>Обновить</span>
                    </button>
                  )}
                </div>

                {/* Endpoints & Tailscale */}
                <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <div className="glass-inner-subtle flex items-center justify-between gap-2 rounded-xl px-3 py-2">
                    <div className="min-w-0">
                      <div className="text-[10px] font-medium text-hub-textMuted">
                        Локальный Endpoint
                      </div>
                      <code className="block truncate font-mono text-[11px] font-semibold text-hub-text select-all">
                        {localMcpInfo?.http_endpoint ??
                          "http://127.0.0.1:18470/mcp"}
                      </code>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        void handleCopyText(
                          "mcp-local-url",
                          localMcpInfo?.http_endpoint ??
                            "http://127.0.0.1:18470/mcp",
                        )
                      }
                      className="topbar-glass-pill tactile-btn inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-[10px] font-medium text-hub-text"
                    >
                      {copiedId === "mcp-local-url" ? (
                        <Check className="h-3 w-3 text-hub-ok" />
                      ) : (
                        <Copy className="h-3 w-3 text-[#8C4A28]" />
                      )}
                      <span>Копия</span>
                    </button>
                  </div>

                  <div className="glass-inner-subtle flex items-center justify-between gap-2 rounded-xl px-3 py-2">
                    <div className="min-w-0">
                      <div className="text-[10px] font-medium text-hub-textMuted">
                        Удалённый доступ (Tailscale / Tunnel)
                      </div>
                      {localMcpInfo?.tunnel_enabled &&
                      (localMcpInfo.tailscale_http_endpoints?.length ?? 0) >
                        0 ? (
                        <code className="block truncate font-mono text-[11px] font-semibold text-hub-ok select-all">
                          {localMcpInfo.tailscale_http_endpoints?.[0]}
                        </code>
                      ) : (
                        <span className="block text-[11px] text-hub-textMuted">
                          Туннель выключен (только 127.0.0.1)
                        </span>
                      )}
                    </div>
                    {localMcpInfo?.tunnel_enabled &&
                      localMcpInfo.tailscale_http_endpoints?.[0] && (
                        <button
                          type="button"
                          onClick={() =>
                            void handleCopyText(
                              "mcp-ts-url",
                              localMcpInfo.tailscale_http_endpoints?.[0] ?? "",
                            )
                          }
                          className="topbar-glass-pill tactile-btn inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1 text-[10px] font-medium text-hub-text"
                        >
                          {copiedId === "mcp-ts-url" ? (
                            <Check className="h-3 w-3 text-hub-ok" />
                          ) : (
                            <Copy className="h-3 w-3 text-[#8C4A28]" />
                          )}
                          <span>Копия</span>
                        </button>
                      )}
                  </div>
                </div>

                {/* Published IDE Tools */}
                <div className="mt-3">
                  <div className="mb-1.5 text-[11px] font-semibold text-hub-textSecondary">
                    Опубликованные инструменты OmniAI MCP (
                    {localMcpInfo?.published_tools?.length ?? 5})
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {(localMcpInfo?.published_tools ?? []).map((tool) => (
                      <div
                        key={tool.name}
                        className="glass-inner-subtle flex items-start justify-between gap-2 rounded-xl px-3 py-2"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <code className="font-mono text-[11px] font-semibold text-hub-text">
                              {tool.name}
                            </code>
                            {tool.is_mutating ? (
                              <span className="rounded-full bg-hub-warn/15 px-1.5 py-0.5 text-[9px] font-semibold text-hub-warn">
                                Запись + Аудит
                              </span>
                            ) : (
                              <span className="rounded-full bg-hub-ok/12 px-1.5 py-0.5 text-[9px] font-semibold text-hub-ok">
                                SafePath
                              </span>
                            )}
                          </div>
                          <p className="mt-0.5 line-clamp-2 text-[10px] text-hub-textMuted">
                            {tool.description}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* 1-click JSON snippets for Cursor / VS Code / Antigravity */}
                <div className="glass-inner-subtle mt-3.5 overflow-hidden rounded-2xl">
                  <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {(
                        [
                          { id: "cursor", label: "Cursor (.cursor/mcp.json)" },
                          { id: "vscode", label: "VS Code (.vscode/mcp.json)" },
                          { id: "antigravity", label: "Antigravity" },
                        ] as const
                      ).map((ide) => (
                        <button
                          key={ide.id}
                          type="button"
                          onClick={() => setMcpIdeTab(ide.id)}
                          className={`rounded-xl px-2.5 py-1 text-[11px] font-medium transition-colors ${
                            mcpIdeTab === ide.id
                              ? "btn-amber-glass"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          {ide.label}
                        </button>
                      ))}
                    </div>

                    <button
                      type="button"
                      onClick={() =>
                        void handleCopyText(
                          `mcp-ide-${mcpIdeTab}`,
                          mcpServerSnippetText,
                        )
                      }
                      className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text"
                    >
                      {copiedId === `mcp-ide-${mcpIdeTab}` ? (
                        <Check className="h-3 w-3 text-hub-ok" />
                      ) : (
                        <Copy className="h-3 w-3 text-[#8C4A28]" />
                      )}
                      <span>
                        {copiedId === `mcp-ide-${mcpIdeTab}`
                          ? "Скопировано"
                          : "Копировать в 1 клик"}
                      </span>
                    </button>
                  </div>
                  <div className="border-t border-[#B8A898]/25 p-3">
                    <pre className="glass-code-surface overflow-x-auto rounded-xl p-3 font-mono text-[11px] leading-relaxed select-all">
                      <code>{mcpServerSnippetText}</code>
                    </pre>
                  </div>
                </div>
              </div>

              {/* 2. Подключённые внешние MCP-серверы (Клиент) */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Подключённые MCP-серверы (Клиент)
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Внешние инструменты для моделей с{" "}
                      <code className="rounded bg-black/5 px-1 font-mono text-[10px]">
                        supports_tools
                      </code>{" "}
                      или вызова{" "}
                      <code className="rounded bg-black/5 px-1 font-mono text-[10px]">
                        @mcp:&lt;tool&gt;
                      </code>
                      . Результаты проходят{" "}
                      <span className="font-medium text-hub-textSecondary">
                        DLP Secret Scrubber
                      </span>
                      .
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => {
                      setActionError(null);
                      setMcpAddOpen((prev) => !prev);
                    }}
                    className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>+ Добавить MCP-сервер</span>
                  </button>
                </div>

                {/* Быстрые пресеты */}
                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-medium text-hub-textMuted">
                    Быстрые пресеты:
                  </span>
                  {(
                    [
                      { id: "filesystem", label: "Filesystem" },
                      { id: "github", label: "GitHub" },
                      { id: "fetch", label: "Fetch" },
                      { id: "sqlite", label: "SQLite" },
                    ] as const
                  ).map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => applyMcpPreset(preset.id)}
                      className="topbar-glass-pill tactile-btn rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                {mcpBanner && (
                  <div className="mt-3 flex items-center gap-2 rounded-2xl border border-hub-ok/35 bg-hub-ok/10 px-3 py-2 text-xs text-hub-ok">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    <span>{mcpBanner}</span>
                  </div>
                )}

                {mcpAddOpen && (
                  <div className="glass-inner-subtle mt-3.5 space-y-3 rounded-2xl p-3.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-hub-text">
                        Новый внешний MCP-сервер
                      </span>
                      <button
                        type="button"
                        onClick={() => setMcpAddOpen(false)}
                        className="text-[11px] text-hub-textMuted hover:text-hub-text"
                      >
                        Скрыть
                      </button>
                    </div>

                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                          Имя сервера
                        </label>
                        <input
                          type="text"
                          value={mcpName}
                          onChange={(e) => setMcpName(e.target.value)}
                          placeholder="github, filesystem, my-tools..."
                          className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                        />
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                          Транспорт (JSON-RPC 2.0)
                        </label>
                        <div className="flex gap-1.5">
                          {(
                            [
                              { id: "stdio", label: "stdio (локальный)" },
                              { id: "http", label: "HTTP (Streamable)" },
                            ] as const
                          ).map((tr) => (
                            <button
                              key={tr.id}
                              type="button"
                              onClick={() => setMcpTransport(tr.id)}
                              className={`flex-1 rounded-xl px-2.5 py-1.5 text-[11px] font-medium transition-colors ${
                                mcpTransport === tr.id
                                  ? "btn-amber-glass"
                                  : "topbar-glass-pill text-hub-textSecondary"
                              }`}
                            >
                              {tr.label}
                            </button>
                          ))}
                        </div>
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                          {mcpTransport === "stdio"
                            ? "Команда (shell=False)"
                            : "Endpoint URL"}
                        </label>
                        <input
                          type="text"
                          value={mcpCommandOrUrl}
                          onChange={(e) => setMcpCommandOrUrl(e.target.value)}
                          placeholder={
                            mcpTransport === "stdio"
                              ? "npx, uvx, python..."
                              : "http://127.0.0.1:8080/mcp"
                          }
                          className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs"
                        />
                      </div>
                    </div>

                    {mcpTransport === "stdio" && (
                      <div>
                        <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                          Аргументы (через пробел или по строке)
                        </label>
                        <input
                          type="text"
                          value={mcpArgsText}
                          onChange={(e) => setMcpArgsText(e.target.value)}
                          placeholder="-y @modelcontextprotocol/server-github"
                          className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs"
                        />
                      </div>
                    )}

                    {/* Секретные ENV / HTTP-заголовки -> SecretVault */}
                    <div>
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="flex items-center gap-1 text-[11px] font-medium text-hub-textSecondary">
                          <Lock className="h-3 w-3 text-[#8C4A28]" />
                          {mcpTransport === "stdio"
                            ? "Секретные переменные окружения (SecretVault)"
                            : "Секретные HTTP-заголовки (SecretVault)"}
                        </span>
                        <button
                          type="button"
                          onClick={() =>
                            setMcpSecretRows((prev) => [
                              ...prev,
                              {
                                id: `${Date.now()}-${prev.length}`,
                                key:
                                  mcpTransport === "stdio"
                                    ? "API_TOKEN"
                                    : "Authorization",
                                value: "",
                              },
                            ])
                          }
                          className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-lg px-2 py-0.5 text-[10px] font-medium text-hub-text"
                        >
                          <Plus className="h-3 w-3" />
                          <span>Добавить секрет</span>
                        </button>
                      </div>

                      {mcpSecretRows.length > 0 && (
                        <div className="space-y-1.5">
                          {mcpSecretRows.map((row) => (
                            <div
                              key={row.id}
                              className="grid grid-cols-1 gap-1.5 sm:grid-cols-12"
                            >
                              <input
                                type="text"
                                value={row.key}
                                onChange={(e) =>
                                  setMcpSecretRows((prev) =>
                                    prev.map((item) =>
                                      item.id === row.id
                                        ? { ...item, key: e.target.value }
                                        : item,
                                    ),
                                  )
                                }
                                placeholder={
                                  mcpTransport === "stdio"
                                    ? "GITHUB_TOKEN"
                                    : "Authorization"
                                }
                                className="glass-input rounded-xl px-2.5 py-1 font-mono text-[11px] sm:col-span-5"
                              />
                              <input
                                type="password"
                                value={row.value}
                                onChange={(e) =>
                                  setMcpSecretRows((prev) =>
                                    prev.map((item) =>
                                      item.id === row.id
                                        ? { ...item, value: e.target.value }
                                        : item,
                                    ),
                                  )
                                }
                                placeholder="Секрет сохраняется в SecretVault..."
                                className="glass-input rounded-xl px-2.5 py-1 font-mono text-[11px] sm:col-span-6"
                              />
                              <button
                                type="button"
                                onClick={() =>
                                  setMcpSecretRows((prev) =>
                                    prev.filter((item) => item.id !== row.id),
                                  )
                                }
                                aria-label="Удалить строку секрета"
                                className="topbar-glass-pill tactile-btn flex items-center justify-center rounded-xl px-2 py-1 text-hub-danger sm:col-span-1"
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="flex flex-wrap items-end justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                          Инструменты с подтверждением HITL (через запятую, опц.)
                        </label>
                        <input
                          type="text"
                          value={mcpMutatingText}
                          onChange={(e) => setMcpMutatingText(e.target.value)}
                          placeholder="write_file, delete_issue"
                          className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs"
                        />
                      </div>

                      <button
                        type="button"
                        disabled={
                          mcpSaving ||
                          !mcpName.trim() ||
                          !mcpCommandOrUrl.trim() ||
                          !onRegisterMcpServer
                        }
                        onClick={() => void handleSaveNewMcpServer()}
                        className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" />
                        <span>
                          {mcpSaving
                            ? "Подключение..."
                            : "Сохранить и синхронизировать"}
                        </span>
                      </button>
                    </div>
                  </div>
                )}

                {/* Карточки серверов */}
                <div className="mt-3.5 space-y-2.5">
                  {externalMcpServers.length === 0 ? (
                    <div className="glass-inner-subtle rounded-2xl px-4 py-4 text-center text-xs text-hub-textMuted">
                      Внешние MCP-серверы пока не подключены. Нажмите{" "}
                      <span className="font-semibold text-hub-textSecondary">
                        «+ Добавить MCP-сервер»
                      </span>{" "}
                      или выберите один из быстрых пресетов выше.
                    </div>
                  ) : (
                    externalMcpServers.map((srv) => {
                      const toolsList = srv.tools ?? [];
                      const isExpanded = Boolean(expandedMcpServers[srv.id]);
                      const secretKeys = [
                        ...(srv.env_secret_keys ?? []),
                        ...(srv.headers_secret_keys ?? []),
                      ];
                      const healthTone =
                        srv.health_status === "CONNECTED"
                          ? "bg-hub-ok/15 text-hub-ok"
                          : srv.health_status === "ERROR"
                            ? "bg-hub-danger/15 text-hub-danger"
                            : "bg-[#9E8E7E]/20 text-hub-textSecondary";

                      return (
                        <div
                          key={srv.id}
                          className="glass-inner-subtle overflow-hidden rounded-2xl p-3"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-xs font-semibold text-hub-text">
                                  {srv.name}
                                </span>
                                <span className="rounded-full border border-[#B8A898]/35 px-2 py-0.5 font-mono text-[10px] font-medium text-hub-textSecondary">
                                  {srv.transport}
                                </span>
                                <span
                                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${healthTone}`}
                                >
                                  {srv.health_status}
                                </span>
                                <span className="text-[10px] text-hub-textMuted">
                                  {toolsList.length} инстр.
                                </span>
                              </div>
                              <div className="mt-1 truncate font-mono text-[11px] text-hub-textMuted">
                                {srv.command_or_url}
                                {srv.args.length > 0
                                  ? ` ${srv.args.join(" ")}`
                                  : ""}
                              </div>
                              {secretKeys.length > 0 && (
                                <div className="mt-1 flex flex-wrap items-center gap-1">
                                  {secretKeys.map((sk) => (
                                    <span
                                      key={sk}
                                      className="inline-flex items-center gap-1 rounded-full bg-hub-ok/10 px-2 py-0.5 font-mono text-[9px] font-medium text-hub-ok"
                                    >
                                      <Lock className="h-2.5 w-2.5" />
                                      {sk}: Vault
                                    </span>
                                  ))}
                                </div>
                              )}
                              {srv.last_error && (
                                <div className="mt-1.5 rounded-xl bg-hub-danger/10 px-2.5 py-1 text-[10px] text-hub-danger">
                                  {srv.last_error}
                                </div>
                              )}
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                disabled={syncingMcpId === srv.id}
                                onClick={() => void handleSyncMcpClick(srv.id)}
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1 text-[11px] font-medium text-hub-text disabled:opacity-45"
                              >
                                <RefreshCw
                                  className={`h-3 w-3 text-[#8C4A28] ${
                                    syncingMcpId === srv.id
                                      ? "animate-spin"
                                      : ""
                                  }`}
                                />
                                <span>Синхронизировать инструменты</span>
                              </button>

                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedMcpServers((prev) => ({
                                    ...prev,
                                    [srv.id]: !isExpanded,
                                  }))
                                }
                                className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2 py-1 text-[11px] text-hub-textSecondary"
                              >
                                <span>Инструменты</span>
                                {isExpanded ? (
                                  <ChevronUp className="h-3.5 w-3.5" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5" />
                                )}
                              </button>

                              <button
                                type="button"
                                disabled={deletingMcpId === srv.id}
                                onClick={() =>
                                  void handleDeleteMcpClick(srv.id)
                                }
                                aria-label={`Удалить MCP-сервер ${srv.name}`}
                                className="topbar-glass-pill tactile-btn rounded-xl p-1.5 text-hub-danger hover:bg-hub-danger/15 disabled:opacity-45"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          </div>

                          {isExpanded && (
                            <div className="mt-3 space-y-2 border-t border-[#B8A898]/25 pt-2.5">
                              {toolsList.length === 0 ? (
                                <div className="text-[11px] text-hub-textMuted">
                                  Инструменты ещё не синхронизированы. Нажмите
                                  «Синхронизировать инструменты».
                                </div>
                              ) : (
                                toolsList.map((tool) => {
                                  const isEnabled = tool.enabled ?? true;
                                  const reqApproval =
                                    tool.require_approval ?? tool.is_mutating;
                                  const isBusy = Boolean(
                                    tool.id && patchingToolId === tool.id,
                                  );

                                  return (
                                    <div
                                      key={tool.id ?? tool.name}
                                      className="rounded-xl border border-[#B8A898]/25 bg-white/30 px-3 py-2 dark:bg-black/20"
                                    >
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <div className="min-w-0 flex-1">
                                          <div className="flex flex-wrap items-center gap-1.5">
                                            <code className="font-mono text-[11px] font-semibold text-hub-text">
                                              {tool.name}
                                            </code>
                                            {tool.is_mutating && (
                                              <span className="rounded-full bg-hub-warn/15 px-1.5 py-0.5 text-[9px] font-semibold text-hub-warn">
                                                Изменяющий
                                              </span>
                                            )}
                                          </div>
                                          {tool.description && (
                                            <p className="mt-0.5 text-[10px] text-hub-textMuted">
                                              {tool.description}
                                            </p>
                                          )}
                                        </div>

                                        <div className="flex flex-wrap items-center gap-3">
                                          {/* Вкл */}
                                          <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-hub-textSecondary">
                                            <span>Вкл</span>
                                            <button
                                              type="button"
                                              role="switch"
                                              aria-checked={isEnabled}
                                              disabled={isBusy || !tool.id}
                                              onClick={() =>
                                                void handleToggleMcpToolFlag(
                                                  tool,
                                                  { enabled: !isEnabled },
                                                )
                                              }
                                              className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full border transition-colors ${
                                                isEnabled
                                                  ? "border-transparent bg-[rgb(var(--hub-accent))]"
                                                  : "border-[#B8A898]/45 bg-[#9E8E7E]/30"
                                              }`}
                                            >
                                              <span
                                                className={`inline-block h-3 w-3 transform rounded-full bg-white shadow transition-transform ${
                                                  isEnabled
                                                    ? "translate-x-3.5"
                                                    : "translate-x-0.5"
                                                }`}
                                              />
                                            </button>
                                          </label>

                                          {/* Подтверждение */}
                                          <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-hub-textSecondary">
                                            <span>Подтверждение</span>
                                            <button
                                              type="button"
                                              role="switch"
                                              aria-checked={reqApproval}
                                              disabled={isBusy || !tool.id}
                                              onClick={() =>
                                                void handleToggleMcpToolFlag(
                                                  tool,
                                                  {
                                                    require_approval:
                                                      !reqApproval,
                                                  },
                                                )
                                              }
                                              className={`relative inline-flex h-4 w-7 shrink-0 items-center rounded-full border transition-colors ${
                                                reqApproval
                                                  ? "border-transparent bg-hub-warn"
                                                  : "border-[#B8A898]/45 bg-[#9E8E7E]/30"
                                              }`}
                                            >
                                              <span
                                                className={`inline-block h-3 w-3 transform rounded-full bg-white shadow transition-transform ${
                                                  reqApproval
                                                    ? "translate-x-3.5"
                                                    : "translate-x-0.5"
                                                }`}
                                              />
                                            </button>
                                          </label>

                                          {onCallMcpTool && (
                                            <button
                                              type="button"
                                              disabled={!isEnabled}
                                              onClick={() => {
                                                setTestToolTarget({
                                                  serverId: srv.id,
                                                  toolName: tool.name,
                                                  toolId: tool.id,
                                                });
                                                setTestArgsDraft("{}");
                                                setTestCallResult(null);
                                              }}
                                              className="topbar-glass-pill tactile-btn rounded-lg px-2 py-0.5 text-[10px] font-medium text-hub-text disabled:opacity-40"
                                            >
                                              Тест
                                            </button>
                                          )}
                                        </div>
                                      </div>

                                      {testToolTarget?.serverId === srv.id &&
                                        testToolTarget.toolName ===
                                          tool.name && (
                                          <div className="mt-2 space-y-2 border-t border-[#B8A898]/20 pt-2">
                                            <div className="flex flex-wrap items-center gap-2">
                                              <input
                                                type="text"
                                                value={testArgsDraft}
                                                onChange={(e) =>
                                                  setTestArgsDraft(
                                                    e.target.value,
                                                  )
                                                }
                                                placeholder='{"query": "test"}'
                                                className="glass-input min-w-0 flex-1 rounded-xl px-2.5 py-1 font-mono text-[11px]"
                                              />
                                              <button
                                                type="button"
                                                disabled={testCallBusy}
                                                onClick={() =>
                                                  void handleRunTestMcpCall()
                                                }
                                                className="btn-amber-glass tactile-btn rounded-xl px-3 py-1 text-[11px]"
                                              >
                                                {testCallBusy
                                                  ? "Вызов..."
                                                  : "Выполнить"}
                                              </button>
                                              <button
                                                type="button"
                                                onClick={() =>
                                                  setTestToolTarget(null)
                                                }
                                                className="text-[10px] text-hub-textMuted hover:text-hub-text"
                                              >
                                                Закрыть
                                              </button>
                                            </div>
                                            {testCallResult && (
                                              <pre className="glass-code-surface max-h-40 overflow-auto rounded-xl p-2.5 font-mono text-[10px]">
                                                <code>
                                                  {JSON.stringify(
                                                    testCallResult,
                                                    null,
                                                    2,
                                                  )}
                                                </code>
                                              </pre>
                                            )}
                                          </div>
                                        )}
                                    </div>
                                  );
                                })
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          )}

          {activeTab === "profile" && (
            <div className="space-y-4">
              {/* 1. Local Profile & Node Identity */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Локальный профиль и имя этого узла
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Имя, инициалы и идентификатор ПК отображаются на ваших
                      подключённых устройствах без облачных аккаунтов.
                    </p>
                  </div>
                  {userProfile && (
                    <span className="rounded-full border border-[#B8A898]/35 px-2.5 py-0.5 text-[10px] font-medium text-hub-textSecondary">
                      {userProfile.allow_tunnel
                        ? "Туннель: порт открыт (-AllowTunnel)"
                        : "Только localhost (127.0.0.1)"}
                    </span>
                  )}
                </div>

                <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-4">
                  <div className="sm:col-span-2">
                    <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                      Имя владельца
                    </label>
                    <input
                      type="text"
                      value={profileNameDraft}
                      onChange={(e) => setProfileNameDraft(e.target.value)}
                      placeholder="Пользователь"
                      className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                      Инициалы
                    </label>
                    <input
                      type="text"
                      maxLength={4}
                      value={profileInitialsDraft}
                      onChange={(e) =>
                        setProfileInitialsDraft(e.target.value.toUpperCase())
                      }
                      placeholder="OH"
                      className="glass-input w-full rounded-xl px-3 py-1.5 font-mono text-xs uppercase"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                      Имя этого узла (ПК)
                    </label>
                    <input
                      type="text"
                      value={profileNodeDraft}
                      onChange={(e) => setProfileNodeDraft(e.target.value)}
                      placeholder="Домашний ПК"
                      className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                    />
                  </div>
                </div>

                {onUpdateProfile && (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <label className="flex cursor-pointer items-center gap-2 text-xs text-hub-textSecondary">
                      <GlassCheckbox
                        checked={Boolean(userProfile?.remote_access_enabled)}
                        disabled={profileSaving || !userProfile?.allow_tunnel}
                        onChange={(checked) => {
                          setProfileSaving(true);
                          setActionError(null);
                          void onUpdateProfile({
                            remote_access_enabled: checked,
                          })
                            .catch((err) =>
                              setActionError(
                                err instanceof Error
                                  ? err.message
                                  : String(err),
                              ),
                            )
                            .finally(() => setProfileSaving(false));
                        }}
                        ariaLabel="Разрешить подключения по туннелю"
                      />
                      <span>
                        Разрешить входящий туннель (Tailscale / Private LAN)
                      </span>
                    </label>

                    <button
                      type="button"
                      disabled={profileSaving}
                      onClick={() => {
                        setProfileSaving(true);
                        setActionError(null);
                        void onUpdateProfile({
                          display_name: profileNameDraft.trim() || "Пользователь",
                          avatar_initials: profileInitialsDraft.trim() || "OH",
                          node_name: profileNodeDraft.trim() || "Домашний ПК",
                        })
                          .catch((err) =>
                            setActionError(
                              err instanceof Error ? err.message : String(err),
                            ),
                          )
                          .finally(() => setProfileSaving(false));
                      }}
                      className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:opacity-50"
                    >
                      {profileSaving ? "Сохранение..." : "Сохранить профиль"}
                    </button>
                  </div>
                )}

                {userProfile && !userProfile.allow_tunnel && (
                  <p className="mt-2 text-[11px] text-hub-textMuted">
                    Чтобы подключить ноутбук к этому ПК по сети Tailscale или
                    LAN, запустите шлюз с флагом{" "}
                    <code className="font-mono text-hub-textSecondary">
                      .\scripts\dev.ps1 -AllowTunnel
                    </code>
                    .
                  </p>
                )}
              </div>

              {/* 2. 1-Click Node Switcher (Local vs Remote Tunnel PCs) */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <h3 className="text-xs font-semibold text-hub-text">
                  Переключение узла (Ноут ↔ Домашний ПК)
                </h3>
                <p className="mt-0.5 text-[11px] text-hub-textMuted">
                  Переключайтесь между локальным шлюзом на этом устройстве и
                  сохранённым домашним ПК в 1 клик.
                </p>

                <div className="mt-3 space-y-2">
                  <div
                    className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 ${
                      activeNodeId === "local"
                        ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)]"
                        : "border-[#B8A898]/30 bg-white/40"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <Laptop className="h-4 w-4 text-hub-accentText" />
                      <div>
                        <div className="text-xs font-semibold text-hub-text">
                          Локальный узел (127.0.0.1)
                        </div>
                        <div className="text-[10px] text-hub-textMuted">
                          Локальный шлюз этого устройства
                        </div>
                      </div>
                    </div>
                    {activeNodeId === "local" ? (
                      <span className="rounded-full bg-hub-okBg px-2.5 py-0.5 text-[10px] font-semibold text-hub-ok">
                        Активен
                      </span>
                    ) : (
                      onSwitchNode && (
                        <button
                          type="button"
                          onClick={() => void onSwitchNode("local")}
                          className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1 text-[11px] font-medium text-hub-text"
                        >
                          Переключиться
                        </button>
                      )
                    )}
                  </div>

                  {savedNodes.map((node) => {
                    const isActive = activeNodeId === node.id;
                    return (
                      <div
                        key={node.id}
                        className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 ${
                          isActive
                            ? "border-[#B56840]/60 bg-[rgba(181,104,64,0.12)]"
                            : "border-[#B8A898]/30 bg-white/40"
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          <Server className="h-4 w-4 text-sky-600" />
                          <div>
                            <div className="text-xs font-semibold text-hub-text">
                              Туннель: {node.name}
                            </div>
                            <div className="font-mono text-[10px] text-hub-textMuted">
                              {node.host}:{node.port}
                            </div>
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {isActive ? (
                            <span className="rounded-full bg-hub-okBg px-2.5 py-0.5 text-[10px] font-semibold text-hub-ok">
                              Активен
                            </span>
                          ) : (
                            onSwitchNode && (
                              <button
                                type="button"
                                onClick={() => void onSwitchNode(node.id)}
                                className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1 text-[11px] font-medium text-hub-text"
                              >
                                Переключиться
                              </button>
                            )
                          )}
                          {onRemoveSavedNode && (
                            <button
                              type="button"
                              aria-label={`Удалить узел ${node.name}`}
                              onClick={() => onRemoveSavedNode(node.id)}
                              className="rounded-lg p-1 text-hub-textMuted hover:bg-hub-errBg hover:text-hub-err"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 3. Pair Laptop TO This PC & Trusted Devices */}
              <div className="glass-inner-card rounded-[20px] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold text-hub-text">
                      Подключить ноутбук к этому ПК (Хост)
                    </h3>
                    <p className="mt-0.5 text-[11px] text-hub-textMuted">
                      Одноразовый 6-значный код (TTL 5 мин) выдаётся строго с
                      localhost. В БД хранится только SHA-256 хэш токена.
                    </p>
                  </div>
                  {onIssueDevicePairCode && (
                    <button
                      type="button"
                      disabled={devicePairBusy}
                      onClick={() => {
                        setDevicePairBusy(true);
                        setActionError(null);
                        void onIssueDevicePairCode()
                          .then((res) => setDevicePairInfo(res))
                          .catch((err) =>
                            setActionError(
                              err instanceof Error
                                ? err.message
                                : "Ошибка выдачи кода сопряжения",
                            ),
                          )
                          .finally(() => setDevicePairBusy(false));
                      }}
                      className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:opacity-50"
                    >
                      {devicePairBusy
                        ? "Генерация..."
                        : "Выдать 6-значный код"}
                    </button>
                  )}
                </div>

                {devicePairInfo && (
                  <div className="mt-3 rounded-2xl border border-[#B56840]/45 bg-[rgba(181,104,64,0.1)] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="text-[11px] text-hub-textMuted">
                          Код для ввода на ноутбуке:
                        </div>
                        <div className="mt-0.5 font-mono text-2xl font-bold tracking-[0.22em] text-hub-text">
                          {devicePairInfo.pairing_code}
                        </div>
                      </div>
                      <div className="text-right text-[11px] text-hub-textMuted">
                        <div>
                          Действует:{" "}
                          <span className="font-mono font-semibold text-hub-text">
                            {devicePairSecondsLeft}с
                          </span>
                        </div>
                        <div className="mt-0.5">
                          Порт:{" "}
                          <span className="font-mono">
                            {devicePairInfo.port}
                          </span>
                        </div>
                      </div>
                    </div>
                    {(devicePairInfo.host_hints.length > 0 ||
                      (userProfile?.tailscale_hints.length ?? 0) > 0) && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-hub-textSecondary">
                        <span>Адреса этого ПК:</span>
                        {(devicePairInfo.host_hints.length > 0
                          ? devicePairInfo.host_hints
                          : userProfile?.tailscale_hints ?? []
                        ).map((ip) => (
                          <code
                            key={ip}
                            className="rounded-md bg-white/60 px-1.5 py-0.5 font-mono text-[10px] text-hub-text"
                          >
                            {ip}
                          </code>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {pairedDevices.length > 0 && (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-[#B8A898]/25 text-[11px] text-hub-textMuted">
                        <tr>
                          <th className="py-1.5 pr-2 font-medium">Устройство</th>
                          <th className="px-2 py-1.5 font-medium">IP</th>
                          <th className="px-2 py-1.5 font-medium">Статус</th>
                          <th className="py-1.5 pl-2 text-right font-medium">
                            Доступ
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#B8A898]/20">
                        {pairedDevices.map((dev) => (
                          <tr key={dev.id}>
                            <td className="py-2 pr-2 font-medium text-hub-text">
                              {dev.device_name}
                            </td>
                            <td className="px-2 py-2 font-mono text-[11px] text-hub-textMuted">
                              {dev.last_ip || "—"}
                            </td>
                            <td className="px-2 py-2">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                  dev.is_revoked
                                    ? "bg-hub-errBg text-hub-err"
                                    : "bg-hub-okBg text-hub-ok"
                                }`}
                              >
                                {dev.is_revoked ? "Отозвано" : "Активно"}
                              </span>
                            </td>
                            <td className="py-2 pl-2 text-right">
                              {!dev.is_revoked && onRevokePairedDevice && (
                                <button
                                  type="button"
                                  disabled={revokingDeviceId === dev.id}
                                  onClick={() => {
                                    setRevokingDeviceId(dev.id);
                                    void onRevokePairedDevice(dev.id).finally(
                                      () => setRevokingDeviceId(null),
                                    );
                                  }}
                                  className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1 text-[11px] font-medium text-hub-err hover:opacity-90 disabled:opacity-45"
                                >
                                  <Trash2 className="h-3 w-3" />
                                  <span>Отозвать</span>
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* 4. Connect FROM this Laptop TO Home PC */}
              {onClaimRemoteNode && (
                <div className="glass-inner-card rounded-[20px] p-4">
                  <h3 className="text-xs font-semibold text-hub-text">
                    Подключиться с этого устройства к домашнему ПК
                  </h3>
                  <p className="mt-0.5 text-[11px] text-hub-textMuted">
                    Введите Tailscale / LAN адрес домашнего ПК и полученный
                    6-значный код сопряжения.
                  </p>
                  {remoteStatusOk && (
                    <div className="mt-2 rounded-xl border border-hub-ok/35 bg-hub-okBg px-3 py-1.5 text-xs text-hub-ok">
                      {remoteStatusOk}
                    </div>
                  )}
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-4">
                    <input
                      type="text"
                      value={remoteHostDraft}
                      onChange={(e) => setRemoteHostDraft(e.target.value)}
                      placeholder="100.x.y.z или 192.168.x.x"
                      className="glass-input rounded-xl px-3 py-1.5 font-mono text-xs sm:col-span-2"
                    />
                    <input
                      type="number"
                      value={remotePortDraft}
                      onChange={(e) => setRemotePortDraft(e.target.value)}
                      placeholder="18470"
                      className="glass-input tabular-nums rounded-xl px-3 py-1.5 font-mono text-xs"
                    />
                    <input
                      type="text"
                      value={remoteDeviceNameDraft}
                      onChange={(e) => setRemoteDeviceNameDraft(e.target.value)}
                      placeholder="Имя (Ноутбук)"
                      className="glass-input rounded-xl px-3 py-1.5 text-xs"
                    />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      inputMode="numeric"
                      maxLength={6}
                      value={remotePairCodeDraft}
                      onChange={(e) =>
                        setRemotePairCodeDraft(
                          e.target.value.replace(/\D/g, "").slice(0, 6),
                        )
                      }
                      placeholder="6-значный код"
                      className="glass-input w-40 rounded-xl px-3 py-1.5 font-mono text-xs tracking-widest"
                    />
                    <button
                      type="button"
                      disabled={
                        claimingRemote ||
                        !remoteHostDraft.trim() ||
                        remotePairCodeDraft.trim().length !== 6
                      }
                      onClick={() => {
                        setClaimingRemote(true);
                        setActionError(null);
                        setRemoteStatusOk(null);
                        void onClaimRemoteNode({
                          host: remoteHostDraft.trim(),
                          port: Number.parseInt(remotePortDraft, 10) || 18470,
                          pairingCode: remotePairCodeDraft.trim(),
                          deviceName: remoteDeviceNameDraft.trim() || "Ноутбук",
                        })
                          .then(() => {
                            setRemotePairCodeDraft("");
                            setRemoteStatusOk(
                              "Узел добавлен и переключён! Все модели и память теперь работают через домашний ПК.",
                            );
                          })
                          .catch((err) =>
                            setActionError(
                              err instanceof Error
                                ? err.message
                                : "Ошибка подключения по туннелю",
                            ),
                          )
                          .finally(() => setClaimingRemote(false));
                      }}
                      className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:opacity-50"
                    >
                      {claimingRemote
                        ? "Сопряжение..."
                        : "Подключить и переключиться"}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === "appearance" && (
            <div className="space-y-5">
              {/* Light / Dark Mode Switch */}
              <div className="glass-inner-card flex flex-wrap items-center justify-between gap-3 rounded-[18px] p-4">
                <div>
                  <h3 className="text-xs font-semibold text-hub-text">
                    Режим освещения
                  </h3>
                  <p className="mt-0.5 text-xs text-hub-textMuted">
                    Переключайте светлый (Light) и тёмный (Dark) режимы для
                    выбранного оптического стиля Liquid Glass.
                  </p>
                </div>

                <div
                  role="group"
                  aria-label="Выбор светлой или тёмной темы"
                  className="glass-segmented inline-flex items-center gap-1 rounded-xl p-1"
                >
                  <button
                    type="button"
                    onClick={() => onChangeThemeMode("light")}
                    aria-pressed={themeMode === "light"}
                    className={`tactile-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                      themeMode === "light"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    <Sun
                      className={`h-3.5 w-3.5 ${
                        themeMode === "light"
                          ? "text-[rgb(var(--hub-accent-text))]"
                          : ""
                      }`}
                    />
                    <span>Светлая</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onChangeThemeMode("dark")}
                    aria-pressed={themeMode === "dark"}
                    className={`tactile-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                      themeMode === "dark"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    <Moon
                      className={`h-3.5 w-3.5 ${
                        themeMode === "dark"
                          ? "text-[rgb(var(--hub-accent-text))]"
                          : ""
                      }`}
                    />
                    <span>Тёмная</span>
                  </button>
                </div>
              </div>

              {/* Optical Visual Style Cards */}
              <div>
                <h3 className="mb-2.5 text-xs font-semibold text-hub-text">
                  Оптический стиль (Liquid Glass)
                </h3>
                <div
                  className={`grid grid-cols-1 gap-3.5 ${
                    ENABLE_PERSONAL_THEMES ? "sm:grid-cols-3" : "sm:grid-cols-2"
                  }`}
                >
                  {THEME_STYLE_CARDS.filter(
                    (card) => !card.personal || ENABLE_PERSONAL_THEMES,
                  ).map((card) => {
                    const selected = themeVariant === card.id;
                    const p = card.preview[themeMode];

                    return (
                      <button
                        key={card.id}
                        type="button"
                        onClick={() => onChangeThemeVariant(card.id)}
                        aria-pressed={selected}
                        className={`glass-inner-card tactile-card group flex flex-col rounded-[18px] p-3.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[rgb(var(--hub-accent))]/40 ${
                          selected
                            ? "border-[rgb(var(--hub-accent))]/70 ring-1 ring-[rgb(var(--hub-accent))]/35"
                            : ""
                        }`}
                      >
                        {/* Mini live-palette preview */}
                        <div
                          className="relative mb-3 flex h-24 w-full gap-1.5 overflow-hidden rounded-xl border p-2"
                          style={{
                            backgroundColor: p.canvas,
                            borderColor: p.surfaceBorder,
                          }}
                        >
                          {/* Mini Sidebar */}
                          <div
                            className="flex w-10 shrink-0 flex-col justify-between rounded-lg border p-1.5"
                            style={{
                              backgroundColor: p.sidebar,
                              borderColor: p.sidebarBorder,
                            }}
                          >
                            <div className="space-y-1">
                              <div
                                className="h-1.5 w-full rounded-full"
                                style={{ backgroundColor: p.accent }}
                              />
                              <div
                                className="h-1 w-4/5 rounded-full opacity-55"
                                style={{ backgroundColor: p.textLine }}
                              />
                              <div
                                className="h-1 w-3/4 rounded-full opacity-40"
                                style={{ backgroundColor: p.textLine }}
                              />
                            </div>
                            <div
                              className="h-1.5 w-4 rounded-full opacity-60"
                              style={{ backgroundColor: p.accent }}
                            />
                          </div>

                          {/* Mini TopBar + Content Plane */}
                          <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                            <div
                              className="flex h-4 items-center justify-between rounded-md border px-1.5"
                              style={{
                                backgroundColor: p.surface,
                                borderColor: p.surfaceBorder,
                              }}
                            >
                              <div
                                className="h-1 w-8 rounded-full"
                                style={{ backgroundColor: p.textLine }}
                              />
                              <div
                                className="h-1.5 w-3 rounded-full"
                                style={{ backgroundColor: p.accent }}
                              />
                            </div>
                            <div
                              className="flex flex-1 flex-col justify-between rounded-lg border p-2"
                              style={{
                                backgroundColor: p.surface,
                                borderColor: p.surfaceBorder,
                              }}
                            >
                              <div className="space-y-1">
                                <div
                                  className="h-1.5 w-3/4 rounded-full"
                                  style={{ backgroundColor: p.textLine }}
                                />
                                <div
                                  className="h-1.5 w-1/2 rounded-full opacity-70"
                                  style={{ backgroundColor: p.textLine }}
                                />
                              </div>
                              <div className="flex justify-end">
                                <div
                                  className="h-2.5 w-8 rounded"
                                  style={{ backgroundColor: p.accent }}
                                />
                              </div>
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-1.5">
                            <span className="truncate text-xs font-semibold text-hub-text">
                              {card.name}
                            </span>
                            {card.personal && (
                              <span className="shrink-0 rounded-full border border-[#007AFF]/25 bg-[#007AFF]/12 px-1.5 py-0.5 text-[10px] font-medium text-[#007AFF] dark:text-[#60A5FA]">
                                Личный
                              </span>
                            )}
                          </div>
                          {selected && (
                            <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[rgb(var(--hub-accent))] text-[rgb(var(--hub-accent-fg))] shadow-sm">
                              <Check className="h-3 w-3" strokeWidth={2.5} />
                            </span>
                          )}
                        </div>
                        <p className="mt-1 text-[11px] leading-relaxed text-hub-textMuted">
                          {card.subtitle}
                        </p>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
