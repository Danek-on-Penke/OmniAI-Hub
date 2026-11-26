/** Left sidebar: conversation history CRUD + compact provider health, quotas & Circuit Breaker panel. */

import {
  Activity,
  BarChart3,
  BrainCircuit,
  Layers,
  MessageSquare,
  Plus,
  RotateCcw,
  ShieldAlert,
  Trash2,
  Workflow,
} from "lucide-react";
import type {
  ConversationSummary,
  LlmOpsAnalytics,
  ProviderStatus,
} from "../types/api";
import type { MainView } from "../store/useHubStore";

export type OrchestratorNavIndicator = "idle" | "running" | "approval";

interface SidebarProps {
  conversations: ConversationSummary[];
  activeConversationId: string | null;
  providers: ProviderStatus[];
  analytics: LlmOpsAnalytics | undefined;
  activeView: MainView;
  pendingApprovalsCount: number;
  orchestratorIndicator?: OrchestratorNavIndicator;
  pipelineActiveCount?: number;
  onChangeView: (view: MainView) => void;
  onSelectConversation: (id: string) => void;
  onCreateConversation: () => void;
  onDeleteConversation: (id: string) => void;
  onResetCircuit: (providerId: string) => void;
  onOpenSettings: () => void;
}

function formatQuotaSummary(provider: ProviderStatus): {
  label: string;
  pct: number;
} {
  if (provider.quotas.length === 0) {
    return { label: "Нет квот", pct: 0 };
  }
  const primary = provider.quotas[0];
  if (primary.quota_mode === "unlimited_local") {
    return { label: "Локально ∞", pct: 0 };
  }
  if (primary.quota_mode === "heuristic_window") {
    const limit = primary.limit_units || 1;
    const pct = Math.min(100, Math.round((primary.used_units / limit) * 100));
    return {
      label: `${Math.round(primary.used_units)}/${Math.round(primary.limit_units)} (${primary.window_name})`,
      pct,
    };
  }
  const limit = primary.budget_limit || 0;
  const spent = primary.budget_spent || 0;
  const curSymbol = primary.budget_currency === "RUB" ? "₽" : "$";
  const pct =
    limit > 0 ? Math.min(100, Math.round((spent / limit) * 100)) : 0;
  return {
    label:
      limit > 0
        ? `${curSymbol}${spent.toFixed(3)} / ${curSymbol}${limit.toFixed(0)}`
        : `${curSymbol}${spent.toFixed(4)}`,
    pct,
  };
}

function healthDotClass(provider: ProviderStatus): string {
  if (!provider.enabled) return "bg-slate-600";
  if (provider.health === "GEO_BLOCKED") return "bg-rose-500 animate-pulse";
  if (provider.circuit_state === "OPEN" || provider.health === "UNAVAILABLE") {
    return "bg-rose-500";
  }
  if (provider.circuit_state === "HALF_OPEN" || provider.health === "DEGRADED") {
    return "bg-amber-400";
  }
  return "bg-emerald-400";
}

