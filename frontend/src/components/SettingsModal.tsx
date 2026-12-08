/** Settings glass modal: Keyring secrets, proxy Geo-Drift checks, MV3 extension pairing, and Liquid Glass theme appearance. */

import {
  Activity,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Cpu,
  Globe,
  KeyRound,
  Languages,
  Laptop,
  Lock,
  Moon,
  Palette,
  Puzzle,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  Trash2,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import { useEffect, useState } from "react";
import { GlassCheckbox } from "./GlassCheckbox";
import {
  ENABLE_PERSONAL_THEMES,
  type SavedNodeEntry,
  type SettingsTab,
  type ThemeMode,
  type ThemeVariant,
} from "../store/useHubStore";
import type {
  Contour,
  DevicePairCodeResponse,
  GeoCheckResult,
  HandoffClientInfo,
  PairedDeviceInfo,
  PairingStartResponse,
  PingResult,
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

  const handleSaveKey = async (providerId: string) => {
    const val = (secretDrafts[providerId] ?? "").trim();
    if (!val) return;
    setBusyProviderId(providerId);
    setActionError(null);
    try {
      await onSaveSecret(providerId, val);
      setSecretDrafts((prev) => ({ ...prev, [providerId]: "" }));
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Ошибка сохранения ключа",
      );
    } finally {
      setBusyProviderId(null);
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
      label: "Расширение (Контур D)",
      icon: Puzzle,
      count: handoffClients.length,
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

                    {supportsSecret && (
                      <div className="mt-3 flex flex-wrap items-center gap-2">
                        <span
                          className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                            prov.has_secret
                              ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                              : "border-[#B8A898]/40 bg-[#EAE3DA]/70 text-hub-textMuted"
                          }`}
                        >
                          {prov.has_secret ? "Ключ задан" : "Ключ не задан"}
                        </span>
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
                            prov.has_secret
                              ? "Введите новый ключ для замены..."
                              : "Вставьте API-ключ..."
                          }
                          className="glass-input min-w-[220px] flex-1 rounded-xl px-3 py-1.5 text-xs placeholder:text-hub-textMuted"
                        />
                        <button
                          type="button"
                          disabled={!draft.trim() || isBusy}
                          onClick={() => void handleSaveKey(prov.id)}
                          className="btn-amber-glass tactile-btn rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          Сохранить в Keyring
                        </button>
                        {prov.has_secret && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void handleDeleteKey(prov.id)}
                            title="Удалить ключ из Windows Credential Manager"
                            className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-hub-err/25 bg-hub-errBg px-2.5 py-1.5 text-xs font-medium text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            <span>Удалить</span>
                          </button>
                        )}
                      </div>
                    )}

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
