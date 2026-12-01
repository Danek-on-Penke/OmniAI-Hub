/** Unified recessed glass TopBar controls inside the main workspace window. */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import {
  Check,
  ChevronDown,
  Cpu,
  FolderGit2,
  Globe,
  Search,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import type { WsConnectionStatus } from "../api/ws";
import type { MemoryTab } from "../store/useHubStore";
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
  activeProject: Project | null;
  pendingApprovalsCount: number;
  onSelectAuto: () => void;
  onSelectModel: (providerId: string, modelId: string) => void;
  onChangeCostPreference: (pref: CostPreference) => void;
  onOpenMemoryTab: (tab: MemoryTab) => void;
}

const CONTOUR_LABELS: Record<Contour, string> = {
  direct_api: "Контур A · Прямые API",
  local_runtime: "Контур B · Локальные",
  cli_agent_bridge: "Контур C · CLI-агенты",
  web_handoff: "Контур D · Web Handoff",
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

const COST_PREF_LABELS: Record<CostPreference, string> = {
  eco_first: "Eco",
  balanced: "Balanced",
  quality_first: "Flagship",
  local_only: "Local",
};

interface ModelOptionItem {
  key: string;
  groupKey: "auto" | Contour;
  groupLabel: string;
  providerId: string | null;
  modelId: string | null;
  title: string;
  subtitle: string;
  statusLabel: string;
  statusTone: "ok" | "local" | "warn" | "err" | "muted";
  disabled: boolean;
  isSelected: boolean;
}

const STATUS_BADGE_CLASSES: Record<ModelOptionItem["statusTone"], string> = {
  ok: "border-emerald-600/20 bg-emerald-500/12 text-emerald-800",
  local: "border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]",
  warn: "border-amber-600/25 bg-amber-500/15 text-amber-800",
  err: "border-rose-600/20 bg-rose-500/12 text-rose-800",
  muted: "border-[#C6B6A6]/45 bg-[#EAE2D8]/75 text-hub-textMuted",
};

const TOPBAR_GLASS_CAPSULE = "topbar-glass-pill lg-glass";

export function TopBar({
  providers,
  selectionMode,
  selectedProviderId,
  selectedModelId,
  costPreference,
  wsStatus,
  lastWsSeq,
  activeProject,
  pendingApprovalsCount,
  onSelectAuto,
  onSelectModel,
  onChangeCostPreference,
  onOpenMemoryTab,
}: TopBarProps) {
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [modelSearch, setModelSearch] = useState("");
  const [highlightedIndex, setHighlightedIndex] = useState(0);

  const selectorContainerRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const optionRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  const activeProvider =
    selectionMode === "explicit" && selectedProviderId
      ? providers.find((p) => p.id === selectedProviderId)
      : undefined;

  const activeModel =
    activeProvider && selectedModelId
      ? activeProvider.models.find((m) => m.id === selectedModelId)
      : undefined;

  const triggerLabel =
    selectionMode === "explicit" && activeProvider && activeModel
      ? `${activeProvider.display_name} — ${activeModel.display_name}`
      : selectionMode === "explicit" && selectedModelId
        ? selectedModelId
        : `Автомаршрут · ${COST_PREF_LABELS[costPreference]}`;

  const groupedOptions = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    const groups: {
      key: "auto" | Contour;
      label: string;
      items: ModelOptionItem[];
    }[] = [];

    const autoTitle = `Автомаршрут · ${COST_PREF_LABELS[costPreference]}`;
    const autoMatches =
      !q ||
      autoTitle.toLowerCase().includes(q) ||
      "auto smart triage".includes(q);
    if (autoMatches) {
      groups.push({
        key: "auto",
        label: "Автомаршрут",
        items: [
          {
            key: "__auto__",
            groupKey: "auto",
            groupLabel: "Автомаршрут",
            providerId: null,
            modelId: null,
            title: autoTitle,
            subtitle: "Умный подбор провайдера по задаче и квотам",
            statusLabel: "Авто",
            statusTone: "local",
            disabled: false,
            isSelected: selectionMode === "auto",
          },
        ],
      });
    }

    for (const contour of CONTOUR_ORDER) {
      const groupProviders = providers.filter((p) => p.contour === contour);
      if (groupProviders.length === 0) continue;

      const isWorkspaceOnly =
        contour === "cli_agent_bridge" || contour === "web_handoff";
      const items: ModelOptionItem[] = [];

      for (const prov of groupProviders) {
        for (const model of prov.models) {
          const matchesQuery =
            !q ||
            model.display_name.toLowerCase().includes(q) ||
            model.id.toLowerCase().includes(q) ||
            prov.display_name.toLowerCase().includes(q) ||
            prov.id.toLowerCase().includes(q);
          if (!matchesQuery) continue;

          const needsKey =
            prov.contour === "direct_api" &&
            prov.id !== "mock" &&
            !prov.has_secret;
          const isDisabled =
            isWorkspaceOnly || !prov.enabled || !model.enabled;

          let statusLabel = "Готов";
          let statusTone: ModelOptionItem["statusTone"] = "ok";

          if (contour === "cli_agent_bridge") {
            statusLabel = "Оркестратор";
            statusTone = "muted";
          } else if (contour === "web_handoff") {
            statusLabel = "Пайплайны";
            statusTone = "muted";
          } else if (!prov.enabled || !model.enabled) {
            statusLabel = "Выкл.";
            statusTone = "muted";
          } else if (prov.circuit_state === "OPEN") {
            statusLabel = "Пауза";
            statusTone = "warn";
          } else if (needsKey) {
            statusLabel = "Нет ключа";
            statusTone = "err";
          } else if (prov.contour === "local_runtime") {
            statusLabel = "Локально";
            statusTone = "local";
          }

          items.push({
            key: model.id,
            groupKey: contour,
            groupLabel: CONTOUR_LABELS[contour],
            providerId: prov.id,
            modelId: model.id,
            title: model.display_name,
            subtitle: prov.display_name,
            statusLabel,
            statusTone,
            disabled: isDisabled,
            isSelected:
              selectionMode === "explicit" && selectedModelId === model.id,
          });
        }
      }

      if (items.length > 0) {
        groups.push({
          key: contour,
          label: CONTOUR_LABELS[contour],
          items,
        });
      }
    }

    return groups;
  }, [
    costPreference,
    modelSearch,
    providers,
    selectedModelId,
    selectionMode,
  ]);

  const navigableOptions = useMemo(
    () => groupedOptions.flatMap((g) => g.items.filter((item) => !item.disabled)),
    [groupedOptions],
  );

  const safeHighlightedIndex =
    navigableOptions.length > 0
      ? Math.min(highlightedIndex, navigableOptions.length - 1)
      : -1;
  const activeOptionKey =
    safeHighlightedIndex >= 0
      ? navigableOptions[safeHighlightedIndex]?.key
      : undefined;

  const closeMenu = useCallback((restoreFocus = false) => {
    setModelMenuOpen(false);
    setModelSearch("");
    if (restoreFocus) {
      window.requestAnimationFrame(() => {
        triggerRef.current?.focus();
      });
    }
  }, []);

  const selectOption = useCallback(
    (item: ModelOptionItem) => {
      if (item.disabled) return;
      if (item.key === "__auto__" || !item.providerId || !item.modelId) {
        onSelectAuto();
      } else {
        onSelectModel(item.providerId, item.modelId);
      }
      closeMenu(true);
    },
    [closeMenu, onSelectAuto, onSelectModel],
  );

  const openMenu = useCallback(() => {
    const currentIdx = navigableOptions.findIndex((item) => item.isSelected);
    setHighlightedIndex(currentIdx >= 0 ? currentIdx : 0);
    setModelSearch("");
    setModelMenuOpen(true);
    window.requestAnimationFrame(() => {
      searchInputRef.current?.focus();
    });
  }, [navigableOptions]);

  // Outside click and Escape handling while popover is open
  useEffect(() => {
    if (!modelMenuOpen) return;

    const handlePointerDown = (e: MouseEvent) => {
      if (
        selectorContainerRef.current &&
        !selectorContainerRef.current.contains(e.target as Node)
      ) {
        closeMenu(false);
      }
    };

    const handleGlobalKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        closeMenu(true);
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("keydown", handleGlobalKeyDown);
    };
  }, [closeMenu, modelMenuOpen]);

  // Keep keyboard-highlighted option scrolled into view
  useEffect(() => {
    if (!modelMenuOpen || !activeOptionKey) return;
    const targetEl = optionRefs.current[activeOptionKey];
    targetEl?.scrollIntoView({ block: "nearest" });
  }, [activeOptionKey, modelMenuOpen]);

  const handleMenuKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (!modelMenuOpen) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        openMenu();
      }
      return;
    }

    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (navigableOptions.length === 0) return;
      setHighlightedIndex((prev) => (prev + 1) % navigableOptions.length);
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (navigableOptions.length === 0) return;
      setHighlightedIndex(
        (prev) =>
          (prev - 1 + navigableOptions.length) % navigableOptions.length,
      );
      return;
    }
    if (e.key === "Enter") {
      const target =
        safeHighlightedIndex >= 0
          ? navigableOptions[safeHighlightedIndex]
          : undefined;
      if (target) {
        e.preventDefault();
        selectOption(target);
      }
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      closeMenu(true);
    }
  };

  const wsLabel =
    wsStatus === "connected"
      ? "Шлюз подключён"
      : wsStatus === "reconnecting"
        ? "Переподключение…"
        : wsStatus === "connecting"
          ? "Подключение…"
          : "Шлюз офлайн";

  return (
    <header className="flex flex-wrap items-center justify-between gap-2.5 bg-transparent">
      {/* Left/Center Recessed Control Strip: Custom Glass Model Popover, Project, Mode */}
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2.5">
        <div ref={selectorContainerRef} className="relative">
          <button
            ref={triggerRef}
            id="model-selector"
            type="button"
            aria-label="Выбор модели"
            aria-haspopup="listbox"
            aria-expanded={modelMenuOpen}
            aria-controls={modelMenuOpen ? "model-selector-listbox" : undefined}
            onClick={() => (modelMenuOpen ? closeMenu(false) : openMenu())}
            onKeyDown={handleMenuKeyDown}
            className={`tactile-btn inline-flex min-w-[215px] max-w-[310px] items-center justify-between gap-2 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 ${TOPBAR_GLASS_CAPSULE} ${
              modelMenuOpen ? "border-[#B56840]/60" : "hover:border-white"
            }`}
          >
            <span className="flex min-w-0 items-center gap-2">
              {selectionMode === "auto" ? (
                <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
              ) : (
                <Cpu className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
              )}
              <span className="truncate">{triggerLabel}</span>
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 shrink-0 text-hub-textSecondary transition-transform duration-150 ${
                modelMenuOpen ? "rotate-180" : ""
              }`}
            />
          </button>

          {modelMenuOpen && (
            <div
              onKeyDown={handleMenuKeyDown}
              className="glass-model-popover lg-glass absolute left-0 top-full z-50 mt-2 w-[380px] max-w-[90vw] rounded-[22px] p-2.5 text-hub-text"
            >
              {/* Quick Search Bar */}
              <div className="mb-2 flex items-center gap-2 rounded-xl border border-[#C6B6A6]/45 bg-white/70 px-2.5 py-1.5 shadow-[inset_0_1px_2px_rgba(64,46,28,0.06)] focus-within:border-[#B56840]/55 focus-within:bg-white/90">
                <Search className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
                <input
                  ref={searchInputRef}
                  type="text"
                  value={modelSearch}
                  onChange={(e) => {
                    setModelSearch(e.target.value);
                    setHighlightedIndex(0);
                  }}
                  placeholder="Поиск модели или провайдера..."
                  aria-label="Поиск модели или провайдера"
                  aria-controls="model-selector-listbox"
                  aria-activedescendant={
                    activeOptionKey
                      ? `model-option-${activeOptionKey}`
                      : undefined
                  }
                  className="min-w-0 flex-1 bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                />
                {modelSearch && (
                  <button
                    type="button"
                    onClick={() => {
                      setModelSearch("");
                      setHighlightedIndex(0);
                      searchInputRef.current?.focus();
                    }}
                    aria-label="Очистить поиск"
                    className="rounded-full p-0.5 text-hub-textMuted transition hover:bg-black/5 hover:text-hub-text"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </div>

              {/* Scrollable Contour Groups Listbox */}
              <div
                id="model-selector-listbox"
                role="listbox"
                aria-label="Список провайдеров и моделей"
                className="max-h-80 space-y-2.5 overflow-y-auto pr-0.5"
              >
                {groupedOptions.length === 0 ? (
                  <div className="px-3 py-6 text-center text-xs text-hub-textMuted">
                    Ничего не найдено по запросу «{modelSearch}»
                  </div>
                ) : (
                  groupedOptions.map((group) => (
                    <div key={group.key}>
                      <div className="mb-1 px-2 text-[10px] font-semibold uppercase tracking-wider text-hub-textMuted">
                        {group.label}
                      </div>
                      <div className="space-y-1">
                        {group.items.map((item) => {
                          const isHighlighted = item.key === activeOptionKey;
                          return (
                            <button
                              key={item.key}
                              id={`model-option-${item.key}`}
                              ref={(el) => {
                                optionRefs.current[item.key] = el;
                              }}
                              type="button"
                              role="option"
                              aria-selected={item.isSelected}
                              aria-disabled={item.disabled}
                              disabled={item.disabled}
                              onMouseEnter={() => {
                                if (!item.disabled) {
                                  const idx = navigableOptions.findIndex(
                                    (opt) => opt.key === item.key,
                                  );
                                  if (idx >= 0) setHighlightedIndex(idx);
                                }
                              }}
                              onClick={() => selectOption(item)}
                              className={`flex w-full items-center justify-between gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs transition focus-visible:outline-none ${
                                item.disabled
                                  ? "cursor-not-allowed opacity-50"
                                  : item.isSelected
                                    ? "border border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] text-hub-text"
                                    : isHighlighted
                                      ? "bg-white/80 text-hub-text ring-1 ring-[#B56840]/30"
                                      : "text-hub-text hover:bg-white/65"
                              }`}
                            >
                              <div className="min-w-0 flex-1">
                                <div className="truncate font-medium text-hub-text">
                                  {item.title}
                                </div>
                                <div className="truncate text-[11px] text-hub-textMuted">
                                  {item.subtitle}
                                </div>
                              </div>

                              <div className="flex shrink-0 items-center gap-1.5">
                                <span
                                  className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${STATUS_BADGE_CLASSES[item.statusTone]}`}
                                >
                                  {item.statusLabel}
                                </span>
                                {item.isSelected && (
                                  <Check className="h-3.5 w-3.5 text-[#8C4A28]" />
                                )}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={() => onOpenMemoryTab("projects")}
          title={
            activeProject
              ? `Активный проект: ${activeProject.root_path}`
              : "Выбрать активный проект"
          }
          className={`tactile-btn inline-flex min-w-[130px] max-w-[220px] items-center gap-2 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text hover:border-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 ${TOPBAR_GLASS_CAPSULE}`}
        >
          <FolderGit2 className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
          <span className="truncate">
            {activeProject ? activeProject.name : "Без проекта"}
          </span>
        </button>

        {activeProvider ? (
          <span
            title={`Политика сети: ${activeProvider.proxy_policy}${
              activeProvider.geo_pin_country
                ? ` (${activeProvider.geo_pin_country})`
                : ""
            }`}
            className={`inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-medium ${
              activeProvider.health === "GEO_BLOCKED"
                ? "border border-hub-err/35 bg-hub-errBg text-hub-err"
                : `${TOPBAR_GLASS_CAPSULE} text-hub-textSecondary`
            }`}
          >
            {activeProvider.health === "GEO_BLOCKED" ? (
              <ShieldAlert className="h-3.5 w-3.5 text-hub-err" />
            ) : (
              <Globe className="h-3.5 w-3.5 text-[#8C4A28]" />
            )}
            <span>
              {activeProvider.health === "GEO_BLOCKED"
                ? "Geo-блокировка"
                : activeProvider.proxy_policy === "STATIC_PINNED_PROXY"
                  ? `Прокси · ${activeProvider.geo_pin_country ?? "PIN"}`
                  : activeProvider.proxy_policy === "PROXY_POOL"
                    ? "Пул прокси"
                    : "Прямой канал"}
            </span>
          </span>
        ) : (
          <div
            role="group"
            aria-label="Приоритет маршрутизации"
            className={`flex flex-wrap items-center gap-0.5 rounded-xl p-0.5 ${TOPBAR_GLASS_CAPSULE}`}
          >
            {COST_PREFS.map((pref) => {
              const active = costPreference === pref.id;
              return (
                <button
                  key={pref.id}
                  type="button"
                  onClick={() => onChangeCostPreference(pref.id)}
                  aria-pressed={active}
                  className={`tactile-btn relative rounded-[9px] px-2.5 py-1 text-[11px] font-medium hover:z-10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 ${
                    active
                      ? "border border-white/90 bg-white/80 text-[#1c1917] shadow-[inset_0_1px_0_rgba(255,255,255,1),0_2px_6px_-2px_rgba(48,32,18,0.14)]"
                      : "text-hub-textSecondary hover:text-hub-text"
                  }`}
                >
                  {pref.label}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Right Utilities Cluster: HITL Badge, Gateway Status Pill, Settings */}
      <div className="flex shrink-0 items-center gap-2">
        {pendingApprovalsCount > 0 && (
          <button
            type="button"
            onClick={() => onOpenMemoryTab("mcp")}
            title="Ожидающие подтверждения HITL"
            className="tactile-btn tabular-nums inline-flex items-center gap-1 rounded-xl border border-[#B56840]/35 bg-[rgba(181,104,64,0.16)] px-2.5 py-1.5 text-xs font-medium text-[#8C4A28] backdrop-blur-md hover:bg-[rgba(181,104,64,0.24)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
          >
            <ShieldAlert className="h-3.5 w-3.5" />
            <span>{pendingApprovalsCount}</span>
          </button>
        )}

        <div
          title={`${wsLabel} (seq=${lastWsSeq})`}
          aria-label={wsLabel}
          className={`inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-[11px] font-medium text-hub-textSecondary ${TOPBAR_GLASS_CAPSULE}`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              wsStatus === "connected"
                ? "bg-hub-ok"
                : wsStatus === "reconnecting" || wsStatus === "connecting"
                  ? "bg-hub-warn animate-pulse"
                  : "bg-hub-err"
            }`}
          />
          <span className="hidden sm:inline">
            {wsStatus === "connected"
              ? "Онлайн"
              : wsStatus === "reconnecting" || wsStatus === "connecting"
                ? "Связь..."
                : "Офлайн"}
          </span>
        </div>
      </div>
    </header>
  );
}
