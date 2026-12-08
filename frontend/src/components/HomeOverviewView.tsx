import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowRight,
  BookOpen,
  Bot,
  Cpu,
  Database,
  Globe,
  MessageSquare,
  Plus,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
} from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import type { HubApiClient } from "../api/client";
import { AnimatedNumber } from "../hooks/useCountUp";
import {
  useHubStore,
  type MemoryTab,
  type SettingsTab,
  type ThemeMode,
  type ThemeVariant,
} from "../store/useHubStore";
import type {
  AuditLogEntry,
  ConversationSummary,
  LlmOpsAnalytics,
  ObsidianStatus,
  OrchestratorRun,
  ProviderStatus,
  QuotasAnalyticsResponse,
  TokensSummaryResponse,
} from "../types/api";
import { ObsidianGraphCanvas } from "./ObsidianGraphCanvas";
import { ThinkingSphere } from "./ThinkingSphere";

export interface HomeOverviewViewProps {
  apiClient: HubApiClient;
  analytics: LlmOpsAnalytics | undefined;
  tokensSummary?: TokensSummaryResponse;
  quotasAnalytics?: QuotasAnalyticsResponse;
  providers: ProviderStatus[];
  conversations: ConversationSummary[];
  orchestratorRuns: OrchestratorRun[];
  pendingApprovalsCount: number;
  onNavigateChat: (conversationId?: string) => void;
  onStartNewDialog: () => void;
  onOpenMemoryTab: (tab: MemoryTab) => void;
  onOpenObsidianNote?: (relPath: string) => void;
  onSendObsidianToChat?: (relPath: string, title: string) => void;
  onOpenOrchestrator: () => void;
  onOpenAnalytics: () => void;
  onOpenSettings: (tab?: SettingsTab) => void;
}

type NodeCategoryFilter = "all" | "channels" | "memory" | "agents";

interface EcosystemNode {
  id: string;
  title: string;
  group: Exclude<NodeCategoryFilter, "all">;
  xPct: number;
  yPct: number;
  metric: string;
  statusLabel: string;
  tone: "ok" | "copper" | "warn";
  description: string;
  actionLabel: string;
  icon: typeof Globe;
  onNavigate: () => void;
}

const FILTER_TABS: ReadonlyArray<{
  id: NodeCategoryFilter;
  label: string;
}> = [
  { id: "all", label: "Все" },
  { id: "channels", label: "Каналы" },
  { id: "memory", label: "Память" },
  { id: "agents", label: "Агенты" },
];

interface HomeChartPalette {
  donut: readonly [string, string, string, string];
  dotGrid: string;
  ringInner: string;
  ringMid: string;
  ringOuter: string;
  donutTrack: string;
  barActiveGrad: string;
  barActiveShadow: string;
  barIdleBg: string;
  sparkStop: string;
  sparkLine: string;
  reqLine: string;
  lollipopStem: string;
  lollipopHeadMain: string;
  lollipopHeadAlt: string;
  gaugeFrom: string;
  gaugeTo: string;
  gaugeTick: string;
  gaugeTrack: string;
}

const HOME_CHART_PALETTES: Record<ThemeVariant, Record<ThemeMode, HomeChartPalette>> = {
  smoked: {
    light: {
      donut: ["#9E522A", "#D9956E", "#5C3C2A", "#B69C86"],
      dotGrid: "rgba(96, 68, 48, 0.22)",
      ringInner: "rgba(158, 82, 42, 0.18)",
      ringMid: "rgba(96, 68, 48, 0.14)",
      ringOuter: "rgba(96, 68, 48, 0.1)",
      donutTrack: "rgba(96, 68, 48, 0.14)",
      barActiveGrad: "linear-gradient(to top, #9E522A, #B56840, #D9956E)",
      barActiveShadow: "0 6px 14px -4px rgba(158, 82, 42, 0.45)",
      barIdleBg: "rgba(71, 53, 42, 0.25)",
      sparkStop: "#B56840",
      sparkLine: "#9E522A",
      reqLine: "#7C3B1A",
      lollipopStem: "rgba(96, 68, 48, 0.35)",
      lollipopHeadMain: "#9E522A",
      lollipopHeadAlt: "#5C3C2A",
      gaugeFrom: "#9E522A",
      gaugeTo: "#D9956E",
      gaugeTick: "rgba(96, 68, 48, 0.35)",
      gaugeTrack: "rgba(96, 68, 48, 0.16)",
    },
    dark: {
      donut: ["#DF8E5C", "#EBB690", "#9A7D6A", "#685042"],
      dotGrid: "rgba(226, 178, 144, 0.20)",
      ringInner: "rgba(223, 142, 92, 0.24)",
      ringMid: "rgba(226, 178, 144, 0.14)",
      ringOuter: "rgba(226, 178, 144, 0.10)",
      donutTrack: "rgba(226, 178, 144, 0.16)",
      barActiveGrad: "linear-gradient(to top, #9E522A, #B56840, #D9956E)",
      barActiveShadow: "0 6px 14px -4px rgba(158, 82, 42, 0.45)",
      barIdleBg: "rgba(226, 178, 144, 0.20)",
      sparkStop: "#DF8E5C",
      sparkLine: "#DF8E5C",
      reqLine: "#E69E70",
      lollipopStem: "rgba(226, 178, 144, 0.36)",
      lollipopHeadMain: "#DF8E5C",
      lollipopHeadAlt: "#B89A84",
      gaugeFrom: "#9E522A",
      gaugeTo: "#D9956E",
      gaugeTick: "rgba(226, 178, 144, 0.36)",
      gaugeTrack: "rgba(226, 178, 144, 0.18)",
    },
  },
  alabaster: {
    light: {
      donut: ["#2E435A", "#587A9E", "#4A5A6E", "#8A9BB0"],
      dotGrid: "rgba(46, 67, 90, 0.20)",
      ringInner: "rgba(46, 67, 90, 0.20)",
      ringMid: "rgba(46, 67, 90, 0.14)",
      ringOuter: "rgba(46, 67, 90, 0.09)",
      donutTrack: "rgba(46, 67, 90, 0.14)",
      barActiveGrad: "linear-gradient(to top, #1F2F42, #2E435A, #587A9E)",
      barActiveShadow: "0 6px 14px -4px rgba(46, 67, 90, 0.38)",
      barIdleBg: "rgba(46, 67, 90, 0.20)",
      sparkStop: "#2E435A",
      sparkLine: "#2E435A",
      reqLine: "#1F2F42",
      lollipopStem: "rgba(46, 67, 90, 0.34)",
      lollipopHeadMain: "#2E435A",
      lollipopHeadAlt: "#587A9E",
      gaugeFrom: "#2E435A",
      gaugeTo: "#6E8CAE",
      gaugeTick: "rgba(46, 67, 90, 0.34)",
      gaugeTrack: "rgba(46, 67, 90, 0.15)",
    },
    dark: {
      donut: ["#7BA0C8", "#A7C3E0", "#587A9E", "#475569"],
      dotGrid: "rgba(156, 184, 214, 0.18)",
      ringInner: "rgba(123, 160, 200, 0.24)",
      ringMid: "rgba(156, 184, 214, 0.14)",
      ringOuter: "rgba(156, 184, 214, 0.09)",
      donutTrack: "rgba(156, 184, 214, 0.16)",
      barActiveGrad: "linear-gradient(to top, #3A5675, #587A9E, #9CB8D6)",
      barActiveShadow: "0 6px 14px -4px rgba(88, 122, 158, 0.44)",
      barIdleBg: "rgba(156, 184, 214, 0.20)",
      sparkStop: "#7BA0C8",
      sparkLine: "#93B4D8",
      reqLine: "#9CB8D6",
      lollipopStem: "rgba(156, 184, 214, 0.36)",
      lollipopHeadMain: "#93B4D8",
      lollipopHeadAlt: "#6E8CAE",
      gaugeFrom: "#587A9E",
      gaugeTo: "#A7C3E0",
      gaugeTick: "rgba(156, 184, 214, 0.36)",
      gaugeTrack: "rgba(156, 184, 214, 0.18)",
    },
  },
  apple: {
    light: {
      donut: ["#007AFF", "#5AC8FA", "#1E3A5F", "#8EA3BD"],
      dotGrid: "rgba(0, 122, 255, 0.18)",
      ringInner: "rgba(0, 122, 255, 0.20)",
      ringMid: "rgba(0, 122, 255, 0.13)",
      ringOuter: "rgba(0, 122, 255, 0.08)",
      donutTrack: "rgba(0, 122, 255, 0.13)",
      barActiveGrad: "linear-gradient(to top, #0062D6, #007AFF, #5AC8FA)",
      barActiveShadow: "0 6px 14px -4px rgba(0, 122, 255, 0.42)",
      barIdleBg: "rgba(11, 13, 18, 0.14)",
      sparkStop: "#007AFF",
      sparkLine: "#007AFF",
      reqLine: "#0062D6",
      lollipopStem: "rgba(0, 122, 255, 0.32)",
      lollipopHeadMain: "#007AFF",
      lollipopHeadAlt: "#374E6B",
      gaugeFrom: "#0062D6",
      gaugeTo: "#5AC8FA",
      gaugeTick: "rgba(0, 122, 255, 0.34)",
      gaugeTrack: "rgba(0, 122, 255, 0.15)",
    },
    dark: {
      donut: ["#0A84FF", "#64D2FF", "#3B7AD6", "#586E8C"],
      dotGrid: "rgba(90, 172, 255, 0.18)",
      ringInner: "rgba(10, 132, 255, 0.24)",
      ringMid: "rgba(90, 172, 255, 0.14)",
      ringOuter: "rgba(90, 172, 255, 0.09)",
      donutTrack: "rgba(90, 172, 255, 0.16)",
      barActiveGrad: "linear-gradient(to top, #0066D6, #0A84FF, #64D2FF)",
      barActiveShadow: "0 6px 14px -4px rgba(10, 132, 255, 0.46)",
      barIdleBg: "rgba(220, 232, 252, 0.18)",
      sparkStop: "#0A84FF",
      sparkLine: "#5AACFF",
      reqLine: "#64D2FF",
      lollipopStem: "rgba(90, 172, 255, 0.36)",
      lollipopHeadMain: "#0A84FF",
      lollipopHeadAlt: "#84A7D6",
      gaugeFrom: "#0A84FF",
      gaugeTo: "#64D2FF",
      gaugeTick: "rgba(90, 172, 255, 0.36)",
      gaugeTrack: "rgba(90, 172, 255, 0.18)",
    },
  },
};

