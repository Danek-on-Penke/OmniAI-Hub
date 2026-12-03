/** LLMOps Analytics, Provider Quotas Breakdown, and Immutable Audit Log Verification Screen. */

import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Calendar,
  ChevronDown,
  ChevronRight,
  Clock,
  Coins,
  Cpu,
  FolderOpen,
  Gauge,
  Layers,
  Loader2,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Zap,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import type { HubApiClient } from "../api/client";
import { AnimatedNumber } from "../hooks/useCountUp";
import type {
  AuditChainVerifyResult,
  AuditLogEntry,
  AuditSeverity,
  LlmOpsAnalytics,
  ProviderSlidingQuotaStatus,
  ProviderStatus,
  QuotasAnalyticsResponse,
  QuotaWindowUsage,
  TokensSummaryResponse,
} from "../types/api";

interface AnalyticsAuditViewProps {
  apiClient: HubApiClient;
  analytics: LlmOpsAnalytics | undefined;
  tokensSummary?: TokensSummaryResponse;
  quotasAnalytics?: QuotasAnalyticsResponse;
  isLoadingAnalytics: boolean;
  providers: ProviderStatus[];
  onResetCircuit: (providerId: string) => void;
  onRefreshAnalytics: () => void;
}

type TokenCalcTab = "chats" | "projects" | "models";

function formatCompactCount(val: number): string {
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 10_000) return `${(val / 1_000).toFixed(1)}k`;
  return val.toLocaleString("ru-RU");
}

function formatResetCountdown(sec?: number | null): string {
  if (sec === null || sec === undefined) return "Окно свободно";
  if (sec <= 0) return "Сброс сейчас";
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (d > 0) return `сброс ${d}д ${h}ч`;
  if (h > 0) return `сброс ${h}ч ${m}м`;
  if (m > 0) return `сброс ${m}м`;
  return `сброс ${s}с`;
}

function formatTierPillLabel(tier: string, modelId?: string): {
  label: string;
  className: string;
} {
  if (tier === "local_free" || (modelId && modelId.includes(":free"))) {
    return {
      label: "Free",
      className:
        "border-emerald-700/25 bg-emerald-50/85 text-emerald-800",
    };
  }
  if (tier === "cheap_api") {
    return {
      label: "Eco",
      className:
        "border-[#9E522A]/30 bg-[rgba(158,82,42,0.12)] text-[#7C3B1A]",
    };
  }
  if (tier === "subscription") {
    return {
      label: "Balanced",
      className: "border-amber-700/25 bg-amber-50/85 text-amber-900",
    };
  }
  return {
    label: "Flagship",
    className:
      "border-[#604430]/35 bg-[#EFE3D8]/90 text-[#47352A]",
  };
}

const SEVERITY_FILTERS: { id: "ALL" | AuditSeverity; label: string }[] = [
  { id: "ALL", label: "Все" },
  { id: "INFO", label: "INFO" },
  { id: "WARN", label: "WARN" },
  { id: "SECURITY_BLOCK", label: "Блокировки" },
  { id: "ERROR", label: "Ошибки" },
];

const SEVERITY_BADGE: Record<AuditSeverity, string> = {
  INFO: "border-[#B8A898]/45 bg-[#EAE3DA]/80 text-hub-textSecondary",
  WARN: "border-amber-700/30 bg-amber-100/80 text-amber-900",
  SECURITY_BLOCK: "border-rose-700/35 bg-rose-100/85 text-rose-900",
  ERROR: "border-rose-700/30 bg-hub-errBg text-hub-err",
};

const BLOCK_BADGE: Record<string, string> = {
  I: "border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]",
  II: "border-emerald-700/25 bg-emerald-50/85 text-emerald-800",
  III: "border-amber-700/25 bg-amber-50/85 text-amber-900",
  IV: "border-[#9A6B52]/35 bg-[#EFE3D8]/85 text-[#6D4128]",
  V: "border-[#B8A898]/45 bg-[#EAE3DA]/85 text-hub-textSecondary",
  VI: "border-rose-700/25 bg-rose-50/85 text-rose-800",
};

function KpiCard({
  title,
  value,
  subvalue,
  subTitle,
  icon,
  tone = "default",
}: {
  title: string;
  value: ReactNode;
  subvalue: string;
  subTitle?: string;
  icon: ReactNode;
  tone?: "default" | "emerald" | "amber" | "rose";
}) {
  const toneClass =
    tone === "emerald"
      ? "border-emerald-700/25 bg-emerald-50/45"
      : tone === "amber"
        ? "border-amber-700/25 bg-amber-50/45"
        : tone === "rose"
          ? "border-rose-700/25 bg-rose-50/45"
          : "";

  return (
    <div className={`glass-inner-card rounded-[20px] p-4 ${toneClass}`}>
      <div className="flex items-center justify-between gap-2 text-xs text-hub-textSecondary">
        <span className="truncate font-medium">{title}</span>
        <span className="shrink-0">{icon}</span>
      </div>
      <div className="tabular-nums mt-2 font-mono text-lg font-semibold tracking-tight text-hub-text">
        {value}
      </div>
      <div
        title={subTitle}
        className="tabular-nums mt-1 truncate text-[11px] text-hub-textMuted"
      >
        {subvalue}
      </div>
    </div>
  );
}

