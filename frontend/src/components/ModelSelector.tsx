import {
  Check,
  ChevronDown,
  ChevronRight,
  ChevronUp,
  Cpu,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type RefObject,
} from "react";
import { createPortal } from "react-dom";
import type { Contour, CostPreference, ProviderStatus } from "../types/api";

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

const COST_PREF_LABELS: Record<CostPreference, string> = {
  eco_first: "Eco",
  balanced: "Balanced",
  quality_first: "Flagship",
  local_only: "Local",
};

const COST_PREF_OPTIONS: ReadonlyArray<{
  id: CostPreference;
  label: string;
  description: string;
}> = [
  {
    id: "eco_first",
    label: "Eco",
    description: "Быстрые экономичные модели",
  },
  {
    id: "balanced",
    label: "Balanced",
    description: "Баланс скорости, цены и качества",
  },
  {
    id: "quality_first",
    label: "Flagship",
    description: "Максимум качества и рассуждений",
  },
  {
    id: "local_only",
    label: "Local",
    description: "Только локальные рантаймы",
  },
];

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
  isFree?: boolean;
  contextBadge?: string | null;
  ttftBadge?: string | null;
  sortRank: number;
}

const MAX_RENDERED_MODELS = 60;

function formatContextBadge(ctx?: number | null): string | null {
  if (!ctx || ctx <= 0) return null;
  if (ctx >= 1_000_000) {
    const millions = ctx / 1_000_000;
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M`;
  }
  return `${Math.max(1, Math.round(ctx / 1000))}K`;
}

function formatTtftBadge(ttftMs?: number | null): string | null {
  if (!ttftMs || ttftMs <= 0) return null;
  if (ttftMs >= 1000) {
    return `${(ttftMs / 1000).toFixed(1)}с`;
  }
  return `${Math.round(ttftMs)}мс`;
}

const STATUS_BADGE_CLASSES: Record<ModelOptionItem["statusTone"], string> = {
  ok: "border-emerald-700/25 bg-emerald-500/12 text-emerald-900",
  local: "border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]",
  warn: "border-amber-700/30 bg-amber-500/15 text-amber-900",
  err: "border-rose-700/25 bg-rose-500/12 text-rose-900",
  muted: "border-[#604430]/25 bg-[#EAE0D4]/85 text-[#47352A]",
};

export interface ModelSelectorProps {
  providers: ProviderStatus[];
  selectionMode: "auto" | "explicit";
  selectedProviderId: string | null;
  selectedModelId: string | null;
  costPreference: CostPreference;
  onSelectAuto: () => void;
  onChangeCostPreference: (pref: CostPreference) => void;
  onSelectModel: (providerId: string, modelId: string) => void;
  direction?: "up" | "down";
  variant?: "dock" | "light";
  anchorRef?: RefObject<HTMLElement | null>;
}

interface PopoverCoords {
  bottom?: number;
  top?: number;
  left: number;
  width: number;
  maxHeight: number;
}

interface SubmenuCoords {
  top: number;
  left: number;
  side: "right" | "left";
}

export function ModelSelector({
  providers,
  selectionMode,
  selectedProviderId,
  selectedModelId,
  costPreference,
  onSelectAuto,
  onChangeCostPreference,
  onSelectModel,
  direction = "up",
  variant = "dock",
  anchorRef,
}: ModelSelectorProps) {
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [autoSubmenuOpen, setAutoSubmenuOpen] = useState(false);
  const [popoverCoords, setPopoverCoords] = useState<PopoverCoords | null>(
    null,
  );
  const [submenuCoords, setSubmenuCoords] = useState<SubmenuCoords | null>(
    null,
  );
  const [modelSearch, setModelSearch] = useState("");
  const [onlyFreeFilter, setOnlyFreeFilter] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(0);

  const selectorContainerRef = useRef<HTMLDivElement | null>(null);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const submenuRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const optionRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const submenuCloseTimerRef = useRef<number | null>(null);

  const cancelSubmenuCloseTimer = useCallback(() => {
    if (submenuCloseTimerRef.current !== null) {
      window.clearTimeout(submenuCloseTimerRef.current);
      submenuCloseTimerRef.current = null;
    }
  }, []);

  const scheduleSubmenuClose = useCallback(() => {
    cancelSubmenuCloseTimer();
    submenuCloseTimerRef.current = window.setTimeout(() => {
      submenuCloseTimerRef.current = null;
      setAutoSubmenuOpen(false);
    }, 140);
  }, [cancelSubmenuCloseTimer]);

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
      ? `${activeProvider.display_name} · ${activeModel.display_name}`
      : selectionMode === "explicit" && selectedModelId
        ? selectedModelId
        : `Автомаршрут · ${COST_PREF_LABELS[costPreference]}`;

  const catalogStats = useMemo(() => {
    let totalModels = 0;
    let freeModels = 0;
    for (const prov of providers) {
      if (prov.id === "mock_cli") continue;
      for (const m of prov.models) {
        if (!m.enabled || !prov.enabled) continue;
        totalModels += 1;
        if (m.is_free || m.cost_tier === "local_free") {
          freeModels += 1;
        }
      }
    }
    return { totalModels, freeModels };
  }, [providers]);

  const { groupedOptions, totalMatchedModels, renderedModelsCount } =
    useMemo(() => {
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
        "auto smart triage eco balanced flagship local free".includes(q);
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
              title: "Автомаршрут",
              subtitle: `Режим: ${COST_PREF_LABELS[costPreference]} · умный подбор из ${catalogStats.totalModels} мод.`,
              statusLabel: "Авто",
              statusTone: "local",
              disabled: false,
              isSelected: selectionMode === "auto",
              sortRank: 10_000,
            },
          ],
        });
      }

      const allCandidates: ModelOptionItem[] = [];

      for (const contour of CONTOUR_ORDER) {
        const groupProviders = providers.filter((p) => p.contour === contour);
        if (groupProviders.length === 0) continue;

        const isWorkspaceOnly =
          contour === "cli_agent_bridge" || contour === "web_handoff";

        for (const prov of groupProviders) {
          for (const model of prov.models) {
            const isFree = Boolean(
              model.is_free || model.cost_tier === "local_free",
            );
            if (onlyFreeFilter && !isFree) continue;

            const nameLower = model.display_name.toLowerCase();
            const slugLower = model.model_slug.toLowerCase();
            const idLower = model.id.toLowerCase();
            const provNameLower = prov.display_name.toLowerCase();
            const originLower = (model.origin_country ?? "").toLowerCase();

            if (q) {
              const matchesQuery =
                nameLower.includes(q) ||
                slugLower.includes(q) ||
                idLower.includes(q) ||
                provNameLower.includes(q) ||
                prov.id.toLowerCase().includes(q) ||
                originLower === q ||
                (q === "free" && isFree);
              if (!matchesQuery) continue;
            }

            const needsKey =
              prov.contour === "direct_api" &&
              prov.id !== "mock" &&
              !prov.has_secret &&
              !prov.is_custom;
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

            const isSelected =
              selectionMode === "explicit" && selectedModelId === model.id;

            let rank = 0;
            if (isSelected) rank += 5000;
            if (!isDisabled && !needsKey && prov.circuit_state !== "OPEN") {
              rank += 800;
            } else if (!isDisabled && prov.circuit_state !== "OPEN") {
              rank += 250;
            } else if (!isDisabled) {
              rank += 120;
            }
            if (q) {
              if (slugLower.startsWith(q) || nameLower.startsWith(q)) {
                rank += 400;
              } else if (nameLower.includes(q) || slugLower.includes(q)) {
                rank += 200;
              }
            }
            if (isFree) rank += 90;
            rank += (model.quality_rank ?? 50) * 1.2;
            rank += (model.health_score ?? 1) * 40;
            if (model.avg_ttft_ms && model.avg_ttft_ms > 0) {
              rank += Math.max(0, 25 - model.avg_ttft_ms / 200);
            }
            if (prov.id === "mock") rank -= 300;

            allCandidates.push({
              key: model.id,
              groupKey: contour,
              groupLabel: CONTOUR_LABELS[contour],
              providerId: prov.id,
              modelId: model.id,
              title: model.display_name,
              subtitle: model.origin_country
                ? `${prov.display_name} · ${model.origin_country}`
                : prov.display_name,
              statusLabel,
              statusTone,
              disabled: isDisabled,
              isSelected,
              isFree,
              contextBadge: formatContextBadge(model.context_window),
              ttftBadge: formatTtftBadge(model.avg_ttft_ms),
              sortRank: rank,
            });
          }
        }
      }

      allCandidates.sort((a, b) => b.sortRank - a.sortRank);
      const capped = allCandidates.slice(0, MAX_RENDERED_MODELS);

      for (const contour of CONTOUR_ORDER) {
        const items = capped.filter((it) => it.groupKey === contour);
        if (items.length > 0) {
          groups.push({
            key: contour,
            label: CONTOUR_LABELS[contour],
            items,
          });
        }
      }

      return {
        groupedOptions: groups,
        totalMatchedModels: allCandidates.length,
        renderedModelsCount: capped.length,
      };
    }, [
      catalogStats.totalModels,
      costPreference,
      modelSearch,
      onlyFreeFilter,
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

  const updatePlacement = useCallback(() => {
    const triggerEl = triggerRef.current;
    if (!triggerEl) return;
    const triggerRect = triggerEl.getBoundingClientRect();
    const anchorRect = anchorRef?.current?.getBoundingClientRect() ?? triggerRect;
    const width = Math.min(418, Math.max(260, window.innerWidth - 16));
    const maxAllowedLeft = Math.max(8, window.innerWidth - width - 8);
    const left = Math.min(Math.max(8, triggerRect.left), maxAllowedLeft);

    if (direction === "up") {
      const bottom = Math.max(12, Math.round(window.innerHeight - anchorRect.top + 10));
      const maxHeight = Math.max(180, Math.floor(anchorRect.top - 22));
      setPopoverCoords({ bottom, left: Math.round(left), width, maxHeight });
    } else {
      const top = Math.max(8, Math.round(anchorRect.bottom + 8));
      const maxHeight = Math.max(180, Math.floor(window.innerHeight - top - 16));
      setPopoverCoords({ top, left: Math.round(left), width, maxHeight });
    }
  }, [anchorRef, direction]);

  const updateSubmenuPlacement = useCallback(() => {
    const popoverEl = popoverRef.current;
    if (!popoverEl) return;
    const popRect = popoverEl.getBoundingClientRect();
    const spaceRight = window.innerWidth - popRect.right;
    const side: "right" | "left" = spaceRight >= 240 ? "right" : "left";
    const subWidth = 228;
    const left =
      side === "right"
        ? Math.min(window.innerWidth - subWidth - 8, popRect.right + 8)
        : Math.max(8, popRect.left - subWidth - 8);

    const autoBtn = optionRefs.current.__auto__;
    const desiredTop = autoBtn
      ? autoBtn.getBoundingClientRect().top - 4
      : popRect.top + 48;
    const top = Math.min(
      Math.max(8, Math.round(desiredTop)),
      Math.max(8, window.innerHeight - 232),
    );
    setSubmenuCoords({ top, left: Math.round(left), side });
  }, []);

  useLayoutEffect(() => {
    if (!modelMenuOpen) return;
    updatePlacement();
    if (autoSubmenuOpen) {
      updateSubmenuPlacement();
    }
  }, [
    autoSubmenuOpen,
    groupedOptions.length,
    modelMenuOpen,
    updatePlacement,
    updateSubmenuPlacement,
  ]);

  const closeMenu = useCallback(
    (restoreFocus = false) => {
      cancelSubmenuCloseTimer();
      setAutoSubmenuOpen(false);
      setModelMenuOpen(false);
      setModelSearch("");
      if (restoreFocus) {
        window.requestAnimationFrame(() => {
          triggerRef.current?.focus();
        });
      }
    },
    [cancelSubmenuCloseTimer],
  );

  const selectOption = useCallback(
    (item: ModelOptionItem) => {
      if (item.disabled) return;
      if (item.key === "__auto__" || !item.providerId || !item.modelId) {
        onSelectAuto();
        setAutoSubmenuOpen(true);
        return;
      }
      onSelectModel(item.providerId, item.modelId);
      closeMenu(true);
    },
    [closeMenu, onSelectAuto, onSelectModel],
  );

  const selectCostTier = useCallback(
    (pref: CostPreference) => {
      onChangeCostPreference(pref);
      onSelectAuto();
      closeMenu(true);
    },
    [closeMenu, onChangeCostPreference, onSelectAuto],
  );

  const openMenu = useCallback(() => {
    const currentIdx = navigableOptions.findIndex((item) => item.isSelected);
    setHighlightedIndex(currentIdx >= 0 ? currentIdx : 0);
    setModelSearch("");
    updatePlacement();
    setModelMenuOpen(true);
    setAutoSubmenuOpen(selectionMode === "auto");
    window.requestAnimationFrame(() => {
      searchInputRef.current?.focus();
    });
  }, [navigableOptions, selectionMode, updatePlacement]);

  useEffect(() => {
    if (!modelMenuOpen) return;

    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        selectorContainerRef.current?.contains(target) ||
        popoverRef.current?.contains(target) ||
        submenuRef.current?.contains(target)
      ) {
        return;
      }
      closeMenu(false);
    };

    const handleGlobalKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        closeMenu(true);
      }
    };

    const handleViewportChange = () => {
      updatePlacement();
      if (autoSubmenuOpen) {
        updateSubmenuPlacement();
      }
    };

    document.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("keydown", handleGlobalKeyDown);
    window.addEventListener("resize", handleViewportChange, { passive: true });
    window.addEventListener("scroll", handleViewportChange, {
      capture: true,
      passive: true,
    });
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("keydown", handleGlobalKeyDown);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, {
        capture: true,
      });
    };
  }, [
    autoSubmenuOpen,
    closeMenu,
    modelMenuOpen,
    updatePlacement,
    updateSubmenuPlacement,
  ]);

  useEffect(() => {
    return () => cancelSubmenuCloseTimer();
  }, [cancelSubmenuCloseTimer]);

  useEffect(() => {
    if (!modelMenuOpen || !activeOptionKey) return;
    const targetEl = optionRefs.current[activeOptionKey];
    targetEl?.scrollIntoView({ block: "nearest" });
  }, [activeOptionKey, modelMenuOpen]);

  const handleMenuKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (!modelMenuOpen) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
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
    if (e.key === "ArrowRight" && activeOptionKey === "__auto__") {
      cancelSubmenuCloseTimer();
      setAutoSubmenuOpen(true);
      return;
    }
    if (e.key === "ArrowLeft" && autoSubmenuOpen) {
      setAutoSubmenuOpen(false);
      return;
    }
    if (e.key === "Enter") {
      const target =
        safeHighlightedIndex >= 0
          ? navigableOptions[safeHighlightedIndex]
          : undefined;
      if (target) {
        e.preventDefault();
        if (target.key === "__auto__") {
          onSelectAuto();
          closeMenu(true);
        } else {
          selectOption(target);
        }
      }
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      closeMenu(true);
    }
  };

  const ChevronIcon = direction === "up" ? ChevronUp : ChevronDown;
  const hasAutoRow = groupedOptions.some((g) => g.key === "auto");

  return (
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
        className={
          variant === "dock"
            ? `tactile-btn inline-flex max-w-[260px] items-center justify-between gap-1.5 rounded-xl border px-2.5 py-1 text-[11px] font-medium text-[#FFFAF4] transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#E5A379]/55 ${
                modelMenuOpen
                  ? "border-[#E5A379]/75 bg-white/[0.16]"
                  : "border-[#C4764E]/40 bg-white/[0.08] hover:border-[#D9956E]/65 hover:bg-white/[0.13]"
              }`
            : `tactile-btn topbar-glass-pill lg-glass inline-flex min-w-[205px] max-w-[290px] items-center justify-between gap-2 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35 ${
                modelMenuOpen ? "border-[#9E522A]/60" : ""
              }`
        }
      >
        <span className="flex min-w-0 items-center gap-1.5">
          {selectionMode === "auto" ? (
            <Sparkles
              className={`h-3.5 w-3.5 shrink-0 ${
                variant === "dock" ? "text-[#E4A176]" : "text-[#7C3B1A]"
              }`}
            />
          ) : (
            <Cpu
              className={`h-3.5 w-3.5 shrink-0 ${
                variant === "dock" ? "text-[#E4A176]" : "text-[#7C3B1A]"
              }`}
            />
          )}
          <span className="truncate">{triggerLabel}</span>
        </span>
        <ChevronIcon
          className={`h-3.5 w-3.5 shrink-0 transition-transform duration-150 ${
            variant === "dock" ? "text-[#EFE4D8]/80" : "text-hub-textSecondary"
          } ${modelMenuOpen ? "rotate-180" : ""}`}
        />
      </button>

      {modelMenuOpen &&
        popoverCoords &&
        createPortal(
          <>
            <div
              ref={popoverRef}
              onKeyDown={handleMenuKeyDown}
              onMouseLeave={scheduleSubmenuClose}
              style={{
                position: "fixed",
                bottom: popoverCoords.bottom,
                top: popoverCoords.top,
                left: popoverCoords.left,
                width: popoverCoords.width,
                maxHeight: popoverCoords.maxHeight,
              }}
              className="glass-model-popover z-[80] flex flex-col rounded-[22px] p-2.5 text-hub-text"
            >
              {/* Quick Search Bar + Free Filter Chip */}
              <div className="mb-2 shrink-0 space-y-1.5">
                <div className="flex items-center gap-2 rounded-xl border border-[#604430]/25 bg-white/85 px-2.5 py-1.5 shadow-[inset_0_1px_2px_rgba(46,28,16,0.06)] focus-within:border-[#9E522A]/65 focus-within:bg-white">
                  <Search className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
                  <input
                    ref={searchInputRef}
                    type="text"
                    value={modelSearch}
                    onChange={(e) => {
                      setModelSearch(e.target.value);
                      setHighlightedIndex(0);
                    }}
                    placeholder="Поиск по 500+ моделям и провайдерам…"
                    aria-label="Поиск модели или провайдера"
                    className="w-full bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                  />
                  {modelSearch && (
                    <button
                      type="button"
                      onClick={() => setModelSearch("")}
                      aria-label="Очистить поиск моделей"
                      className="rounded-full p-0.5 text-hub-textMuted hover:bg-[#604430]/10 hover:text-hub-text"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>

                <div className="flex items-center justify-between gap-2 px-0.5">
                  <button
                    type="button"
                    aria-pressed={onlyFreeFilter}
                    onClick={() => {
                      setOnlyFreeFilter((prev) => !prev);
                      setHighlightedIndex(0);
                    }}
                    className={`tactile-btn inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold transition ${
                      onlyFreeFilter
                        ? "border-emerald-700/40 bg-emerald-500/18 text-emerald-900"
                        : "border-[#604430]/25 bg-white/70 text-hub-textSecondary hover:bg-white"
                    }`}
                  >
                    <span>Только бесплатные</span>
                    <span className="tabular-nums rounded-full bg-black/[0.06] px-1.5 py-0.2 font-mono text-[9px]">
                      {catalogStats.freeModels}
                    </span>
                  </button>

                  <span className="tabular-nums text-[10px] text-hub-textMuted">
                    {totalMatchedModels > renderedModelsCount
                      ? `${renderedModelsCount} из ${totalMatchedModels}`
                      : `${totalMatchedModels} мод.`}
                  </span>
                </div>
              </div>

              <div
                id="model-selector-listbox"
                role="listbox"
                aria-label="Список провайдеров и моделей"
                className="min-h-0 max-h-72 flex-1 space-y-2.5 overflow-y-auto pr-0.5"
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
                          const isAutoRow = item.key === "__auto__";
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
                              aria-haspopup={isAutoRow ? "menu" : undefined}
                              aria-expanded={isAutoRow ? autoSubmenuOpen : undefined}
                              disabled={item.disabled}
                              onMouseEnter={() => {
                                if (!item.disabled) {
                                  const idx = navigableOptions.findIndex(
                                    (opt) => opt.key === item.key,
                                  );
                                  if (idx >= 0) setHighlightedIndex(idx);
                                }
                                if (isAutoRow) {
                                  cancelSubmenuCloseTimer();
                                  setAutoSubmenuOpen(true);
                                } else {
                                  scheduleSubmenuClose();
                                }
                              }}
                              onClick={() => selectOption(item)}
                              className={`flex w-full items-center justify-between gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs transition focus-visible:outline-none ${
                                item.disabled
                                  ? "cursor-not-allowed opacity-50"
                                  : item.isSelected ||
                                      (isAutoRow && autoSubmenuOpen)
                                    ? "border border-[#9E522A]/40 bg-[rgba(158,82,42,0.16)] text-hub-text"
                                    : isHighlighted
                                      ? "bg-white/85 text-hub-text ring-1 ring-[#9E522A]/35"
                                      : "text-hub-text hover:bg-white/75"
                              }`}
                            >
                              <div className="min-w-0 flex-1">
                                <div className="flex items-center gap-1.5">
                                  <span className="truncate font-medium text-hub-text">
                                    {item.title}
                                  </span>
                                  {item.isFree && (
                                    <span className="shrink-0 rounded-full border border-emerald-700/30 bg-emerald-500/15 px-1.5 py-0.2 font-mono text-[9px] font-bold uppercase tracking-wide text-emerald-900">
                                      FREE
                                    </span>
                                  )}
                                </div>
                                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-hub-textMuted">
                                  <span className="truncate">
                                    {item.subtitle}
                                  </span>
                                  {item.contextBadge && (
                                    <span className="tabular-nums shrink-0 rounded border border-[#604430]/20 bg-white/65 px-1 py-0.2 font-mono text-[9px] font-medium text-hub-textSecondary">
                                      {item.contextBadge}
                                    </span>
                                  )}
                                  {item.ttftBadge && (
                                    <span
                                      title="Среднее время первого токена (TTFT)"
                                      className="tabular-nums shrink-0 rounded border border-[#9E522A]/25 bg-[rgba(158,82,42,0.10)] px-1 py-0.2 font-mono text-[9px] font-medium text-[#7C3B1A]"
                                    >
                                      TTFT {item.ttftBadge}
                                    </span>
                                  )}
                                </div>
                              </div>

                              <div className="flex shrink-0 items-center gap-1.5">
                                <span
                                  className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${STATUS_BADGE_CLASSES[item.statusTone]}`}
                                >
                                  {item.statusLabel}
                                </span>
                                {item.isSelected && (
                                  <Check className="h-3.5 w-3.5 text-[#7C3B1A]" />
                                )}
                                {isAutoRow && (
                                  <ChevronRight className="h-3.5 w-3.5 text-[#7C3B1A]" />
                                )}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))
                )}
                {totalMatchedModels > renderedModelsCount && (
                  <div className="rounded-xl border border-[#604430]/15 bg-white/55 px-2.5 py-1.5 text-center text-[10px] text-hub-textMuted">
                    Показано {renderedModelsCount} лучших из{" "}
                    {totalMatchedModels} моделей — уточните поиск для остальных
                  </div>
                )}
              </div>
            </div>

            {/* Cascading Submenu: Автомаршрут -> Режим маршрутизации */}
            {autoSubmenuOpen && hasAutoRow && submenuCoords && (
              <div
                ref={submenuRef}
                role="menu"
                aria-label="Режим маршрутизации"
                onMouseEnter={cancelSubmenuCloseTimer}
                onMouseLeave={scheduleSubmenuClose}
                style={{
                  position: "fixed",
                  top: submenuCoords.top,
                  left: submenuCoords.left,
                }}
                data-side={submenuCoords.side}
                className="glass-model-popover submenu-reveal z-[85] w-[228px] rounded-[20px] p-2 text-hub-text"
              >
                <div className="mb-1.5 border-b border-[#604430]/15 px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-hub-textMuted">
                  Режим маршрутизации
                </div>
                <div className="space-y-1">
                  {COST_PREF_OPTIONS.map((pref) => {
                    const isActiveTier =
                      selectionMode === "auto" && costPreference === pref.id;
                    return (
                      <button
                        key={pref.id}
                        type="button"
                        role="menuitemradio"
                        aria-checked={isActiveTier}
                        onClick={() => selectCostTier(pref.id)}
                        className={`flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-left text-xs transition ${
                          isActiveTier
                            ? "border border-[#9E522A]/40 bg-[rgba(158,82,42,0.16)] text-hub-text"
                            : "text-hub-text hover:bg-white/80"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-medium text-hub-text">
                            {pref.label}
                          </div>
                          <div className="truncate text-[10px] text-hub-textMuted">
                            {pref.description}
                          </div>
                        </div>
                        {isActiveTier && (
                          <Check className="h-3.5 w-3.5 shrink-0 text-[#7C3B1A]" />
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </>,
          document.body,
        )}
    </div>
  );
}
