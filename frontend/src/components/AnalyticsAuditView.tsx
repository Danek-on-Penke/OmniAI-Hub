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
  Layers,
  Loader2,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Zap,
} from "lucide-react";
import { useMemo, useState } from "react";
import type { HubApiClient } from "../api/client";
import type {
  AuditChainVerifyResult,
  AuditLogEntry,
  AuditSeverity,
  LlmOpsAnalytics,
  ProviderStatus,
} from "../types/api";

interface AnalyticsAuditViewProps {
  apiClient: HubApiClient;
  analytics: LlmOpsAnalytics | undefined;
  isLoadingAnalytics: boolean;
  providers: ProviderStatus[];
  onResetCircuit: (providerId: string) => void;
  onRefreshAnalytics: () => void;
}

const SEVERITY_FILTERS: { id: "ALL" | AuditSeverity; label: string }[] = [
  { id: "ALL", label: "Все" },
  { id: "INFO", label: "INFO" },
  { id: "WARN", label: "WARN" },
  { id: "SECURITY_BLOCK", label: "SECURITY_BLOCK" },
  { id: "ERROR", label: "ERROR" },
];

const SEVERITY_BADGE: Record<AuditSeverity, string> = {
  INFO: "border-sky-500/30 bg-sky-500/10 text-sky-300",
  WARN: "border-amber-500/40 bg-amber-500/15 text-amber-300",
  SECURITY_BLOCK: "border-rose-500/50 bg-rose-500/20 text-rose-200",
  ERROR: "border-red-500/40 bg-red-500/15 text-red-300",
};

const BLOCK_BADGE: Record<string, string> = {
  I: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  II: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  III: "bg-violet-500/15 text-violet-300 border-violet-500/30",
  IV: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  V: "bg-pink-500/15 text-pink-300 border-pink-500/30",
  VI: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30",
};

function KpiCard({
  title,
  value,
  subvalue,
  icon,
  tone = "default",
}: {
  title: string;
  value: string;
  subvalue: string;
  icon: React.ReactNode;
  tone?: "default" | "emerald" | "amber" | "rose";
}) {
  const toneBorder =
    tone === "emerald"
      ? "border-emerald-500/30 bg-emerald-950/15"
      : tone === "amber"
        ? "border-amber-500/35 bg-amber-950/15"
        : tone === "rose"
          ? "border-rose-500/40 bg-rose-950/15"
          : "border-hub-border bg-hub-panel";

  return (
    <div className={`rounded-xl border p-3.5 ${toneBorder}`}>
      <div className="flex items-center justify-between gap-2 text-xs text-slate-400">
        <span className="truncate font-medium">{title}</span>
        <span className="shrink-0">{icon}</span>
      </div>
      <div className="mt-2 font-mono text-lg font-semibold tracking-tight text-white">
        {value}
      </div>
      <div className="mt-1 truncate text-[11px] text-slate-400">{subvalue}</div>
    </div>
  );
}

function ProgressBar({
  pct,
  colorClass = "bg-hub-accent",
}: {
  pct: number;
  colorClass?: string;
}) {
  const safePct = Math.max(0, Math.min(100, pct));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90">
      <div
        className={`h-full rounded-full transition-all ${colorClass}`}
        style={{ width: `${safePct}%` }}
      />
    </div>
  );
}

