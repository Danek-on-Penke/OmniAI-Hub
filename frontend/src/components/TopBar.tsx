/** Top bar: contour-grouped provider/model selector, proxy badge, WS indicator, and Settings trigger. */

import {
  BarChart3,
  FolderGit2,
  Globe,
  Layers,
  Settings,
  ShieldAlert,
  Wifi,
  WifiOff,
  Workflow,
} from "lucide-react";
import type { WsConnectionStatus } from "../api/ws";
import type { MainView, MemoryTab } from "../store/useHubStore";
import type { OrchestratorNavIndicator } from "./Sidebar";
import type {
  Contour,
  CostPreference,
  Project,
  ProviderStatus,
} from "../types/api";

interface TopBarProps {
  providers: ProviderStatus[];
  selectionMode: "auto" | "explicit";
  selectedProviderId: string | null;
  selectedModelId: string | null;
  costPreference: CostPreference;
  wsStatus: WsConnectionStatus;
  lastWsSeq: number;
  activeView: MainView;
  activeProject: Project | null;
  pendingApprovalsCount: number;
  orchestratorIndicator?: OrchestratorNavIndicator;
  pipelineActiveCount?: number;
  onChangeView: (view: MainView) => void;
  onSelectAuto: () => void;
  onSelectModel: (providerId: string, modelId: string) => void;
  onChangeCostPreference: (pref: CostPreference) => void;
  onOpenSettings: () => void;
  onOpenMemoryTab: (tab: MemoryTab) => void;
}

const CONTOUR_LABELS: Record<Contour, string> = {
  direct_api: "Контур A · Direct API",
  local_runtime: "Контур B · Local Runtime",
  cli_agent_bridge: "Контур C · CLI Agents",
  web_handoff: "Контур D · Web Handoff (Этап 5)",
};

const CONTOUR_ORDER: Contour[] = [
  "direct_api",
  "local_runtime",
  "cli_agent_bridge",
  "web_handoff",
];

const COST_PREFS: { id: CostPreference; label: string }[] = [
  { id: "eco_first", label: "Eco" },
  { id: "balanced", label: "Balanced" },
  { id: "quality_first", label: "Flagship" },
  { id: "local_only", label: "Local" },
];