function formatRelativeTime(isoDate: string): string {
  const ts = Date.parse(isoDate);
  if (!Number.isFinite(ts)) return "недавно";
  const diffSec = Math.max(0, Math.round((Date.now() - ts) / 1000));
  if (diffSec < 60) return "только что";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}м`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}ч`;
  const days = Math.floor(hrs / 24);
  return `${days}д`;
}

function buildSparklinePaths(
  values: number[],
  width: number,
  height: number,
): { linePath: string; areaPath: string } {
  const safe = values.length >= 2 ? values : [0, values[0] ?? 0];
  const minVal = Math.min(...safe);
  const maxVal = Math.max(...safe);
  const span = Math.max(1e-6, maxVal - minVal);
  const padY = 4;
  const usableH = Math.max(4, height - padY * 2);

  const pts = safe.map((v, i) => {
    const x = (i / Math.max(1, safe.length - 1)) * width;
    const norm = maxVal === minVal ? 0.55 : (v - minVal) / span;
    const y = height - padY - norm * usableH;
    return { x, y };
  });

  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 1; i < pts.length; i++) {
    const prev = pts[i - 1];
    const curr = pts[i];
    const midX = ((prev.x + curr.x) / 2).toFixed(1);
    d += ` C ${midX} ${prev.y.toFixed(1)}, ${midX} ${curr.y.toFixed(1)}, ${curr.x.toFixed(1)} ${curr.y.toFixed(1)}`;
  }

  const areaPath = `${d} L ${width.toFixed(1)} ${height.toFixed(1)} L 0 ${height.toFixed(1)} Z`;
  return { linePath: d, areaPath };
}

function padLastSevenDays(
  byDay: LlmOpsAnalytics["by_day"] | undefined,
): Array<{
  dateKey: string;
  shortLabel: string;
  requests: number;
  costUsd: number;
}> {
  const map = new Map<string, { requests: number; costUsd: number }>();
  for (const item of byDay ?? []) {
    map.set(item.date, { requests: item.requests, costUsd: item.cost_usd });
  }

  const out: Array<{
    dateKey: string;
    shortLabel: string;
    requests: number;
    costUsd: number;
  }> = [];
  const today = new Date();
  const fmt = new Intl.DateTimeFormat("ru-RU", { weekday: "short" });

  for (let offset = 6; offset >= 0; offset--) {
    const d = new Date(today);
    d.setDate(today.getDate() - offset);
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    const key = `${yyyy}-${mm}-${dd}`;
    const hit = map.get(key);
    const labelRaw = fmt.format(d).replace(".", "");
    out.push({
      dateKey: key,
      shortLabel: labelRaw.charAt(0).toUpperCase() + labelRaw.slice(1, 2),
      requests: hit?.requests ?? 0,
      costUsd: hit?.costUsd ?? 0,
    });
  }
  return out;
}