function AuditRowItem({ entry }: { entry: AuditLogEntry }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="border-b border-hub-border/60 last:border-b-0">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-xs transition hover:bg-hub-elevated/50"
      >
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-500" />
          )}
          <span className="w-10 shrink-0 font-mono text-[11px] text-slate-500">
            #{entry.seq_no}
          </span>
          <span
            className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${SEVERITY_BADGE[entry.severity]}`}
          >
            {entry.severity}
          </span>
          <span className="truncate font-mono text-[11px] font-medium text-slate-100">
            {entry.event_type}
          </span>
          {entry.target_id && (
            <span className="hidden truncate rounded bg-hub-bg px-1.5 py-0.5 font-mono text-[10px] text-slate-400 md:inline">
              {entry.target_type ? `${entry.target_type}:` : ""}
              {entry.target_id}
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-3 text-[11px] text-slate-400">
          <span className="hidden font-mono text-[10px] text-slate-500 sm:inline">
            {entry.actor}
          </span>
          <span className="font-mono text-[10px] text-slate-500">
            {entry.created_at.replace("T", " ").slice(0, 19)}Z
          </span>
        </div>
      </button>

      {expanded && (
        <div className="space-y-2 border-t border-hub-border/50 bg-[#0b1018] px-4 py-2.5 text-[11px]">
          <div className="flex flex-wrap gap-4 font-mono text-[10px] text-slate-400">
            <span>id: {entry.id}</span>
            <span>actor: {entry.actor}</span>
            <span>prev_hash: {entry.prev_hash.slice(0, 18)}…</span>
            <span>entry_hash: {entry.entry_hash.slice(0, 18)}…</span>
          </div>
          <pre className="max-h-56 overflow-auto rounded-lg border border-hub-border/70 bg-hub-bg p-2.5 font-mono text-[11px] text-slate-200">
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
  isLoadingAnalytics,
  providers,
  onResetCircuit,
  onRefreshAnalytics,
}: AnalyticsAuditViewProps) {
  const [severityFilter, setSeverityFilter] = useState<"ALL" | AuditSeverity>(
    "ALL",
  );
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
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-hub-bg px-5 py-4">
      <div className="mx-auto w-full max-w-6xl space-y-5">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-lg font-semibold text-white">
              <BarChart3 className="h-5 w-5 text-hub-accent" />
              <span>Аналитика и Аудит (LLMOps)</span>
            </h1>
            <p className="mt-0.5 text-xs text-slate-400">
              Локальный биллинг, экономия относительно flagship-моделей,
              разбивка по 25 категориям, квоты и хэш-цепочка audit_logs.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {analytics && (
              <span className="rounded-lg border border-hub-border bg-hub-panel px-2.5 py-1.5 font-mono text-[11px] text-slate-300">
                1 USD = {analytics.fx_usd_rub.toFixed(2)} ₽
              </span>
            )}
            <button
              type="button"
              onClick={handleRefreshAll}
              disabled={isLoadingAnalytics || auditQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-panel px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:bg-hub-elevated disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${
                  isLoadingAnalytics || auditQuery.isFetching
                    ? "animate-spin text-hub-accent"
                    : "text-slate-400"
                }`}
              />
              <span>Обновить</span>
            </button>
          </div>
        </div>

        {/* KPI Grid */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <KpiCard
            title="Расходы (USD / RUB)"
            value={`$${(analytics?.total_cost_usd ?? 0).toFixed(4)}`}
            subvalue={`${(analytics?.total_cost_rub ?? 0).toFixed(2)} ₽ • ${analytics?.total_requests ?? 0} запр. • ${totalTokens} tok`}
            icon={<Coins className="h-4 w-4 text-sky-400" />}
          />
          <KpiCard
            title="Расчётная экономия"
            value={`$${(analytics?.estimated_savings_usd ?? 0).toFixed(4)}`}
            subvalue={`~${(analytics?.estimated_savings_rub ?? 0).toFixed(2)} ₽ vs flagship`}
            icon={<Zap className="h-4 w-4 text-emerald-400" />}
            tone={(analytics?.estimated_savings_usd ?? 0) > 0 ? "emerald" : "default"}
          />
          <KpiCard
            title="Средняя задержка"
            value={`${Math.round(analytics?.avg_latency_ms ?? 0)} мс`}
            subvalue={`in ${analytics?.total_prompt_tokens ?? 0} / out ${analytics?.total_completion_tokens ?? 0} tok`}
            icon={<Clock className="h-4 w-4 text-violet-400" />}
          />
          <KpiCard
            title="Эскалации"
            value={`${(analytics?.escalation_rate_pct ?? 0).toFixed(1)}%`}
            subvalue="Доля запросов с 1-клик эскалацией"
            icon={<ArrowUpRight className="h-4 w-4 text-sky-400" />}
          />
          <KpiCard
            title="Fallback-маршруты"
            value={`${analytics?.fallback_count ?? 0}`}
            subvalue={`${(analytics?.fallback_rate_pct ?? 0).toFixed(1)}% от всех прогонов`}
            icon={<AlertTriangle className="h-4 w-4 text-amber-400" />}
            tone={(analytics?.fallback_count ?? 0) > 0 ? "amber" : "default"}
          />
          <KpiCard
            title="Circuit Breaker"
            value={`${analytics?.circuit_trip_count ?? 0}`}
            subvalue="CIRCUIT_OPENED / GEO_DRIFT"
            icon={<ShieldAlert className="h-4 w-4 text-rose-400" />}
            tone={(analytics?.circuit_trip_count ?? 0) > 0 ? "rose" : "default"}
          />
        </div>

        {/* Provider Breakdown + Daily Dynamics */}
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {/* By Provider */}
          <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Activity className="h-4 w-4 text-sky-400" />
                <span>Расходы и токены по провайдерам</span>
              </h2>
              <span className="text-[11px] text-slate-400">
                {analytics?.by_provider.length ?? 0} пров.
              </span>
            </div>

            {!analytics || analytics.by_provider.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hub-border/70 px-3 py-6 text-center text-xs text-slate-500">
                Нет записей в `usage_ledger`. Отправьте запрос в чате.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-hub-border text-[11px] text-slate-400">
                      <th className="pb-2 pr-3 font-medium">Провайдер</th>
                      <th className="pb-2 pr-3 font-medium">Запросы</th>
                      <th className="pb-2 pr-3 font-medium">Токены</th>
                      <th className="pb-2 text-right font-medium">USD / RUB</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hub-border/50">
                    {analytics.by_provider.map((item) => (
                      <tr key={item.provider_id} className="text-slate-200">
                        <td className="py-2 pr-3 font-mono font-medium text-sky-300">
                          {item.provider_id}
                        </td>
                        <td className="w-36 py-2 pr-3">
                          <div className="flex items-center gap-2">
                            <span className="w-7 font-mono text-[11px]">
                              {item.requests}
                            </span>
                            <ProgressBar
                              pct={(item.requests / maxProviderReq) * 100}
                              colorClass="bg-sky-400"
                            />
                          </div>
                        </td>
                        <td className="py-2 pr-3 font-mono text-[11px] text-slate-300">
                          {item.tokens}
                        </td>
                        <td className="py-2 text-right font-mono text-[11px] text-emerald-300">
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
          <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                <Calendar className="h-4 w-4 text-violet-400" />
                <span>Дневная динамика</span>
              </h2>
              <span className="text-[11px] text-slate-400">
                {analytics?.by_day.length ?? 0} дн.
              </span>
            </div>

            {!analytics || analytics.by_day.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hub-border/70 px-3 py-6 text-center text-xs text-slate-500">
                Дневная статистика появится после первого завершённого запроса.
              </div>
            ) : (
              <div className="space-y-2.5">
                {analytics.by_day.map((day) => (
                  <div
                    key={day.date}
                    className="rounded-lg border border-hub-border/60 bg-hub-bg/70 px-3 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-medium text-slate-200">
                        {day.date}
                      </span>
                      <span className="font-mono text-[11px] text-slate-400">
                        {day.requests} запр. • {day.tokens} tok •{" "}
                        <span className="text-emerald-300">
                          ${day.cost_usd.toFixed(5)} ({day.cost_rub.toFixed(2)}₽)
                        </span>
                      </span>
                    </div>
                    <div className="mt-1.5">
                      <ProgressBar
                        pct={(day.requests / maxDayReq) * 100}
                        colorClass="bg-violet-400"
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* By 25 Canonical Categories */}
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Layers className="h-4 w-4 text-emerald-400" />
              <span>Разбивка по категориям маршрутизации (1–25)</span>
            </h2>
            <span className="text-[11px] text-slate-400">
              Активно категорий: {analytics?.by_category.length ?? 0} / 25
            </span>
          </div>

          {!analytics || analytics.by_category.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hub-border/70 px-3 py-6 text-center text-xs text-slate-500">
              Категории появятся по мере выполнения запросов Triage Engine.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-hub-border text-[11px] text-slate-400">
                    <th className="pb-2 pr-3 font-medium">ID</th>
                    <th className="pb-2 pr-3 font-medium">Блок</th>
                    <th className="pb-2 pr-3 font-medium">Категория (slug)</th>
                    <th className="pb-2 pr-3 font-medium">Запросы</th>
                    <th className="pb-2 pr-3 font-medium">Токены</th>
                    <th className="pb-2 pr-3 font-medium">Эскалации</th>
                    <th className="pb-2 text-right font-medium">USD / RUB</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hub-border/50">
                  {analytics.by_category.map((cat) => (
                    <tr key={cat.category_id} className="text-slate-200">
                      <td className="py-2 pr-3 font-mono font-semibold text-slate-300">
                        #{cat.category_id}
                      </td>
                      <td className="py-2 pr-3">
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                            BLOCK_BADGE[cat.block_id] ??
                            "border-slate-600 bg-slate-800 text-slate-300"
                          }`}
                        >
                          {cat.block_id}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-sky-300">
                        {cat.category_slug}
                      </td>
                      <td className="w-40 py-2 pr-3">
                        <div className="flex items-center gap-2">
                          <span className="w-7 font-mono text-[11px]">
                            {cat.requests}
                          </span>
                          <ProgressBar
                            pct={(cat.requests / maxCategoryReq) * 100}
                            colorClass="bg-emerald-400"
                          />
                        </div>
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-slate-300">
                        {cat.tokens}
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px]">
                        {cat.escalated_count > 0 ? (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">
                            {cat.escalated_count}
                          </span>
                        ) : (
                          <span className="text-slate-500">0</span>
                        )}
                      </td>
                      <td className="py-2 text-right font-mono text-[11px] text-emerald-300">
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
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Zap className="h-4 w-4 text-amber-400" />
              <span>Квоты провайдеров и Circuit Breaker</span>
            </h2>
            <button
              type="button"
              onClick={() => setShowAllProviders((prev) => !prev)}
              className="rounded border border-hub-border bg-hub-bg px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-slate-500 hover:text-white"
            >
              {showAllProviders
                ? "Только активные/с ключами"
                : `Показать все (${providers.length})`}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
            {displayedProviders.map((prov) => {
              const isOpen = prov.circuit_state !== "CLOSED";
              return (
                <div
                  key={prov.id}
                  className={`rounded-lg border p-3 text-xs ${
                    isOpen || prov.health === "GEO_BLOCKED"
                      ? "border-rose-500/40 bg-rose-950/15"
                      : "border-hub-border/70 bg-hub-bg/70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-white">
                        {prov.display_name}
                      </div>
                      <div className="font-mono text-[10px] text-slate-400">
                        {prov.id} · {prov.contour} · {prov.proxy_policy}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                          prov.circuit_state === "CLOSED"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : prov.circuit_state === "HALF_OPEN"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-rose-500/20 text-rose-300"
                        }`}
                      >
                        {prov.circuit_state}
                      </span>
                      {isOpen && (
                        <button
                          type="button"
                          onClick={() => onResetCircuit(prov.id)}
                          title="Сбросить Circuit Breaker в CLOSED"
                          className="rounded border border-amber-500/40 bg-amber-500/15 p-1 text-amber-200 hover:bg-amber-500/25"
                        >
                          <RotateCcw className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="mt-2.5 space-y-1.5">
                    {prov.quotas.length === 0 ? (
                      <div className="text-[11px] text-slate-500">
                        Квоты не настроены
                      </div>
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
                            <div className="mb-1 flex justify-between font-mono text-[10px] text-slate-300">
                              <span className="truncate">{label}</span>
                              <span>{Math.round(pct)}%</span>
                            </div>
                            {!isUnlimited && (
                              <ProgressBar
                                pct={pct}
                                colorClass={
                                  pct >= 90 ? "bg-rose-500" : "bg-sky-400"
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
        <section className="rounded-xl border border-hub-border bg-hub-panel p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                <ShieldCheck className="h-4 w-4 text-sky-400" />
                <span>Журнал аудита (`audit_logs`)</span>
              </h2>
              <p className="text-[11px] text-slate-400">
                Неизменяемая хэш-цепочка событий безопасности, Circuit Breaker,
                fallback-переключений и HITL.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-1 rounded-lg border border-hub-border bg-hub-bg p-0.5">
                {SEVERITY_FILTERS.map((sev) => (
                  <button
                    key={sev.id}
                    type="button"
                    onClick={() => setSeverityFilter(sev.id)}
                    className={`rounded-md px-2 py-1 font-mono text-[10px] font-medium transition ${
                      severityFilter === sev.id
                        ? "bg-hub-accent text-white"
                        : "text-slate-400 hover:text-slate-200"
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
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 transition hover:bg-sky-500/25 disabled:opacity-50"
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
              className={`mb-3 flex items-center justify-between rounded-lg border px-3 py-2 text-xs ${
                verifyResult.valid
                  ? "border-emerald-500/40 bg-emerald-950/30 text-emerald-200"
                  : "border-rose-500/50 bg-rose-950/30 text-rose-200"
              }`}
            >
              <div className="flex items-center gap-2">
                {verifyResult.valid ? (
                  <ShieldCheck className="h-4 w-4 text-emerald-400" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-rose-400" />
                )}
                <span>
                  {verifyResult.valid
                    ? `Целостность подтверждена: проверено ${verifyResult.total_entries} записей, нарушений не обнаружено.`
                    : `Нарушение хэш-цепочки на seq #${verifyResult.broken_seq_no ?? "?"}: ${verifyResult.reason ?? "несовпадение хэша"}`}
                </span>
              </div>
              <span className="font-mono text-[10px] opacity-75">
                GET /api/v1/audit/verify-chain
              </span>
            </div>
          )}

          {auditQuery.isLoading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin text-hub-accent" />
              <span>Загрузка журнала аудита...</span>
            </div>
          ) : auditEntries.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hub-border/70 px-3 py-6 text-center text-xs text-slate-500">
              События с выбранным уровнем важности отсутствуют.
            </div>
          ) : (
            <div className="max-h-96 overflow-y-auto rounded-lg border border-hub-border bg-hub-bg/60">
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