export function TopBar({
  providers,
  selectionMode,
  selectedProviderId,
  selectedModelId,
  costPreference,
  wsStatus,
  lastWsSeq,
  activeView,
  activeProject,
  pendingApprovalsCount,
  orchestratorIndicator = "idle",
  pipelineActiveCount = 0,
  onChangeView,
  onSelectAuto,
  onSelectModel,
  onChangeCostPreference,
  onOpenSettings,
  onOpenMemoryTab,
}: TopBarProps) {
  const activeProvider =
    selectionMode === "explicit" && selectedProviderId
      ? providers.find((p) => p.id === selectedProviderId)
      : undefined;

  const currentSelectValue =
    selectionMode === "explicit" && selectedModelId ? selectedModelId : "__auto__";

  const handleModelChange = (value: string) => {
    if (value === "__auto__") {
      onSelectAuto();
      return;
    }
    const provider = providers.find((p) =>
      p.models.some((m) => m.id === value),
    );
    if (provider) {
      onSelectModel(provider.id, value);
    }
  };

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-hub-border bg-hub-panel px-4">
      <div className="flex min-w-0 items-center gap-3">
        {/* Grouped Provider / Model Selector */}
        <div className="flex items-center gap-2">
          <label
            htmlFor="model-selector"
            className="text-xs font-medium text-slate-400"
          >
            Модель:
          </label>
          <select
            id="model-selector"
            value={currentSelectValue}
            onChange={(e) => handleModelChange(e.target.value)}
            className="max-w-xs rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs font-medium text-slate-100 outline-none transition focus:border-hub-accent"
          >
            <option value="__auto__">
              Auto · Rule Engine ({costPreference})
            </option>
            {CONTOUR_ORDER.map((contour) => {
              const groupProviders = providers.filter(
                (p) => p.contour === contour,
              );
              if (groupProviders.length === 0) return null;
              const isFutureContour =
                contour === "cli_agent_bridge" || contour === "web_handoff";

              return (
                <optgroup key={contour} label={CONTOUR_LABELS[contour]}>
                  {groupProviders.flatMap((prov) =>
                    prov.models.map((model) => {
                      const needsKey =
                        prov.contour === "direct_api" &&
                        prov.id !== "mock" &&
                        !prov.has_secret;
                      const suffix = isFutureContour
                        ? " [Этап 4/5]"
                        : !prov.enabled
                          ? " [выкл.]"
                          : prov.circuit_state === "OPEN"
                            ? " [OPEN]"
                            : needsKey
                              ? " [нет ключа]"
                              : "";
                      return (
                        <option
                          key={model.id}
                          value={model.id}
                          disabled={isFutureContour || !prov.enabled || !model.enabled}
                        >
                          {prov.display_name} — {model.display_name}
                          {suffix}
                        </option>
                      );
                    }),
                  )}
                </optgroup>
              );
            })}
          </select>
        </div>

        {/* Proxy & Geo badge */}
        {activeProvider ? (
          <span
            className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 font-mono text-[11px] font-medium ${
              activeProvider.health === "GEO_BLOCKED"
                ? "border-rose-500/50 bg-rose-500/15 text-rose-300"
                : activeProvider.proxy_policy === "DIRECT"
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : activeProvider.proxy_policy === "STATIC_PINNED_PROXY"
                    ? "border-sky-500/40 bg-sky-500/10 text-sky-300"
                    : "border-violet-500/40 bg-violet-500/10 text-violet-300"
            }`}
          >
            {activeProvider.health === "GEO_BLOCKED" ? (
              <ShieldAlert className="h-3.5 w-3.5" />
            ) : (
              <Globe className="h-3.5 w-3.5" />
            )}
            <span>
              {activeProvider.health === "GEO_BLOCKED"
                ? "GEO_BLOCKED"
                : activeProvider.proxy_policy === "STATIC_PINNED_PROXY"
                  ? `PROXY · ${activeProvider.geo_pin_country ?? "PIN"}`
                  : activeProvider.proxy_policy}
            </span>
          </span>
        ) : (
          <div className="hidden items-center gap-1 rounded-lg border border-hub-border bg-hub-bg p-0.5 sm:flex">
            {COST_PREFS.map((pref) => (
              <button
                key={pref.id}
                type="button"
                onClick={() => onChangeCostPreference(pref.id)}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
                  costPreference === pref.id
                    ? "bg-hub-accent text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {pref.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right side: Project / HITL / WebSocket Status + Settings */}
      <div className="flex shrink-0 items-center gap-2">
        <button
          type="button"
          onClick={() =>
            onChangeView(
              activeView === "orchestrator" ? "chat" : "orchestrator",
            )
          }
          title="Переключить экран «Оркестратор»"
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
            activeView === "orchestrator"
              ? "border-hub-accent bg-hub-accent/20 text-white"
              : "border-hub-border bg-hub-bg text-slate-300 hover:border-slate-500 hover:text-white"
          }`}
        >
          <Workflow className="h-3.5 w-3.5 text-hub-accent" />
          <span className="hidden lg:inline">Оркестратор</span>
          {orchestratorIndicator === "approval" && (
            <span
              title="Ожидает HITL-подтверждения"
              className="h-2 w-2 rounded-full bg-amber-400 animate-pulse"
            />
          )}
          {orchestratorIndicator === "running" && (
            <span
              title="Выполняется DAG-прогон"
              className="h-2 w-2 rounded-full bg-sky-400 animate-pulse"
            />
          )}
        </button>

        <button
          type="button"
          onClick={() =>
            onChangeView(activeView === "pipelines" ? "chat" : "pipelines")
          }
          title="Переключить экран «Пайплайны и Артефакты»"
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
            activeView === "pipelines"
              ? "border-hub-accent bg-hub-accent/20 text-white"
              : "border-hub-border bg-hub-bg text-slate-300 hover:border-slate-500 hover:text-white"
          }`}
        >
          <Layers className="h-3.5 w-3.5 text-hub-accent" />
          <span className="hidden lg:inline">Пайплайны</span>
          {pipelineActiveCount > 0 && (
            <span
              title="Активные пайплайны"
              className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse"
            />
          )}
        </button>

        <button
          type="button"
          onClick={() =>
            onChangeView(activeView === "analytics" ? "chat" : "analytics")
          }
          title="Переключить экран «Аналитика и Аудит»"
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
            activeView === "analytics"
              ? "border-hub-accent bg-hub-accent/20 text-white"
              : "border-hub-border bg-hub-bg text-slate-300 hover:border-slate-500 hover:text-white"
          }`}
        >
          <BarChart3 className="h-3.5 w-3.5 text-hub-accent" />
          <span className="hidden lg:inline">Аналитика</span>
        </button>

        <button
          type="button"
          onClick={() => onOpenMemoryTab("projects")}
          title={
            activeProject
              ? `Активный проект: ${activeProject.root_path}`
              : "Выбрать активный проект"
          }
          className={`hidden items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition md:inline-flex ${
            activeProject
              ? "border-sky-500/40 bg-sky-500/10 text-sky-200 hover:bg-sky-500/20"
              : "border-hub-border bg-hub-bg text-slate-400 hover:border-slate-500 hover:text-slate-200"
          }`}
        >
          <FolderGit2 className="h-3.5 w-3.5" />
          <span className="max-w-[140px] truncate">
            {activeProject ? activeProject.name : "Без проекта"}
          </span>
        </button>

        {pendingApprovalsCount > 0 && (
          <button
            type="button"
            onClick={() => onOpenMemoryTab("mcp")}
            title="Ожидающие HITL-подтверждения MCP"
            className="inline-flex items-center gap-1 rounded-lg border border-amber-500/50 bg-amber-500/15 px-2.5 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-500/25"
          >
            <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
            <span>HITL: {pendingApprovalsCount}</span>
          </button>
        )}
        <div
          title={`WebSocket (${wsStatus}), seq=${lastWsSeq}`}
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
            wsStatus === "connected"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : wsStatus === "reconnecting" || wsStatus === "connecting"
                ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {wsStatus === "connected" ? (
            <Wifi className="h-3.5 w-3.5" />
          ) : (
            <WifiOff className="h-3.5 w-3.5" />
          )}
          <span>
            {wsStatus === "connected"
              ? "WS: Подключён"
              : wsStatus === "reconnecting"
                ? "WS: Реконнект..."
                : wsStatus === "connecting"
                  ? "WS: Подключение..."
                  : "WS: Отключён"}
          </span>
        </div>

        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 hover:bg-hub-elevated"
        >
          <Settings className="h-3.5 w-3.5 text-slate-400" />
          <span>Настройки</span>
        </button>
      </div>
    </header>
  );
}