export function HomeOverviewView({
  apiClient,
  analytics,
  tokensSummary,
  quotasAnalytics,
  providers,
  conversations,
  orchestratorRuns,
  pendingApprovalsCount,
  onNavigateChat,
  onStartNewDialog,
  onOpenMemoryTab,
  onOpenObsidianNote,
  onSendObsidianToChat,
  onOpenOrchestrator,
  onOpenAnalytics,
  onOpenSettings,
}: HomeOverviewViewProps) {
  const [sceneViewMode, setSceneViewMode] = useState<"ecosystem" | "graph">(
    "ecosystem",
  );
  const [nodeFilter, setNodeFilter] = useState<NodeCategoryFilter>("all");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [barMetric, setBarMetric] = useState<"requests" | "cost">("requests");
  const [hoveredBarIdx, setHoveredBarIdx] = useState<number | null>(null);
  const [chartsAnimated, setChartsAnimated] = useState(false);
  const themeVariant = useHubStore((s) => s.themeVariant);
  const themeMode = useHubStore((s) => s.themeMode);
  const chartTheme =
    HOME_CHART_PALETTES[themeVariant]?.[themeMode] ??
    HOME_CHART_PALETTES.smoked[themeMode];

  const areaGradId = useId();
  const gaugeGradId = useId();

  useEffect(() => {
    const raf = window.requestAnimationFrame(() => setChartsAnimated(true));
    return () => window.cancelAnimationFrame(raf);
  }, []);

  const obsidianStatusQuery = useQuery({
    queryKey: ["home-obsidian-status"],
    queryFn: () => apiClient.getObsidianStatus(),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const obsidianGraphQuery = useQuery({
    queryKey: ["home-obsidian-graph"],
    queryFn: () => apiClient.getObsidianGraph(250),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const auditPreviewQuery = useQuery({
    queryKey: ["home-audit-preview"],
    queryFn: () => apiClient.listAuditLogs({ limit: 6 }),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const catalogSummaryQuery = useQuery({
    queryKey: ["providers-catalog-summary"],
    queryFn: () =>
      apiClient.getProvidersCatalog({ limit: 1, enabled_only: true }),
    staleTime: 25_000,
    refetchOnWindowFocus: false,
  });

  const obsidianStatus: ObsidianStatus | undefined = obsidianStatusQuery.data;
  const auditLogs: AuditLogEntry[] = useMemo(
    () => auditPreviewQuery.data ?? [],
    [auditPreviewQuery.data],
  );

  // --- Metrics summary ---
  const enabledProviders = useMemo(
    () => providers.filter((p) => p.enabled),
    [providers],
  );
  const healthyEnabledProviders = useMemo(
    () =>
      enabledProviders.filter(
        (p) =>
          p.circuit_state === "CLOSED" &&
          p.health !== "GEO_BLOCKED" &&
          p.health !== "UNAVAILABLE",
      ),
    [enabledProviders],
  );
  const healthPct =
    enabledProviders.length > 0
      ? Math.round(
          (healthyEnabledProviders.length / enabledProviders.length) * 100,
        )
      : 100;

  const directApiCount = enabledProviders.filter(
    (p) => p.contour === "direct_api",
  ).length;
  const localRuntimeCount = enabledProviders.filter(
    (p) => p.contour === "local_runtime",
  ).length;
  const cliBridgeCount = enabledProviders.filter(
    (p) => p.contour === "cli_agent_bridge",
  ).length;

  const catalogModelStats = useMemo(() => {
    let activeFromProviders = 0;
    let freeFromProviders = 0;
    for (const p of enabledProviders) {
      if (p.id === "mock" || p.id === "mock_cli") continue;
      for (const m of p.models) {
        if (!m.enabled) continue;
        activeFromProviders += 1;
        if (m.is_free || m.cost_tier === "local_free") {
          freeFromProviders += 1;
        }
      }
    }
    const catData = catalogSummaryQuery.data;
    const activeModels = Math.max(
      activeFromProviders,
      catData?.total ?? 0,
    );
    const freeModels = Math.max(
      freeFromProviders,
      catData?.available_free_models ?? 0,
    );
    return { activeModels, freeModels };
  }, [catalogSummaryQuery.data, enabledProviders]);

  const totalRequests = analytics?.total_requests ?? 0;
  const totalTokens =
    (analytics?.total_prompt_tokens ?? 0) +
    (analytics?.total_completion_tokens ?? 0);
  const hasSavings = (analytics?.estimated_savings_usd ?? 0) > 0;
  const primaryMoneyUsd = hasSavings
    ? analytics!.estimated_savings_usd
    : (analytics?.total_cost_usd ?? 0);

  // --- Ecosystem spatial nodes ---
  const ecosystemNodes: EcosystemNode[] = useMemo(
    () => [
      {
        id: "contour-a",
        title: "Контур A · API",
        group: "channels",
        xPct: 19,
        yPct: 24,
        metric: `${directApiCount} активн.`,
        statusLabel: directApiCount > 0 ? "Онлайн" : "Настроить",
        tone: directApiCount > 0 ? "ok" : "warn",
        description:
          "Прямые облачные шлюзы (LiteLLM/HTTPX) с локальными ключами Keyring и per-provider proxy.",
        actionLabel: "Провайдеры",
        icon: Globe,
        onNavigate: () => onOpenSettings("providers"),
      },
      {
        id: "contour-b",
        title: "Контур B · Локальный",
        group: "channels",
        xPct: 50,
        yPct: 18,
        metric: `${localRuntimeCount} узл.`,
        statusLabel: localRuntimeCount > 0 ? "Локально" : "Не активен",
        tone: localRuntimeCount > 0 ? "ok" : "copper",
        description:
          "Локальные рантаймы (Ollama / LM Studio) без внешнего трафика и расхода квот.",
        actionLabel: "Каналы B",
        icon: Cpu,
        onNavigate: () => onOpenSettings("providers"),
      },
      {
        id: "contour-c",
        title: "Контур C · CLI",
        group: "agents",
        xPct: 68,
        yPct: 48,
        metric: `${orchestratorRuns.length} прог.`,
        statusLabel: `${cliBridgeCount} CLI`,
        tone: "copper",
        description:
          "Изолированные агенты кода (ConPTY + Windows Job Objects + git worktree).",
        actionLabel: "Оркестратор",
        icon: Workflow,
        onNavigate: onOpenOrchestrator,
      },
      {
        id: "obsidian-rag",
        title: "Obsidian RAG",
        group: "memory",
        xPct: 26,
        yPct: 68,
        metric: `${obsidianStatus?.notes_count ?? 0} замет.`,
        statusLabel: obsidianStatus?.vault_configured
          ? obsidianStatus.sync_status
          : "Не задан",
        tone: obsidianStatus?.vault_configured ? "ok" : "copper",
        description: `Гибридный поиск FTS5 + sqlite-vec (${obsidianStatus?.chunks_count ?? 0} чанков), авто-RAG в диалогах.`,
        actionLabel: "Память",
        icon: Database,
        onNavigate: () => onOpenMemoryTab("obsidian"),
      },
      {
        id: "mcp-guardrails",
        title: "MCP & Guardrails",
        group: "agents",
        xPct: 45,
        yPct: 44,
        metric:
          pendingApprovalsCount > 0
            ? `${pendingApprovalsCount} HITL`
            : "Защита OK",
        statusLabel: pendingApprovalsCount > 0 ? "Ожидает HITL" : "Штатно",
        tone: pendingApprovalsCount > 0 ? "warn" : "ok",
        description:
          "Двусторонний MCP-мост, SafePathResolver Windows 11 и подтверждение опасных команд.",
        actionLabel: "MCP и HITL",
        icon: ShieldCheck,
        onNavigate: () => onOpenMemoryTab("mcp"),
      },
    ],
    [
      cliBridgeCount,
      directApiCount,
      localRuntimeCount,
      obsidianStatus?.chunks_count,
      obsidianStatus?.notes_count,
      obsidianStatus?.sync_status,
      obsidianStatus?.vault_configured,
      onOpenMemoryTab,
      onOpenOrchestrator,
      onOpenSettings,
      orchestratorRuns.length,
      pendingApprovalsCount,
    ],
  );

  const selectedNode = useMemo(
    () => ecosystemNodes.find((n) => n.id === selectedNodeId) ?? null,
    [ecosystemNodes, selectedNodeId],
  );

  // --- Donut Ring segments ---
  const donutData = useMemo(() => {
    const raw = (analytics?.by_provider ?? []).filter((p) => p.requests > 0);
    let slices: Array<{ id: string; label: string; value: number }> = [];
    let isFallback = false;

    if (raw.length > 0) {
      const sorted = [...raw].sort((a, b) => b.requests - a.requests);
      const top = sorted.slice(0, 3);
      const restSum = sorted
        .slice(3)
        .reduce((acc, item) => acc + item.requests, 0);
      slices = top.map((p) => {
        const matched = providers.find((pr) => pr.id === p.provider_id);
        return {
          id: p.provider_id,
          label: matched?.display_name ?? p.provider_id,
          value: p.requests,
        };
      });
      if (restSum > 0) {
        slices.push({ id: "other", label: "Прочие", value: restSum });
      }
    } else {
      isFallback = true;
      const byContour = [
        { id: "direct_api", label: "Контур A · API", value: directApiCount },
        {
          id: "local_runtime",
          label: "Контур B · Лок.",
          value: localRuntimeCount,
        },
        {
          id: "cli_agent_bridge",
          label: "Контур C · CLI",
          value: cliBridgeCount,
        },
      ].filter((s) => s.value > 0);
      slices =
        byContour.length > 0
          ? byContour
          : [
              { id: "api", label: "Контур A · API", value: 1 },
              { id: "local", label: "Локальные", value: 1 },
            ];
    }

    const sum = Math.max(
      1,
      slices.reduce((acc, s) => acc + s.value, 0),
    );
    const radius = 37;
    const circumference = 2 * Math.PI * radius;
    const gap = slices.length > 1 ? 6 : 0;

    const palette = chartTheme.donut;
    let cursorRatio = 0;
    const computed = slices.map((s, idx) => {
      const ratio = s.value / sum;
      const pct = Math.round(ratio * 100);
      const segLen = Math.max(4, ratio * circumference - gap);
      const dashOffset = -(cursorRatio * circumference);
      cursorRatio += ratio;
      return {
        ...s,
        pct,
        color: palette[idx % palette.length],
        segLen,
        circumference,
        dashOffset,
      };
    });

    return { slices: computed, isFallback, total: raw.length > 0 ? sum : 0 };
  }, [
    analytics?.by_provider,
    chartTheme.donut,
    cliBridgeCount,
    directApiCount,
    localRuntimeCount,
    providers,
  ]);

  // --- 7-day Pill Bars & Sparklines ---
  const days7 = useMemo(
    () => padLastSevenDays(analytics?.by_day),
    [analytics?.by_day],
  );

  const maxDayMetric = useMemo(() => {
    let maxVal = 0;
    for (const d of days7) {
      const v = barMetric === "requests" ? d.requests : d.costUsd;
      if (v > maxVal) maxVal = v;
    }
    return maxVal > 0 ? maxVal : 1;
  }, [barMetric, days7]);

  const peakBarIdx = useMemo(() => {
    let bestIdx = days7.length - 1;
    let bestVal = -1;
    days7.forEach((d, idx) => {
      const v = barMetric === "requests" ? d.requests : d.costUsd;
      if (v >= bestVal && v > 0) {
        bestVal = v;
        bestIdx = idx;
      }
    });
    return bestVal > 0 ? bestIdx : -1;
  }, [barMetric, days7]);

  const costSpark = useMemo(
    () =>
      buildSparklinePaths(
        days7.map((d) => d.costUsd),
        108,
        34,
      ),
    [days7],
  );

  const reqSpark = useMemo(
    () =>
      buildSparklinePaths(
        days7.map((d) => d.requests),
        108,
        34,
      ),
    [days7],
  );

  // Lollipop heights for active channels (6 stems max)
  const lollipopStems = useMemo(() => {
    const sample = enabledProviders.slice(0, 6);
    if (sample.length === 0) return [0.35, 0.55, 0.4, 0.7];
    return sample.map((p) => {
      if (p.circuit_state !== "CLOSED" || p.health === "GEO_BLOCKED") {
        return 0.28;
      }
      const q = p.quotas[0];
      if (!q || q.quota_mode === "unlimited_local") return 0.92;
      if (q.limit_units > 0) {
        return Math.max(
          0.3,
          Math.min(0.95, 1 - q.used_units / Math.max(1, q.limit_units)),
        );
      }
      return 0.82;
    });
  }, [enabledProviders]);

  // Gauge semi-circle arc math (180 degrees)
  const gaugeRadius = 32;
  const gaugeArcLength = Math.PI * gaugeRadius;
  const gaugeFilledLength =
    (Math.max(0, Math.min(100, healthPct)) / 100) * gaugeArcLength;

  // --- Segmented Process Progress Card ---
  const processSummary = useMemo(() => {
    const latestRun = orchestratorRuns[0];
    if (latestRun) {
      const total = Math.max(1, latestRun.tasks.length);
      const done = latestRun.tasks.filter(
        (t) => t.status === "COMPLETED" || t.status === "SKIPPED",
      ).length;
      const pct =
        latestRun.status === "COMPLETED"
          ? 100
          : Math.round((done / total) * 100);
      return {
        kind: "orchestrator" as const,
        title: "Оркестратор задач",
        subtitle: latestRun.goal_summary || `Прогон ${latestRun.id.slice(0, 8)}`,
        pct,
        badge: latestRun.status,
        onClick: onOpenOrchestrator,
      };
    }

    const notesCount = obsidianStatus?.notes_count ?? 0;
    const pct = obsidianStatus?.vault_configured
      ? obsidianStatus.sync_status === "IDLE"
        ? 100
        : 62
      : notesCount > 0
        ? 80
        : 20;
    return {
      kind: "obsidian" as const,
      title: "База знаний Obsidian",
      subtitle: obsidianStatus?.vault_configured
        ? `${notesCount} заметок · ${obsidianStatus.chunks_count} чанков`
        : "Укажите путь к Vault для локального RAG",
      pct,
      badge: obsidianStatus?.sync_status ?? "IDLE",
      onClick: () => onOpenMemoryTab("obsidian"),
    };
  }, [obsidianStatus, onOpenMemoryTab, onOpenOrchestrator, orchestratorRuns]);

  // --- Recent Events list (3-4 crisp lines) ---
  const recentEvents = useMemo(() => {
    type EventRow = {
      id: string;
      monogram: string;
      title: string;
      detail: string;
      timeIso: string;
      onClick: () => void;
    };

    const items: EventRow[] = [];

    for (const conv of conversations.slice(0, 2)) {
      items.push({
        id: `conv-${conv.id}`,
        monogram: "ЧТ",
        title: conv.title || "Новый диалог",
        detail: `${conv.message_count} сообщ. в локальной истории`,
        timeIso: conv.updated_at,
        onClick: () => onNavigateChat(conv.id),
      });
    }

    for (const entry of auditLogs.slice(0, 2)) {
      items.push({
        id: `audit-${entry.id}`,
        monogram: entry.severity === "INFO" ? "ОК" : "АУ",
        title: entry.event_type,
        detail: entry.target_id
          ? `${entry.actor} · ${entry.target_id}`
          : entry.actor,
        timeIso: entry.created_at,
        onClick: onOpenAnalytics,
      });
    }

    if (items.length === 0) {
      items.push({
        id: "ready",
        monogram: "ГТ",
        title: "Шлюз OmniAI Hub готов",
        detail: `${healthyEnabledProviders.length} активных провайдеров локально`,
        timeIso: new Date().toISOString(),
        onClick: onStartNewDialog,
      });
    }

    return items
      .sort((a, b) => Date.parse(b.timeIso) - Date.parse(a.timeIso))
      .slice(0, 4);
  }, [
    auditLogs,
    conversations,
    healthyEnabledProviders.length,
    onNavigateChat,
    onOpenAnalytics,
    onStartNewDialog,
  ]);

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-transparent px-5 py-5">
      <div className="motion-stagger mx-auto grid w-full max-w-7xl grid-cols-12 gap-4">
        {/* LEFT COLUMN (8/12) */}
        <div className="col-span-12 flex flex-col gap-4 xl:col-span-8">
          {/* Top Spatial Hub Ecosystem Scene */}
          <section className="glass-inner-card relative flex min-h-[315px] flex-1 flex-col justify-between overflow-hidden rounded-[22px] p-5">
            {/* Subtle Concentric Orbits + Dotted Coordinate Grid */}
            <svg
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 h-full w-full opacity-75"
              viewBox="0 0 800 380"
              preserveAspectRatio="xMidYMid slice"
            >
              <defs>
                <pattern
                  id="hub-dot-grid"
                  width="24"
                  height="24"
                  patternUnits="userSpaceOnUse"
                >
                  <circle
                    cx="2"
                    cy="2"
                    r="1"
                    fill={chartTheme.dotGrid}
                  />
                </pattern>
              </defs>
              <rect width="800" height="380" fill="url(#hub-dot-grid)" />
              <circle
                cx="370"
                cy="195"
                r="88"
                fill="none"
                stroke={chartTheme.ringInner}
                strokeDasharray="4 5"
              />
              <circle
                cx="370"
                cy="195"
                r="158"
                fill="none"
                stroke={chartTheme.ringMid}
              />
              <circle
                cx="370"
                cy="195"
                r="235"
                fill="none"
                stroke={chartTheme.ringOuter}
                strokeDasharray="3 6"
              />
            </svg>

            {/* Scene Header + Mode Switch + Vertical Filter Rail */}
            <div className="relative z-10 flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <span className="inline-flex h-7 w-7 items-center justify-center rounded-xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]">
                    <Sparkles className="h-3.5 w-3.5" />
                  </span>
                  <h2 className="text-sm font-semibold tracking-tight text-hub-text">
                    {sceneViewMode === "graph"
                      ? "Граф связей Obsidian"
                      : "Экосистема OmniAI Hub"}
                  </h2>
                </div>
                <p className="mt-1 text-xs text-hub-textSecondary">
                  {sceneViewMode === "graph"
                    ? obsidianGraphQuery.data?.vault_configured
                      ? `${obsidianGraphQuery.data.stats.total_nodes} заметок · ${obsidianGraphQuery.data.stats.total_edges} связей`
                      : "Живая карта заметок, [[wikilinks]] и относительных ссылок"
                    : "Локальные контуры маршрутизации, память Obsidian и агенты"}
                </p>
              </div>

              <div className="flex flex-col items-end gap-2">
                <div
                  role="tablist"
                  aria-label="Режим обзора экосистемы"
                  className="glass-segmented inline-flex items-center gap-0.5 rounded-2xl p-1"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={sceneViewMode === "ecosystem"}
                    onClick={() => setSceneViewMode("ecosystem")}
                    className={`tactile-btn rounded-xl px-2.5 py-1 text-[11px] font-medium ${
                      sceneViewMode === "ecosystem"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    Экосистема
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={sceneViewMode === "graph"}
                    onClick={() => setSceneViewMode("graph")}
                    className={`tactile-btn rounded-xl px-2.5 py-1 text-[11px] font-medium ${
                      sceneViewMode === "graph"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    Граф Obsidian
                  </button>
                </div>

                {/* Compact Vertical Glass Filters (Ecosystem view only) */}
                {sceneViewMode === "ecosystem" && (
                  <div
                    role="tablist"
                    aria-label="Фильтр узлов экосистемы"
                    className="glass-segmented flex flex-col gap-0.5 rounded-2xl p-1"
                  >
                    {FILTER_TABS.map((tab) => {
                      const active = nodeFilter === tab.id;
                      return (
                        <button
                          key={tab.id}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          onClick={() => setNodeFilter(tab.id)}
                          className={`tactile-btn rounded-xl px-2.5 py-1 text-left text-[11px] font-medium transition ${
                            active
                              ? "glass-segmented-tab-active text-hub-text"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          {tab.label}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>

            {sceneViewMode === "graph" ? (
              <div className="view-enter relative z-10 mt-3 flex min-h-[265px] flex-1 flex-col">
                <ObsidianGraphCanvas
                  graph={obsidianGraphQuery.data}
                  isLoading={obsidianGraphQuery.isFetching}
                  compact
                  onOpenNote={(relPath) =>
                    onOpenObsidianNote
                      ? onOpenObsidianNote(relPath)
                      : onOpenMemoryTab("obsidian")
                  }
                  onCreateNote={(relPath) =>
                    onOpenObsidianNote
                      ? onOpenObsidianNote(relPath)
                      : onOpenMemoryTab("obsidian")
                  }
                  onSendToChat={(relPath, title) => {
                    if (onSendObsidianToChat) {
                      onSendObsidianToChat(relPath, title);
                    } else {
                      onStartNewDialog();
                    }
                  }}
                  onConfigureVault={() => onOpenMemoryTab("obsidian")}
                  className="min-h-[265px] flex-1"
                />
              </div>
            ) : (
              <>

            {/* Interactive Spatial Nodes Field */}
            <div className="relative z-10 my-3 min-h-[165px] flex-1">
              {/* Desktop spatial layout */}
              <div className="hidden h-full min-h-[165px] md:block">
                {ecosystemNodes.map((node) => {
                  const Icon = node.icon;
                  const isDimmed =
                    nodeFilter !== "all" && node.group !== nodeFilter;
                  const isSelected = selectedNodeId === node.id;
                  return (
                    <button
                      key={node.id}
                      type="button"
                      onClick={() =>
                        setSelectedNodeId((prev) =>
                          prev === node.id ? null : node.id,
                        )
                      }
                      style={{
                        left: `${node.xPct}%`,
                        top: `${node.yPct}%`,
                        transform: "translate(-50%, -50%)",
                      }}
                      className={`tactile-btn absolute inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-medium shadow-sm backdrop-blur-md transition ${
                        isSelected
                          ? "border-[#9E522A] bg-[rgba(255,250,244,0.96)] text-hub-text ring-2 ring-[#9E522A]/25"
                          : "border-[#604430]/28 bg-[rgba(252,248,243,0.88)] text-hub-text hover:border-[#9E522A]/55"
                      } ${isDimmed ? "opacity-30" : "opacity-100"}`}
                    >
                      <span
                        className={`h-2 w-2 rounded-full ${
                          node.tone === "ok"
                            ? "bg-hub-ok"
                            : node.tone === "warn"
                              ? "bg-hub-warn"
                              : "bg-[#9E522A]"
                        }`}
                      />
                      <Icon className="h-3.5 w-3.5 text-[#7C3B1A]" />
                      <span className="whitespace-nowrap">{node.title}</span>
                      <span className="tabular-nums rounded-full bg-[#604430]/10 px-1.5 py-0.5 text-[10px] font-semibold text-[#7C3B1A]">
                        {node.metric}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* Mobile clean wrapped layout */}
              <div className="flex flex-wrap gap-2 md:hidden">
                {ecosystemNodes
                  .filter(
                    (n) => nodeFilter === "all" || n.group === nodeFilter,
                  )
                  .map((node) => {
                    const Icon = node.icon;
                    const isSelected = selectedNodeId === node.id;
                    return (
                      <button
                        key={node.id}
                        type="button"
                        onClick={() =>
                          setSelectedNodeId((prev) =>
                            prev === node.id ? null : node.id,
                          )
                        }
                        className={`tactile-btn inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium ${
                          isSelected
                            ? "border-[#9E522A] bg-white text-hub-text"
                            : "border-[#604430]/25 bg-white/80 text-hub-text"
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5 text-[#7C3B1A]" />
                        <span>{node.title}</span>
                      </button>
                    );
                  })}
              </div>

              {/* Embedded Floating Inspector Popover on Node Click */}
              {selectedNode && (
                <div className="submenu-reveal absolute bottom-1 left-0 z-20 w-full max-w-sm rounded-2xl border border-[#604430]/28 bg-[rgba(253,249,244,0.95)] p-3.5 shadow-lg backdrop-blur-md">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <selectedNode.icon className="h-4 w-4 text-[#7C3B1A]" />
                      <span className="text-xs font-semibold text-hub-text">
                        {selectedNode.title}
                      </span>
                      <span className="rounded-full border border-[#9E522A]/35 bg-[rgba(158,82,42,0.12)] px-2 py-0.5 text-[10px] font-semibold text-[#7C3B1A]">
                        {selectedNode.statusLabel}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedNodeId(null)}
                      aria-label="Закрыть инспектор узла"
                      className="rounded-full p-1 text-hub-textMuted hover:bg-[#604430]/10 hover:text-hub-text"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-hub-textSecondary">
                    {selectedNode.description}
                  </p>
                  <div className="mt-2.5 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={selectedNode.onNavigate}
                      className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px]"
                    >
                      <span>{selectedNode.actionLabel}</span>
                      <ArrowRight className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      onClick={onStartNewDialog}
                      className="tactile-btn inline-flex items-center gap-1 rounded-full border border-[#604430]/25 bg-white/80 px-3 py-1 text-[11px] font-medium text-hub-text hover:bg-white"
                    >
                      <span>Новый диалог →</span>
                    </button>
                  </div>
                </div>
              )}
            </div>

            {/* Scene Footer: Interactive Live 3D ThinkingSphere Accent + Quick CTA */}
            <div className="relative z-10 flex flex-wrap items-end justify-between gap-3 pt-1">
              <div className="flex items-center gap-2.5">
                <ThinkingSphere
                  state="idle"
                  particleCount={850}
                  color="#7C3B1A"
                  className="h-16 w-20 rounded-xl"
                />
                <div className="text-[11px] text-hub-textMuted">
                  <div className="font-medium text-hub-textSecondary">
                    Живое ядро шлюза
                  </div>
                  <span>Потяните сферу для вращения</span>
                </div>
              </div>

              <button
                type="button"
                onClick={onStartNewDialog}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Новый диалог →</span>
              </button>
            </div>
              </>
            )}
          </section>

          {/* Bottom Pair of Infographics */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {/* Infographic 1: Donut Ring */}
            <section className="glass-inner-card flex flex-col justify-between rounded-[22px] p-5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-hub-text">
                  Распределение запросов
                </h3>
                <span className="rounded-full border border-[#604430]/20 bg-white/65 px-2 py-0.5 text-[10px] font-medium text-hub-textMuted">
                  {donutData.isFallback ? "По каналам" : "Провайдеры"}
                </span>
              </div>

              <div className="mt-4 flex items-center gap-4">
                <div className="relative h-28 w-28 shrink-0">
                  <svg
                    viewBox="0 0 100 100"
                    className="h-full w-full -rotate-90"
                  >
                    <circle
                      cx="50"
                      cy="50"
                      r="37"
                      fill="none"
                      stroke={chartTheme.donutTrack}
                      strokeWidth="11"
                    />
                    {donutData.slices.map((slice, idx) => (
                      <circle
                        key={slice.id}
                        cx="50"
                        cy="50"
                        r="37"
                        fill="none"
                        stroke={slice.color}
                        strokeWidth="11"
                        strokeLinecap="round"
                        strokeDasharray={`${chartsAnimated ? slice.segLen : 0} ${slice.circumference}`}
                        strokeDashoffset={slice.dashOffset}
                        style={{
                          transition:
                            "stroke-dasharray 1120ms var(--ease-luxury), stroke-dashoffset 1120ms var(--ease-luxury)",
                          transitionDelay: `${idx * 70}ms`,
                        }}
                      />
                    ))}
                  </svg>
                  <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                    <AnimatedNumber
                      value={donutData.isFallback ? enabledProviders.length : totalRequests}
                      className="text-lg font-bold tracking-tight text-hub-text"
                    />
                    <span className="text-[10px] font-medium text-hub-textMuted">
                      {donutData.isFallback ? "каналов" : "запр."}
                    </span>
                  </div>
                </div>

                <div className="min-w-0 flex-1 space-y-2">
                  {donutData.slices.map((slice) => (
                    <div
                      key={slice.id}
                      className="flex items-center justify-between gap-2 text-xs"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-full"
                          style={{ backgroundColor: slice.color }}
                        />
                        <span className="truncate text-hub-textSecondary">
                          {slice.label}
                        </span>
                      </div>
                      <span className="tabular-nums shrink-0 text-sm font-semibold text-hub-text">
                        {slice.pct}%
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            {/* Infographic 2: Vertical Pill Bars */}
            <section className="glass-inner-card flex flex-col justify-between rounded-[22px] p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-hub-text">
                  Активность и расход
                </h3>
                <div
                  role="group"
                  aria-label="Метрика графика"
                  className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
                >
                  <button
                    type="button"
                    onClick={() => setBarMetric("requests")}
                    className={`rounded-lg px-2 py-0.5 text-[10px] font-medium ${
                      barMetric === "requests"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary"
                    }`}
                  >
                    Запросы
                  </button>
                  <button
                    type="button"
                    onClick={() => setBarMetric("cost")}
                    className={`rounded-lg px-2 py-0.5 text-[10px] font-medium ${
                      barMetric === "cost"
                        ? "glass-segmented-tab-active text-hub-text"
                        : "text-hub-textSecondary"
                    }`}
                  >
                    Расход
                  </button>
                </div>
              </div>

              <div className="mt-5 grid h-28 grid-cols-7 items-end gap-2 pt-5">
                {days7.map((day, idx) => {
                  const val =
                    barMetric === "requests" ? day.requests : day.costUsd;
                  const pctHeight = Math.max(
                    12,
                    Math.round((val / maxDayMetric) * 100),
                  );
                  const isHighlighted =
                    hoveredBarIdx === idx ||
                    (hoveredBarIdx === null && peakBarIdx === idx);
                  return (
                    <div
                      key={day.dateKey}
                      onMouseEnter={() => setHoveredBarIdx(idx)}
                      onMouseLeave={() => setHoveredBarIdx(null)}
                      className="relative flex h-full flex-col items-center justify-end gap-1.5"
                    >
                      {hoveredBarIdx === idx && (
                        <div className="glass-model-popover pointer-events-none absolute -top-7 left-1/2 z-20 -translate-x-1/2 whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-semibold text-hub-text shadow-sm">
                          {barMetric === "requests"
                            ? `${day.requests} запр.`
                            : `$${day.costUsd.toFixed(4)}`}
                        </div>
                      )}
                      <div className="flex h-full w-full items-end justify-center">
                        <div
                          style={{
                            height: chartsAnimated ? `${pctHeight}%` : "12%",
                            animationDelay: `${idx * 70}ms`,
                            transition:
                              "height 1100ms var(--ease-luxury), background-color 420ms var(--ease-luxury)",
                            transitionDelay: `${idx * 70}ms`,
                            backgroundImage: isHighlighted
                              ? chartTheme.barActiveGrad
                              : undefined,
                            backgroundColor: isHighlighted
                              ? undefined
                              : chartTheme.barIdleBg,
                            boxShadow: isHighlighted
                              ? chartTheme.barActiveShadow
                              : undefined,
                          }}
                          className="bar-pill-grow w-4 max-w-full rounded-full hover:opacity-90"
                        />
                      </div>
                      <span className="text-[10px] font-medium text-hub-textMuted">
                        {day.shortLabel}
                      </span>
                    </div>
                  );
                })}
              </div>
            </section>
          </div>
        </div>

        {/* RIGHT COLUMN (4/12) */}
        <div className="col-span-12 flex flex-col gap-4 xl:col-span-4">
          {/* Card 1: Unified 2x2 System Overview */}
          <section className="glass-inner-card rounded-[22px] p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <h3 className="text-sm font-semibold text-hub-text">
                  Обзор системы
                </h3>
                <button
                  type="button"
                  onClick={() => onOpenSettings("providers")}
                  title="Открыть динамический каталог моделей"
                  className="tabular-nums truncate rounded-full border border-[#9E522A]/30 bg-[rgba(158,82,42,0.12)] px-2 py-0.5 text-[10px] font-semibold text-[#7C3B1A] transition hover:bg-[rgba(158,82,42,0.20)]"
                >
                  {catalogModelStats.activeModels} мод. ·{" "}
                  {catalogModelStats.freeModels} free
                </button>
              </div>
              <button
                type="button"
                onClick={onOpenAnalytics}
                className="shrink-0 text-[11px] font-medium text-[#7C3B1A] hover:underline"
              >
                Отчёт →
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {/* Top-Left: Savings / Spend + Area Sparkline */}
              <div className="rounded-2xl border border-[#604430]/20 bg-white/55 p-3">
                <div className="flex items-center justify-between gap-1 text-[11px] text-hub-textSecondary">
                  <span>{hasSavings ? "Экономия" : "Расход"}</span>
                  <span className="rounded-full bg-[rgba(158,82,42,0.14)] px-1.5 py-0.5 text-[9px] font-semibold text-[#7C3B1A]">
                    {hasSavings ? "Опт." : "USD"}
                  </span>
                </div>
                <div className="mt-1 text-base font-bold tracking-tight text-hub-text">
                  <AnimatedNumber
                    value={primaryMoneyUsd}
                    decimals={primaryMoneyUsd < 1 ? 4 : 2}
                    prefix="$"
                  />
                </div>
                <svg
                  viewBox="0 0 108 34"
                  className="mt-1.5 h-8 w-full overflow-visible"
                >
                  <defs>
                    <linearGradient id={areaGradId} x1="0" y1="0" x2="0" y2="1">
                      <stop
                        offset="0%"
                        stopColor={chartTheme.sparkStop}
                        stopOpacity="0.34"
                      />
                      <stop
                        offset="100%"
                        stopColor={chartTheme.sparkStop}
                        stopOpacity="0.02"
                      />
                    </linearGradient>
                  </defs>
                  <path d={costSpark.areaPath} fill={`url(#${areaGradId})`} />
                  <path
                    d={costSpark.linePath}
                    fill="none"
                    stroke={chartTheme.sparkLine}
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    pathLength={1}
                    className="spark-line-draw"
                  />
                </svg>
              </div>

              {/* Top-Right: Active Channels + Lollipop Stems */}
              <div className="rounded-2xl border border-[#604430]/20 bg-white/55 p-3">
                <div className="text-[11px] text-hub-textSecondary">
                  Активные каналы
                </div>
                <div className="mt-1 flex items-baseline gap-1 text-base font-bold tracking-tight text-hub-text">
                  <AnimatedNumber value={healthyEnabledProviders.length} />
                  <span className="text-xs font-normal text-hub-textMuted">
                    / {enabledProviders.length}
                  </span>
                </div>
                <div className="tabular-nums mt-0.5 truncate text-[10px] font-medium text-[#7C3B1A]">
                  {catalogModelStats.activeModels} мод. ·{" "}
                  {catalogModelStats.freeModels} free
                </div>
                <svg viewBox="0 0 108 34" className="mt-1.5 h-8 w-full">
                  {lollipopStems.map((ratio, idx) => {
                    const x =
                      12 +
                      idx *
                        (84 / Math.max(1, lollipopStems.length - 1));
                    const yTop = chartsAnimated ? 30 - ratio * 22 : 30;
                    return (
                      <g key={idx}>
                        <line
                          x1={x}
                          y1={31}
                          x2={x}
                          y2={yTop}
                          stroke={chartTheme.lollipopStem}
                          strokeWidth="2"
                          strokeLinecap="round"
                          style={{
                            transition: "all 1050ms var(--ease-luxury)",
                            transitionDelay: `${idx * 70}ms`,
                          }}
                        />
                        <circle
                          cx={x}
                          cy={yTop}
                          r="3.2"
                          fill={
                            idx === 0
                              ? chartTheme.lollipopHeadMain
                              : chartTheme.lollipopHeadAlt
                          }
                          style={{
                            transition: "all 1050ms var(--ease-luxury)",
                            transitionDelay: `${idx * 70}ms`,
                          }}
                        />
                      </g>
                    );
                  })}
                </svg>
              </div>

              {/* Bottom-Left: Requests / Indestructible Tokens + Line Sparkline */}
              <div className="rounded-2xl border border-[#604430]/20 bg-white/55 p-3">
                <div className="flex items-center justify-between gap-1 text-[11px] text-hub-textSecondary">
                  <span>Токены (lifetime)</span>
                  {(tokensSummary?.deleted_conversations_count ?? 0) > 0 && (
                    <span
                      title={`Включая ${tokensSummary?.deleted_conversations_count} удалённых диалогов`}
                      className="tabular-nums rounded-full bg-amber-100/80 px-1.5 py-0.5 text-[9px] font-semibold text-amber-900"
                    >
                      +{tokensSummary?.deleted_conversations_count} уд.
                    </span>
                  )}
                </div>
                <div className="mt-1 flex items-baseline justify-between gap-1">
                  <AnimatedNumber
                    value={
                      tokensSummary?.lifetime_total_tokens ?? totalTokens
                    }
                    className="font-mono text-base font-bold tracking-tight text-hub-text"
                  />
                  <span className="tabular-nums text-[10px] text-hub-textMuted">
                    {totalRequests} запр.
                  </span>
                </div>
                {quotasAnalytics &&
                  (() => {
                    const capped = quotasAnalytics.providers.filter(
                      (q) =>
                        q.enabled &&
                        q.min_pct_remaining !== null &&
                        q.min_pct_remaining !== undefined,
                    );
                    if (capped.length === 0) return null;
                    const worst = [...capped].sort(
                      (a, b) =>
                        (a.min_pct_remaining ?? 100) -
                        (b.min_pct_remaining ?? 100),
                    )[0];
                    return (
                      <div className="tabular-nums mt-1 truncate text-[10px] text-[#7C3B1A]">
                        Квота {worst.provider_id}: ост.{" "}
                        {Math.round(worst.min_pct_remaining ?? 100)}%
                      </div>
                    );
                  })()}
                <svg
                  viewBox="0 0 108 34"
                  className="mt-1 h-7 w-full overflow-visible"
                >
                  <path
                    d={reqSpark.linePath}
                    fill="none"
                    stroke={chartTheme.reqLine}
                    strokeWidth="1.9"
                    strokeLinecap="round"
                    pathLength={1}
                    className="spark-line-draw"
                  />
                </svg>
              </div>

              {/* Bottom-Right: Gateway Health 180-deg Semi-Circle Gauge */}
              <div className="flex flex-col justify-between rounded-2xl border border-[#604430]/20 bg-white/55 p-3">
                <div className="text-[11px] text-hub-textSecondary">
                  Здоровье шлюза
                </div>
                <div className="relative mt-0.5 flex flex-col items-center">
                  <svg viewBox="0 0 88 50" className="h-12 w-24 overflow-visible">
                    <defs>
                      <linearGradient id={gaugeGradId} x1="0" y1="0" x2="1" y2="0">
                        <stop offset="0%" stopColor={chartTheme.gaugeFrom} />
                        <stop offset="100%" stopColor={chartTheme.gaugeTo} />
                      </linearGradient>
                    </defs>
                    {/* Subtle radial tick marks */}
                    {[0, 0.25, 0.5, 0.75, 1].map((t) => {
                      const ang = Math.PI * (1 - t);
                      const x1 = 44 + Math.cos(ang) * 38;
                      const y1 = 44 - Math.sin(ang) * 38;
                      const x2 = 44 + Math.cos(ang) * 41;
                      const y2 = 44 - Math.sin(ang) * 41;
                      return (
                        <line
                          key={t}
                          x1={x1}
                          y1={y1}
                          x2={x2}
                          y2={y2}
                          stroke={chartTheme.gaugeTick}
                          strokeWidth="1.2"
                          strokeLinecap="round"
                        />
                      );
                    })}
                    {/* Background arc */}
                    <path
                      d="M 12 44 A 32 32 0 0 1 76 44"
                      fill="none"
                      stroke={chartTheme.gaugeTrack}
                      strokeWidth="7"
                      strokeLinecap="round"
                    />
                    {/* Animated filled arc */}
                    <path
                      d="M 12 44 A 32 32 0 0 1 76 44"
                      fill="none"
                      stroke={`url(#${gaugeGradId})`}
                      strokeWidth="7"
                      strokeLinecap="round"
                      strokeDasharray={`${chartsAnimated ? gaugeFilledLength : 0} ${gaugeArcLength}`}
                      style={{
                        transition:
                          "stroke-dasharray 1150ms var(--ease-luxury)",
                      }}
                    />
                  </svg>
                  <div className="-mt-5 text-sm font-bold text-hub-text">
                    <AnimatedNumber value={healthPct} suffix="%" />
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* Card 2: Segmented Active Process Progress */}
          <section
            onClick={processSummary.onClick}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                processSummary.onClick();
              }
            }}
            className="glass-inner-card tactile-card cursor-pointer rounded-[22px] p-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <span className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]">
                  {processSummary.kind === "orchestrator" ? (
                    <Bot className="h-3.5 w-3.5" />
                  ) : (
                    <BookOpen className="h-3.5 w-3.5" />
                  )}
                </span>
                <div className="min-w-0">
                  <div className="truncate text-xs font-semibold text-hub-text">
                    {processSummary.title}
                  </div>
                  <div className="truncate text-[11px] text-hub-textSecondary">
                    {processSummary.subtitle}
                  </div>
                </div>
              </div>
              <span className="tabular-nums text-sm font-bold text-[#7C3B1A]">
                {processSummary.pct}%
              </span>
            </div>

            {/* 5 Rounded Segmented Glass Progress Capsules */}
            <div className="mt-3 grid grid-cols-5 gap-1.5">
              {Array.from({ length: 5 }, (_, idx) => {
                const threshold = (idx + 1) * 20;
                const filled = processSummary.pct >= threshold - 10;
                return (
                  <div
                    key={idx}
                    className={`h-2 rounded-full transition-all duration-500 ${
                      filled
                        ? "bg-gradient-to-r from-[#9E522A] to-[#D9956E] shadow-[0_2px_6px_-2px_rgba(158,82,42,0.45)]"
                        : "border border-[#604430]/20 bg-white/55"
                    }`}
                  />
                );
              })}
            </div>
          </section>

          {/* Card 3: Recent Events */}
          <section className="glass-inner-card flex flex-1 flex-col justify-between rounded-[22px] p-4">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <Activity className="h-3.5 w-3.5 text-[#7C3B1A]" />
                <h3 className="text-sm font-semibold text-hub-text">
                  Последние события
                </h3>
              </div>
              <button
                type="button"
                onClick={onOpenAnalytics}
                className="text-[11px] font-medium text-[#7C3B1A] hover:underline"
              >
                Все →
              </button>
            </div>

            <div className="space-y-2">
              {recentEvents.map((ev) => (
                <button
                  key={ev.id}
                  type="button"
                  onClick={ev.onClick}
                  className="flex w-full items-center justify-between gap-2.5 rounded-2xl border border-[#604430]/15 bg-white/50 px-2.5 py-2 text-left transition hover:border-[#9E522A]/40 hover:bg-white/80"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[#9E522A]/30 bg-[rgba(158,82,42,0.12)] font-mono text-[10px] font-bold text-[#7C3B1A]">
                      {ev.monogram === "ЧТ" ? (
                        <MessageSquare className="h-3.5 w-3.5" />
                      ) : (
                        ev.monogram
                      )}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-xs font-medium text-hub-text">
                        {ev.title}
                      </div>
                      <div className="truncate text-[11px] text-hub-textMuted">
                        {ev.detail}
                      </div>
                    </div>
                  </div>
                  <span className="tabular-nums shrink-0 text-[10px] font-medium text-hub-textMuted">
                    {formatRelativeTime(ev.timeIso)}
                  </span>
                </button>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