export function Sidebar({
  conversations,
  activeConversationId,
  providers,
  analytics,
  activeView,
  pendingApprovalsCount,
  orchestratorIndicator = "idle",
  pipelineActiveCount = 0,
  onChangeView,
  onSelectConversation,
  onCreateConversation,
  onDeleteConversation,
  onResetCircuit,
  onOpenSettings,
}: SidebarProps) {
  // Show tripped/alert providers, mock, local runtimes, and configured API providers first.
  const visibleProviders = [...providers]
    .filter(
      (p) =>
        p.id === "mock" ||
        p.has_secret ||
        p.contour === "local_runtime" ||
        p.circuit_state !== "CLOSED" ||
        p.health === "GEO_BLOCKED",
    )
    .sort((a, b) => {
      const aAlert = a.circuit_state !== "CLOSED" || a.health === "GEO_BLOCKED" ? 0 : 1;
      const bAlert = b.circuit_state !== "CLOSED" || b.health === "GEO_BLOCKED" ? 0 : 1;
      if (aAlert !== bAlert) return aAlert - bAlert;
      if (a.id === "mock") return -1;
      if (b.id === "mock") return 1;
      return a.display_name.localeCompare(b.display_name);
    });

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r border-hub-border bg-hub-panel">
      {/* Brand + New chat */}
      <div className="flex items-center justify-between border-b border-hub-border px-4 py-3">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-hub-accent/20 text-sm font-bold text-hub-accent">
            O
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-slate-100">
              OmniAI Hub
            </div>
            <div className="text-[10px] text-slate-400">
              Local-First Gateway MVP
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => {
            onChangeView("chat");
            onCreateConversation();
          }}
          title="Новый диалог"
          className="inline-flex items-center gap-1 rounded-lg bg-hub-accent px-2.5 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>Чат</span>
        </button>
      </div>

      {/* Primary Navigation Switcher */}
      <div className="grid grid-cols-2 gap-1 border-b border-hub-border px-2.5 py-2">
        <button
          type="button"
          onClick={() => onChangeView("chat")}
          className={`inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            activeView === "chat"
              ? "bg-hub-accent text-white"
              : "bg-hub-bg text-slate-300 hover:bg-hub-elevated hover:text-white"
          }`}
        >
          <MessageSquare className="h-3.5 w-3.5 shrink-0" />
          <span>Чат</span>
        </button>
        <button
          type="button"
          onClick={() => onChangeView("memory")}
          className={`inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            activeView === "memory"
              ? "bg-hub-accent text-white"
              : "bg-hub-bg text-slate-300 hover:bg-hub-elevated hover:text-white"
          }`}
        >
          <BrainCircuit className="h-3.5 w-3.5 shrink-0" />
          <span>Память</span>
          {pendingApprovalsCount > 0 && (
            <span className="rounded-full bg-amber-500 px-1 py-0.2 text-[9px] font-bold text-slate-950">
              {pendingApprovalsCount}
            </span>
          )}
        </button>
        <button
          type="button"
          onClick={() => onChangeView("orchestrator")}
          className={`inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            activeView === "orchestrator"
              ? "bg-hub-accent text-white"
              : "bg-hub-bg text-slate-300 hover:bg-hub-elevated hover:text-white"
          }`}
        >
          <Workflow className="h-3.5 w-3.5 shrink-0" />
          <span>Оркестратор</span>
          {orchestratorIndicator === "approval" && (
            <span
              title="Ожидает HITL-подтверждения"
              className="h-2 w-2 rounded-full bg-amber-400 animate-pulse"
            />
          )}
          {orchestratorIndicator === "running" && (
            <span
              title="Выполняется DAG-оркестрация"
              className="h-2 w-2 rounded-full bg-sky-400 animate-pulse"
            />
          )}
        </button>
        <button
          type="button"
          onClick={() => onChangeView("pipelines")}
          className={`inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            activeView === "pipelines"
              ? "bg-hub-accent text-white"
              : "bg-hub-bg text-slate-300 hover:bg-hub-elevated hover:text-white"
          }`}
        >
          <Layers className="h-3.5 w-3.5 shrink-0" />
          <span>Пайплайны</span>
          {pipelineActiveCount > 0 && (
            <span
              title="Активные мультимодальные пайплайны"
              className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse"
            />
          )}
        </button>
        <button
          type="button"
          onClick={() => onChangeView("analytics")}
          className={`col-span-2 inline-flex items-center justify-center gap-1 rounded-lg px-2 py-1.5 text-[11px] font-medium transition ${
            activeView === "analytics"
              ? "bg-hub-accent text-white"
              : "bg-hub-bg text-slate-300 hover:bg-hub-elevated hover:text-white"
          }`}
        >
          <BarChart3 className="h-3.5 w-3.5 shrink-0" />
          <span>Аналитика и Аудит</span>
        </button>
      </div>

      {/* Conversations list */}
      <div className="flex-1 overflow-y-auto px-2 py-2">
        <div className="px-2 pb-1.5 text-[11px] font-medium uppercase tracking-wider text-slate-500">
          Диалоги ({conversations.length})
        </div>
        {conversations.length === 0 ? (
          <div className="rounded-lg border border-dashed border-hub-border/70 px-3 py-4 text-center text-xs text-slate-500">
            Нет сохранённых диалогов. Напишите сообщение или нажмите «+ Чат».
          </div>
        ) : (
          <ul className="space-y-1">
            {conversations.map((conv) => {
              const isActive = conv.id === activeConversationId;
              return (
                <li key={conv.id}>
                  <div
                    role="button"
                    tabIndex={0}
                    onClick={() => {
                      onChangeView("chat");
                      onSelectConversation(conv.id);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onChangeView("chat");
                        onSelectConversation(conv.id);
                      }
                    }}
                    className={`group flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition ${
                      isActive
                        ? "bg-hub-elevated text-white ring-1 ring-hub-border"
                        : "text-slate-300 hover:bg-hub-elevated/60 hover:text-white"
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <MessageSquare className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <div className="min-w-0">
                        <div className="truncate font-medium">{conv.title}</div>
                        <div className="text-[10px] text-slate-500">
                          {conv.message_count} сообщ.
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      title="Удалить диалог"
                      onClick={(e) => {
                        e.stopPropagation();
                        onDeleteConversation(conv.id);
                      }}
                      className="rounded p-1 text-slate-500 opacity-0 transition hover:bg-rose-500/20 hover:text-rose-400 group-hover:opacity-100"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Compact Quotas, Spend & Circuit Breaker Status Panel */}
      <div className="border-t border-hub-border bg-[#0e131d] p-3">
        <div className="mb-2 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Activity className="h-3.5 w-3.5 text-hub-accent" />
            <span>Провайдеры & Квоты</span>
          </div>
          <button
            type="button"
            onClick={onOpenSettings}
            className="text-[11px] text-sky-400 hover:text-sky-300"
          >
            Все ({providers.length})
          </button>
        </div>

        {/* Total spend & savings pill */}
        <button
          type="button"
          onClick={() => onChangeView("analytics")}
          title="Открыть экран Аналитика и Аудит"
          className="mb-2.5 flex w-full flex-col gap-0.5 rounded-lg border border-hub-border/70 bg-hub-panel px-2.5 py-1.5 text-left text-[11px] transition hover:border-hub-accent/60"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-slate-400">Расходы (Ledger):</span>
            <span className="font-mono font-medium text-slate-200">
              ${(analytics?.total_cost_usd ?? 0).toFixed(4)} ·{" "}
              {(analytics?.total_cost_rub ?? 0).toFixed(2)}₽
            </span>
          </div>
          {(analytics?.estimated_savings_usd ?? 0) > 0 && (
            <div className="flex w-full items-center justify-between text-[10px] text-emerald-400">
              <span>Экономия vs flagship:</span>
              <span className="font-mono">
                +${analytics!.estimated_savings_usd.toFixed(4)}
              </span>
            </div>
          )}
        </button>

        <div className="max-h-48 space-y-2 overflow-y-auto pr-0.5">
          {visibleProviders.map((prov) => {
            const q = formatQuotaSummary(prov);
            const isOpen = prov.circuit_state !== "CLOSED";
            const isGeoBlocked = prov.health === "GEO_BLOCKED";

            return (
              <div
                key={prov.id}
                className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
                  isGeoBlocked || isOpen
                    ? "border-rose-500/40 bg-rose-950/20"
                    : "border-hub-border/60 bg-hub-panel/70"
                }`}
              >
                <div className="flex items-center justify-between gap-1.5">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span
                      className={`h-2 w-2 shrink-0 rounded-full ${healthDotClass(prov)}`}
                    />
                    <span className="truncate font-medium text-slate-200">
                      {prov.display_name}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1">
                    {isGeoBlocked && (
                      <span className="inline-flex items-center gap-0.5 rounded bg-rose-500/20 px-1.5 py-0.5 text-[9px] font-semibold text-rose-300">
                        <ShieldAlert className="h-2.5 w-2.5" />
                        GEO
                      </span>
                    )}
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[9px] font-semibold ${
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
                        title="Сбросить Circuit Breaker в CLOSED"
                        onClick={() => onResetCircuit(prov.id)}
                        className="rounded p-0.5 text-amber-300 transition hover:bg-amber-500/20"
                      >
                        <RotateCcw className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                </div>
                <div className="mt-1 flex items-center justify-between text-[10px] text-slate-400">
                  <span className="truncate">{q.label}</span>
                  <span className="font-mono text-[9px] text-slate-500">
                    {prov.proxy_policy === "STATIC_PINNED_PROXY"
                      ? `PIN·${prov.geo_pin_country ?? "?"}`
                      : prov.proxy_policy === "PROXY_POOL"
                        ? "POOL"
                        : "DIRECT"}
                  </span>
                </div>
                {q.pct > 0 && (
                  <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className={`h-full rounded-full ${
                        q.pct >= 90 ? "bg-rose-500" : "bg-hub-accent"
                      }`}
                      style={{ width: `${q.pct}%` }}
                    />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