function ProgressBar({
  pct,
  colorClass = "bg-[#B56840]",
}: {
  pct: number;
  colorClass?: string;
}) {
  const safePct = Math.max(0, Math.min(100, pct));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#DDD4CA]">
      <div
        className={`h-full rounded-full transition-[width] duration-[1050ms] [transition-timing-function:cubic-bezier(0.16,1,0.3,1)] ${colorClass}`}
        style={{ width: `${safePct}%` }}
      />
    </div>
  );
}

function AuditRowItem({ entry }: { entry: AuditLogEntry }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="border-b border-[#B8A898]/25 last:border-b-0">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-xs transition hover:bg-white/45"
      >
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
          )}
          <span className="tabular-nums w-10 shrink-0 font-mono text-[11px] text-hub-textMuted">
            #{entry.seq_no}
          </span>
          <span
            className={`shrink-0 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${SEVERITY_BADGE[entry.severity]}`}
          >
            {entry.severity}
          </span>
          <span className="truncate font-mono text-[11px] font-medium text-hub-text">
            {entry.event_type}
          </span>
          {entry.target_id && (
            <span className="hidden truncate rounded-full border border-[#B8A898]/35 bg-[#EAE3DA]/75 px-2 py-0.5 font-mono text-[10px] text-hub-textSecondary md:inline">
              {entry.target_type ? `${entry.target_type}:` : ""}
              {entry.target_id}
            </span>
          )}
        </div>

        <div className="tabular-nums flex shrink-0 items-center gap-3 text-[11px] text-hub-textMuted">
          <span className="hidden font-mono text-[10px] sm:inline">
            {entry.actor}
          </span>
          <span className="font-mono text-[10px]">
            {entry.created_at.replace("T", " ").slice(0, 19)}Z
          </span>
        </div>
      </button>

      {expanded && (
        <div className="space-y-2 border-t border-[#B8A898]/25 bg-white/35 px-4 py-3 text-[11px]">
          <div className="flex flex-wrap gap-4 font-mono text-[10px] text-hub-textMuted">
            <span>id: {entry.id}</span>
            <span>actor: {entry.actor}</span>
            <span>prev_hash: {entry.prev_hash.slice(0, 18)}…</span>
            <span>entry_hash: {entry.entry_hash.slice(0, 18)}…</span>
          </div>
          <pre className="glass-code-surface max-h-56 overflow-auto rounded-xl p-3 font-mono text-[11px] text-hub-text">
            {JSON.stringify(entry.payload, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}

export function AnalyticsAuditView({
  apiClient,
  analytics,
  tokensSummary,
  quotasAnalytics,
  isLoadingAnalytics,
  providers,
  onResetCircuit,
  onRefreshAnalytics,
}: AnalyticsAuditViewProps) {
  const [severityFilter, setSeverityFilter] = useState<"ALL" | AuditSeverity>(
    "ALL",
  );
  const [tokenTab, setTokenTab] = useState<TokenCalcTab>("chats");
  const [showAllProviders, setShowAllProviders] = useState(false);
  const [verifyResult, setVerifyResult] =
    useState<AuditChainVerifyResult | null>(null);

  const auditQuery = useQuery({
    queryKey: ["audit", severityFilter],
    queryFn: () =>
      apiClient.listAuditLogs({
        severity: severityFilter === "ALL" ? undefined : severityFilter,
        limit: 150,
      }),
  });

  const verifyMutation = useMutation({
    mutationFn: () => apiClient.verifyAuditChain(),
    onSuccess: (res) => {
      setVerifyResult(res);
    },
  });

  const handleRefreshAll = () => {
    onRefreshAnalytics();
    void auditQuery.refetch();
  };

  const totalTokens =
    (analytics?.total_prompt_tokens ?? 0) +
    (analytics?.total_completion_tokens ?? 0);

  const maxProviderReq = useMemo(() => {
    const items = analytics?.by_provider ?? [];
    return items.reduce((max, item) => Math.max(max, item.requests), 1);
  }, [analytics?.by_provider]);

  const maxCategoryReq = useMemo(() => {
    const items = analytics?.by_category ?? [];
    return items.reduce((max, item) => Math.max(max, item.requests), 1);
  }, [analytics?.by_category]);

  const maxDayReq = useMemo(() => {
    const items = analytics?.by_day ?? [];
    return items.reduce((max, item) => Math.max(max, item.requests), 1);
  }, [analytics?.by_day]);

  const slidingQuotaByProvider = useMemo(() => {
    const map = new Map<string, ProviderSlidingQuotaStatus>();
    for (const item of quotasAnalytics?.providers ?? []) {
      map.set(item.provider_id, item);
    }
    return map;
  }, [quotasAnalytics?.providers]);

  const displayedProviders = useMemo(() => {
    const base = showAllProviders
      ? providers
      : providers.filter(
          (p) =>
            p.id === "mock" ||
            p.has_secret ||
            p.contour === "local_runtime" ||
            p.circuit_state !== "CLOSED" ||
            p.health === "GEO_BLOCKED",
        );
    return [...base].sort((a, b) => {
      const aAlert = a.circuit_state !== "CLOSED" ? 0 : 1;
      const bAlert = b.circuit_state !== "CLOSED" ? 0 : 1;
      if (aAlert !== bAlert) return aAlert - bAlert;
      return a.display_name.localeCompare(b.display_name);
    });
  }, [providers, showAllProviders]);

  const auditEntries = auditQuery.data ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-transparent px-6 py-5">
      <div className="mx-auto w-full max-w-6xl space-y-5">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-semibold tracking-tight text-hub-text">
              <BarChart3 className="h-5 w-5 text-[#8C4A28]" />
              <span>Аналитика и аудит</span>
            </h1>
            <p className="mt-0.5 text-xs text-hub-textSecondary">
              Локальный учёт расходов, экономия, разбивка по категориям, квоты
              и проверка целостности журнала.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {analytics && (
              <span className="topbar-glass-pill tabular-nums rounded-xl px-3 py-1.5 font-mono text-[11px] font-medium text-hub-textSecondary">
                1 USD = {analytics.fx_usd_rub.toFixed(2)} ₽
              </span>
            )}
            <button
              type="button"
              onClick={handleRefreshAll}
              disabled={isLoadingAnalytics || auditQuery.isFetching}
              className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-[#8C4A28] ${
                  isLoadingAnalytics || auditQuery.isFetching
                    ? "animate-spin"
                    : ""
                }`}
              />
              <span>Обновить</span>
            </button>
          </div>
        </div>

        {/* KPI Grid */}
        <div className="motion-stagger grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <KpiCard
            title="Расходы (USD / RUB)"
            value={
              <AnimatedNumber
                value={analytics?.total_cost_usd ?? 0}
                decimals={4}
                prefix="$"
              />
            }
            subvalue={`${(analytics?.total_cost_rub ?? 0).toFixed(2)} ₽ · ${analytics?.total_requests ?? 0} запр. · ${totalTokens} tok`}
            icon={<Coins className="h-4 w-4 text-[#8C4A28]" />}
          />
          <KpiCard
            title="Расчётная экономия"
            value={
              <AnimatedNumber
                value={analytics?.estimated_savings_usd ?? 0}
                decimals={4}
                prefix="$"
              />
            }
            subvalue={`~${(analytics?.estimated_savings_rub ?? 0).toFixed(2)} ₽ к flagship`}
            icon={<Zap className="h-4 w-4 text-hub-ok" />}
            tone={(analytics?.estimated_savings_usd ?? 0) > 0 ? "emerald" : "default"}
          />
          <KpiCard
            title="Средняя задержка"
            value={
              <AnimatedNumber
                value={Math.round(analytics?.avg_latency_ms ?? 0)}
                suffix=" мс"
              />
            }
            subvalue={`in ${analytics?.total_prompt_tokens ?? 0} / out ${analytics?.total_completion_tokens ?? 0} tok`}
            icon={<Clock className="h-4 w-4 text-[#8C4A28]" />}
          />
          <KpiCard
            title="Эскалации"
            value={
              <AnimatedNumber
                value={analytics?.escalation_rate_pct ?? 0}
                decimals={1}
                suffix="%"
              />
            }
            subvalue="Запросы с повышением модели"
            icon={<ArrowUpRight className="h-4 w-4 text-[#8C4A28]" />}
          />
          <KpiCard
            title="Резервные маршруты"
            value={<AnimatedNumber value={analytics?.fallback_count ?? 0} />}
            subvalue={`${(analytics?.fallback_rate_pct ?? 0).toFixed(1)}% от прогонов`}
            icon={<AlertTriangle className="h-4 w-4 text-hub-warn" />}
            tone={(analytics?.fallback_count ?? 0) > 0 ? "amber" : "default"}
          />
          <KpiCard
            title="Защита шлюза"
            value={<AnimatedNumber value={analytics?.circuit_trip_count ?? 0} />}
            subvalue="Срабатываний паузы / гео-блока"
            subTitle="CIRCUIT_OPENED / GEO_DRIFT"
            icon={<ShieldAlert className="h-4 w-4 text-hub-err" />}
            tone={(analytics?.circuit_trip_count ?? 0) > 0 ? "rose" : "default"}
          />
        </div>

        {/* Indestructible Token Calculator */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
                <Gauge className="h-4 w-4 text-[#8C4A28]" />
                <span>Калькулятор токенов (нестираемый реестр)</span>
              </h2>
              <p className="mt-0.5 text-[11px] text-hub-textSecondary">
                Полный учёт входящих, исходящих и reasoning-токенов по всем чатам
                (включая удалённые), проектам и моделям.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="glass-code-surface flex items-center gap-3 rounded-xl px-3.5 py-2">
                <div>
                  <div className="text-[10px] uppercase tracking-wider text-hub-textMuted">
                    Всего за всё время
                  </div>
                  <div className="tabular-nums font-mono text-base font-bold text-hub-text">
                    <AnimatedNumber
                      value={tokensSummary?.lifetime_total_tokens ?? totalTokens}
                      suffix=" tok"
                    />
                  </div>
                </div>
                <div className="h-7 w-px bg-[#B8A898]/40" />
                <div className="tabular-nums font-mono text-[11px] text-hub-textSecondary">
                  <div>
                    in{" "}
                    {formatCompactCount(
                      tokensSummary?.lifetime_prompt_tokens ??
                        analytics?.total_prompt_tokens ??
                        0,
                    )}{" "}
                    / out{" "}
                    {formatCompactCount(
                      tokensSummary?.lifetime_completion_tokens ??
                        analytics?.total_completion_tokens ??
                        0,
                    )}
                  </div>
                  <div className="text-[10px] text-hub-textMuted">
                    $
                    {(
                      tokensSummary?.lifetime_cost_usd ??
                      analytics?.total_cost_usd ??
                      0
                    ).toFixed(4)}{" "}
                    ·{" "}
                    {(
                      tokensSummary?.lifetime_cost_rub ??
                      analytics?.total_cost_rub ??
                      0
                    ).toFixed(2)}{" "}
                    ₽
                  </div>
                </div>
                {(tokensSummary?.deleted_conversations_count ?? 0) > 0 && (
                  <>
                    <div className="h-7 w-px bg-[#B8A898]/40" />
                    <div
                      title="Токены из удалённых диалогов сохранены в usage_ledger"
                      className="tabular-nums rounded-lg border border-amber-700/25 bg-amber-50/80 px-2.5 py-1 text-[10px] font-medium text-amber-900"
                    >
                      <span className="inline-flex items-center gap-1">
                        <Trash2 className="h-3 w-3" />
                        <span>
                          Удалено: {tokensSummary?.deleted_conversations_count} ·{" "}
                          {formatCompactCount(
                            tokensSummary?.deleted_conversations_tokens ?? 0,
                          )}{" "}
                          tok
                        </span>
                      </span>
                    </div>
                  </>
                )}
              </div>
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="glass-segmented flex items-center gap-1 rounded-xl p-1">
              {(
                [
                  {
                    id: "chats",
                    label: `По чатам (${tokensSummary?.by_conversation.length ?? 0})`,
                    icon: MessageSquare,
                  },
                  {
                    id: "projects",
                    label: `По проектам (${tokensSummary?.by_project.length ?? 0})`,
                    icon: FolderOpen,
                  },
                  {
                    id: "models",
                    label: `По моделям (${tokensSummary?.by_model.length ?? 0})`,
                    icon: Cpu,
                  },
                ] as const
              ).map((tab) => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setTokenTab(tab.id)}
                    className={`tactile-btn inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-medium ${
                      tokenTab === tab.id
                        ? "glass-segmented-tab-active"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{tab.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {tokenTab === "chats" && (
            <div className="overflow-x-auto">
              {!tokensSummary || tokensSummary.by_conversation.length === 0 ? (
                <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
                  История расхода по диалогам появится после первых сообщений.
                </div>
              ) : (
                <table className="min-w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#B8A898]/35 text-[11px] text-hub-textMuted">
                      <th className="pb-2 pr-3 font-medium">Диалог</th>
                      <th className="pb-2 pr-3 font-medium">Проект</th>
                      <th className="pb-2 pr-3 font-medium">Запросы</th>
                      <th className="pb-2 pr-3 font-medium">In / Out</th>
                      <th className="pb-2 pr-3 font-medium">Всего ток.</th>
                      <th className="pb-2 text-right font-medium">USD / RUB</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#B8A898]/20">
                    {tokensSummary.by_conversation.map((item) => (
                      <tr
                        key={item.conversation_id ?? item.title}
                        className="text-hub-text"
                      >
                        <td className="max-w-[260px] py-2 pr-3">
                          <div className="flex items-center gap-2">
                            <span className="truncate font-medium">
                              {item.title}
                            </span>
                            {item.is_deleted && (
                              <span
                                title="Диалог удалён пользователем, но расход токенов сохранён навсегда"
                                className="shrink-0 rounded-full border border-rose-700/30 bg-rose-100/85 px-2 py-0.5 text-[10px] font-semibold text-rose-900"
                              >
                                удалён
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="py-2 pr-3 text-[11px] text-hub-textSecondary">
                          {item.project_name ?? "Без проекта"}
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px]">
                          {item.requests}
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px] text-hub-textSecondary">
                          {formatCompactCount(item.prompt_tokens)} /{" "}
                          {formatCompactCount(item.completion_tokens)}
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px] font-semibold text-[#7C3B1A]">
                          {item.total_tokens.toLocaleString("ru-RU")}
                        </td>
                        <td className="tabular-nums py-2 text-right font-mono text-[11px] font-medium text-hub-ok">
                          ${item.cost_usd.toFixed(4)} ·{" "}
                          {item.cost_rub.toFixed(2)}₽
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tokenTab === "projects" && (
            <div className="overflow-x-auto">
              {!tokensSummary || tokensSummary.by_project.length === 0 ? (
                <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
                  Статистика по проектам пока отсутствует.
                </div>
              ) : (
                <table className="min-w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#B8A898]/35 text-[11px] text-hub-textMuted">
                      <th className="pb-2 pr-3 font-medium">Проект</th>
                      <th className="pb-2 pr-3 font-medium">Запросы</th>
                      <th className="pb-2 pr-3 font-medium">In / Out</th>
                      <th className="pb-2 pr-3 font-medium">Всего ток.</th>
                      <th className="pb-2 text-right font-medium">USD / RUB</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#B8A898]/20">
                    {tokensSummary.by_project.map((item) => (
                      <tr
                        key={item.project_id ?? item.project_name}
                        className="text-hub-text"
                      >
                        <td className="py-2 pr-3">
                          <div className="flex items-center gap-2 font-medium">
                            <span>{item.project_name}</span>
                            {item.is_deleted && (
                              <span className="rounded-full border border-rose-700/30 bg-rose-100/85 px-2 py-0.5 text-[10px] font-semibold text-rose-900">
                                удалён
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px]">
                          {item.requests}
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px] text-hub-textSecondary">
                          {formatCompactCount(item.prompt_tokens)} /{" "}
                          {formatCompactCount(item.completion_tokens)}
                        </td>
                        <td className="tabular-nums py-2 pr-3 font-mono text-[11px] font-semibold text-[#7C3B1A]">
                          {item.total_tokens.toLocaleString("ru-RU")}
                        </td>
                        <td className="tabular-nums py-2 text-right font-mono text-[11px] font-medium text-hub-ok">
                          ${item.cost_usd.toFixed(4)} ·{" "}
                          {item.cost_rub.toFixed(2)}₽
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {tokenTab === "models" && (
            <div className="overflow-x-auto">
              {!tokensSummary || tokensSummary.by_model.length === 0 ? (
                <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
                  Статистика по моделям пока отсутствует.
                </div>
              ) : (
                <table className="min-w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#B8A898]/35 text-[11px] text-hub-textMuted">
                      <th className="pb-2 pr-3 font-medium">Модель</th>
                      <th className="pb-2 pr-3 font-medium">Уровень</th>
                      <th className="pb-2 pr-3 font-medium">Запросы</th>
                      <th className="pb-2 pr-3 font-medium">In / Out</th>
                      <th className="pb-2 pr-3 font-medium">Всего ток.</th>
                      <th className="pb-2 text-right font-medium">USD / RUB</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#B8A898]/20">
                    {tokensSummary.by_model.map((item) => {
                      const tier = formatTierPillLabel(
                        item.cost_tier,
                        item.model_id,
                      );
                      return (
                        <tr key={item.model_id} className="text-hub-text">
                          <td className="py-2 pr-3 font-mono text-[11px] font-medium text-[#8C4A28]">
                            {item.model_id}
                          </td>
                          <td className="py-2 pr-3">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${tier.className}`}
                            >
                              {tier.label}
                            </span>
                          </td>
                          <td className="tabular-nums py-2 pr-3 font-mono text-[11px]">
                            {item.requests}
                          </td>
                          <td className="tabular-nums py-2 pr-3 font-mono text-[11px] text-hub-textSecondary">
                            {formatCompactCount(item.prompt_tokens)} /{" "}
                            {formatCompactCount(item.completion_tokens)}
                          </td>
                          <td className="tabular-nums py-2 pr-3 font-mono text-[11px] font-semibold text-[#7C3B1A]">
                            {item.total_tokens.toLocaleString("ru-RU")}
                          </td>
                          <td className="tabular-nums py-2 text-right font-mono text-[11px] font-medium text-hub-ok">
                            ${item.cost_usd.toFixed(4)} ·{" "}
                            {item.cost_rub.toFixed(2)}₽
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </section>

        {/* Provider Breakdown + Daily Dynamics */}
        <div className="motion-stagger grid grid-cols-1 gap-4 xl:grid-cols-2">
          {/* By Provider */}
          <section className="glass-inner-card rounded-[20px] p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
                <Activity className="h-4 w-4 text-[#8C4A28]" />
                <span>Расходы и токены по провайдерам</span>
              </h2>
              <span className="tabular-nums text-[11px] text-hub-textMuted">
                {analytics?.by_provider.length ?? 0} пров.
              </span>
            </div>

            {!analytics || analytics.by_provider.length === 0 ? (
              <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
                Статистика появится после первых запросов в чате.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-[#B8A898]/35 text-[11px] text-hub-textMuted">
                      <th className="pb-2.5 pr-3 font-medium">Провайдер</th>
                      <th className="pb-2.5 pr-3 font-medium">Запросы</th>
                      <th className="pb-2.5 pr-3 font-medium">Токены</th>
                      <th className="pb-2.5 text-right font-medium">USD / RUB</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#B8A898]/20">
                    {analytics.by_provider.map((item) => (
                      <tr key={item.provider_id} className="text-hub-text">
                        <td className="py-2.5 pr-3 font-mono font-medium text-[#8C4A28]">
                          {item.provider_id}
                        </td>
                        <td className="w-36 py-2.5 pr-3">
                          <div className="flex items-center gap-2">
                            <span className="tabular-nums w-7 font-mono text-[11px]">
                              {item.requests}
                            </span>
                            <ProgressBar
                              pct={(item.requests / maxProviderReq) * 100}
                              colorClass="bg-[#B56840]"
                            />
                          </div>
                        </td>
                        <td className="tabular-nums py-2.5 pr-3 font-mono text-[11px] text-hub-textSecondary">
                          {item.tokens}
                        </td>
                        <td className="tabular-nums py-2.5 text-right font-mono text-[11px] font-medium text-hub-ok">
                          ${item.cost_usd.toFixed(5)} · {item.cost_rub.toFixed(2)}₽
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* By Day */}
          <section className="glass-inner-card rounded-[20px] p-5">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
                <Calendar className="h-4 w-4 text-[#8C4A28]" />
                <span>Дневная динамика</span>
              </h2>
              <span className="tabular-nums text-[11px] text-hub-textMuted">
                {analytics?.by_day.length ?? 0} дн.
              </span>
            </div>

            {!analytics || analytics.by_day.length === 0 ? (
              <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
                Дневная статистика появится после первого завершённого запроса.
              </div>
            ) : (
              <div className="space-y-2.5">
                {analytics.by_day.map((day) => (
                  <div
                    key={day.date}
                    className="glass-code-surface rounded-xl px-3.5 py-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="tabular-nums font-mono font-semibold text-hub-text">
                        {day.date}
                      </span>
                      <span className="tabular-nums font-mono text-[11px] text-hub-textMuted">
                        {day.requests} запр. · {day.tokens} tok ·{" "}
                        <span className="font-medium text-hub-ok">
                          ${day.cost_usd.toFixed(5)} ({day.cost_rub.toFixed(2)}₽)
                        </span>
                      </span>
                    </div>
                    <div className="mt-2">
                      <ProgressBar
                        pct={(day.requests / maxDayReq) * 100}
                        colorClass="bg-[#B56840]"
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* By 25 Canonical Categories */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <Layers className="h-4 w-4 text-[#8C4A28]" />
              <span>Категории маршрутизации</span>
            </h2>
            <span className="tabular-nums text-[11px] text-hub-textMuted">
              Активно: {analytics?.by_category.length ?? 0} / 25
            </span>
          </div>

          {!analytics || analytics.by_category.length === 0 ? (
            <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
              Разбивка появится по мере маршрутизации запросов.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[#B8A898]/35 text-[11px] text-hub-textMuted">
                    <th className="pb-2.5 pr-3 font-medium">ID</th>
                    <th className="pb-2.5 pr-3 font-medium">Блок</th>
                    <th className="pb-2.5 pr-3 font-medium">Категория</th>
                    <th className="pb-2.5 pr-3 font-medium">Запросы</th>
                    <th className="pb-2.5 pr-3 font-medium">Токены</th>
                    <th className="pb-2.5 pr-3 font-medium">Эскалации</th>
                    <th className="pb-2.5 text-right font-medium">USD / RUB</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#B8A898]/20">
                  {analytics.by_category.map((cat) => (
                    <tr key={cat.category_id} className="text-hub-text">
                      <td className="tabular-nums py-2.5 pr-3 font-mono font-semibold text-hub-textSecondary">
                        #{cat.category_id}
                      </td>
                      <td className="py-2.5 pr-3">
                        <span
                          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                            BLOCK_BADGE[cat.block_id] ??
                            "border-[#B8A898]/45 bg-[#EAE3DA]/75 text-hub-textSecondary"
                          }`}
                        >
                          {cat.block_id}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 font-mono text-[11px] text-[#8C4A28]">
                        {cat.category_slug}
                      </td>
                      <td className="w-40 py-2.5 pr-3">
                        <div className="flex items-center gap-2">
                          <span className="tabular-nums w-7 font-mono text-[11px]">
                            {cat.requests}
                          </span>
                          <ProgressBar
                            pct={(cat.requests / maxCategoryReq) * 100}
                            colorClass="bg-emerald-600"
                          />
                        </div>
                      </td>
                      <td className="tabular-nums py-2.5 pr-3 font-mono text-[11px] text-hub-textSecondary">
                        {cat.tokens}
                      </td>
                      <td className="tabular-nums py-2.5 pr-3 font-mono text-[11px]">
                        {cat.escalated_count > 0 ? (
                          <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 font-medium text-[#8C4A28]">
                            {cat.escalated_count}
                          </span>
                        ) : (
                          <span className="text-hub-textMuted">0</span>
                        )}
                      </td>
                      <td className="tabular-nums py-2.5 text-right font-mono text-[11px] font-medium text-hub-ok">
                        ${cat.cost_usd.toFixed(5)} · {cat.cost_rub.toFixed(2)}₽
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Provider Quotas & Circuit Breakers */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-hub-text">
              <Zap className="h-4 w-4 text-[#8C4A28]" />
              <span>Квоты провайдеров и доступность</span>
            </h2>
            <button
              type="button"
              onClick={() => setShowAllProviders((prev) => !prev)}
              className="topbar-glass-pill tactile-btn rounded-xl px-3 py-1 text-[11px] font-medium text-hub-text"
            >
              {showAllProviders
                ? "Только активные и с ключами"
                : `Показать все (${providers.length})`}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
            {displayedProviders.map((prov) => {
              const isOpen = prov.circuit_state !== "CLOSED";
              const sliding = slidingQuotaByProvider.get(prov.id);
              const cappedWindows: QuotaWindowUsage[] = (
                sliding?.windows ?? []
              ).filter((w) => w.limit > 0);
              const mainWindows = cappedWindows.filter((w) =>
                ["5h", "7d", "30d"].includes(w.window_key),
              );
              const rateWindows = cappedWindows.filter((w) =>
                ["rpm", "rpd"].includes(w.window_key),
              );

              return (
                <div
                  key={prov.id}
                  className={`rounded-xl border p-3.5 text-xs ${
                    isOpen ||
                    prov.health === "GEO_BLOCKED" ||
                    sliding?.any_exhausted
                      ? "border-hub-err/30 bg-hub-errBg/70"
                      : "glass-code-surface"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-hub-text">
                        {prov.display_name}
                      </div>
                      <div
                        title={`${prov.id} · ${prov.contour} · ${prov.proxy_policy}`}
                        className="truncate font-mono text-[10px] text-hub-textMuted"
                      >
                        {prov.id} · {prov.proxy_policy}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span
                        className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          prov.circuit_state === "CLOSED"
                            ? "bg-hub-okBg text-hub-ok"
                            : prov.circuit_state === "HALF_OPEN"
                              ? "bg-hub-warnBg text-hub-warn"
                              : "bg-hub-errBg text-hub-err"
                        }`}
                      >
                        {prov.circuit_state}
                      </span>
                      {isOpen && (
                        <button
                          type="button"
                          onClick={() => onResetCircuit(prov.id)}
                          title="Сбросить паузу в CLOSED"
                          className="tactile-btn rounded-lg border border-hub-warn/35 bg-hub-warnBg p-1 text-hub-warn"
                        >
                          <RotateCcw className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Sliding Window Quotas (5h / 7d / 30d + rpm/rpd) */}
                  {mainWindows.length > 0 && (
                    <div className="mt-3 space-y-2 border-t border-[#B8A898]/25 pt-2.5">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-[#7C3B1A]">
                        Скользящие окна (остаток)
                      </div>
                      {mainWindows.map((w) => {
                        const remPct = w.pct_remaining ?? 100;
                        const barColor = w.exhausted
                          ? "bg-rose-600"
                          : remPct < 25
                            ? "bg-amber-600"
                            : "bg-gradient-to-r from-[#9E522A] to-[#D9956E]";
                        return (
                          <div key={w.window_key}>
                            <div className="tabular-nums mb-1 flex items-center justify-between gap-2 font-mono text-[10px] text-hub-textSecondary">
                              <span className="truncate font-medium text-hub-text">
                                {w.label}: ост.{" "}
                                {formatCompactCount(w.remaining ?? 0)} /{" "}
                                {formatCompactCount(w.limit)}
                              </span>
                              <span className="shrink-0 text-hub-textMuted">
                                {Math.round(remPct)}% ·{" "}
                                {formatResetCountdown(w.seconds_until_reset)}
                              </span>
                            </div>
                            <ProgressBar pct={remPct} colorClass={barColor} />
                          </div>
                        );
                      })}
                      {rateWindows.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 pt-0.5">
                          {rateWindows.map((w) => (
                            <span
                              key={w.window_key}
                              title={formatResetCountdown(w.seconds_until_reset)}
                              className={`tabular-nums rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                                w.exhausted
                                  ? "border-rose-700/35 bg-rose-100/85 text-rose-900"
                                  : "border-[#B8A898]/40 bg-white/55 text-hub-textSecondary"
                              }`}
                            >
                              {w.window_key.toUpperCase()}: ост.{" "}
                              {w.remaining ?? 0}/{w.limit}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <div className="mt-2.5 space-y-2">
                    {prov.quotas.length === 0 ? (
                      mainWindows.length === 0 && (
                        <div className="text-[11px] text-hub-textMuted">
                          Квоты не настроены (∞)
                        </div>
                      )
                    ) : (
                      prov.quotas.map((q) => {
                        const isUnlimited = q.quota_mode === "unlimited_local";
                        const hasBudget = q.budget_limit > 0;
                        const pct = isUnlimited
                          ? 0
                          : hasBudget
                            ? (q.budget_spent / q.budget_limit) * 100
                            : q.limit_units > 0
                              ? (q.used_units / q.limit_units) * 100
                              : 0;
                        const label = isUnlimited
                          ? `${q.window_name}: ∞`
                          : hasBudget
                            ? `${q.window_name}: ${q.budget_spent.toFixed(3)} / ${q.budget_limit.toFixed(1)} ${q.budget_currency ?? ""}`
                            : `${q.window_name}: ${Math.round(q.used_units)} / ${Math.round(q.limit_units)}`;

                        return (
                          <div key={q.id}>
                            <div className="tabular-nums mb-1 flex justify-between font-mono text-[10px] text-hub-textSecondary">
                              <span className="truncate">{label}</span>
                              <span>{Math.round(pct)}%</span>
                            </div>
                            {!isUnlimited && (
                              <ProgressBar
                                pct={pct}
                                colorClass={
                                  pct >= 90 ? "bg-rose-600" : "bg-[#B56840]"
                                }
                              />
                            )}
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Immutable Audit Log & Chain Verification */}
        <section className="glass-inner-card rounded-[20px] p-5">
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2
                title="Неизменяемая хэш-цепочка локальной таблицы audit_logs"
                className="flex items-center gap-2 text-sm font-semibold text-hub-text"
              >
                <ShieldCheck className="h-4 w-4 text-[#8C4A28]" />
                <span>Журнал аудита и целостность</span>
              </h2>
              <p className="mt-0.5 text-[11px] text-hub-textSecondary">
                Хронология событий безопасности, пауз провайдеров, резервных
                переключений и подтверждений HITL.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="glass-segmented flex items-center gap-1 rounded-xl p-1">
                {SEVERITY_FILTERS.map((sev) => (
                  <button
                    key={sev.id}
                    type="button"
                    onClick={() => setSeverityFilter(sev.id)}
                    className={`tactile-btn rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                      severityFilter === sev.id
                        ? "glass-segmented-tab-active"
                        : "text-hub-textSecondary hover:text-hub-text"
                    }`}
                  >
                    {sev.label}
                  </button>
                ))}
              </div>

              <button
                type="button"
                onClick={() => verifyMutation.mutate()}
                disabled={verifyMutation.isPending}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:opacity-50"
              >
                {verifyMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5" />
                )}
                <span>Проверить хэш-цепочку</span>
              </button>
            </div>
          </div>

          {verifyResult && (
            <div
              className={`mb-3 flex items-center justify-between rounded-xl border px-3.5 py-2.5 text-xs ${
                verifyResult.valid
                  ? "border-hub-ok/25 bg-hub-okBg text-hub-ok"
                  : "border-hub-err/30 bg-hub-errBg text-hub-err"
              }`}
            >
              <div className="flex items-center gap-2">
                {verifyResult.valid ? (
                  <ShieldCheck className="h-4 w-4 shrink-0" />
                ) : (
                  <ShieldAlert className="h-4 w-4 shrink-0" />
                )}
                <span className="tabular-nums">
                  {verifyResult.valid
                    ? `Целостность подтверждена: проверено ${verifyResult.total_entries} записей, нарушений не обнаружено.`
                    : `Нарушение хэш-цепочки на записи #${verifyResult.broken_seq_no ?? "?"}: ${verifyResult.reason ?? "несовпадение хэша"}`}
                </span>
              </div>
            </div>
          )}

          {auditQuery.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-hub-textMuted">
              <Loader2 className="h-4 w-4 animate-spin text-[#8C4A28]" />
              <span>Загрузка журнала аудита...</span>
            </div>
          ) : auditEntries.length === 0 ? (
            <div className="glass-code-surface rounded-xl px-4 py-6 text-center text-xs text-hub-textMuted">
              События с выбранным уровнем важности отсутствуют.
            </div>
          ) : (
            <div className="glass-code-surface max-h-96 overflow-y-auto rounded-2xl">
              {auditEntries.map((entry) => (
                <AuditRowItem key={entry.id} entry={entry} />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
