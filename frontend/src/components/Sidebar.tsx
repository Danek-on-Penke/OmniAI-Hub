/** Left full-height Smoked Quartz glass sidebar: 5-screen nav, projects/pins/renames, compact dialogs, and 2-row settings/gateway footer. */

import {
  Activity,
  BarChart3,
  BrainCircuit,
  Check,
  ChevronRight,
  ChevronsUpDown,
  Folder,
  FolderOpen,
  Layers,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Pin,
  Plus,
  RotateCcw,
  Settings,
  ShieldAlert,
  Trash2,
  Wallet,
  Workflow,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useHubStore, type MainView } from "../store/useHubStore";
import type {
  ConversationSummary,
  LlmOpsAnalytics,
  ProviderSlidingQuotaStatus,
  ProviderStatus,
  QuotasAnalyticsResponse,
} from "../types/api";

export type OrchestratorNavIndicator = "idle" | "running" | "approval";

interface SidebarProps {
  conversations: ConversationSummary[];
  activeConversationId: string | null;
  providers: ProviderStatus[];
  analytics: LlmOpsAnalytics | undefined;
  quotasAnalytics?: QuotasAnalyticsResponse;
  activeView: MainView;
  pendingApprovalsCount: number;
  orchestratorIndicator?: OrchestratorNavIndicator;
  pipelineActiveCount?: number;
  onChangeView: (view: MainView) => void;
  onSelectConversation: (id: string) => void;
  onCreateConversation: () => void;
  onDeleteConversation: (id: string) => void;
  onResetCircuit: (providerId: string) => void;
  onOpenSettings: (tab?: "providers" | "proxies" | "extension" | "appearance" | "profile") => void;
  userInitials?: string;
  userDisplayName?: string;
  activeNodeLabel?: string;
  isTunnelNode?: boolean;
}

function formatQuotaSummary(provider: ProviderStatus): string {
  if (provider.quotas.length === 0) {
    return "Без лимита квот";
  }
  const primary = provider.quotas[0];
  if (primary.quota_mode === "unlimited_local") {
    return "Локально ∞";
  }
  if (primary.quota_mode === "heuristic_window") {
    return `${Math.round(primary.used_units)}/${Math.round(primary.limit_units)} (${primary.window_name})`;
  }
  const limit = primary.budget_limit || 0;
  const spent = primary.budget_spent || 0;
  const curSymbol = primary.budget_currency === "RUB" ? "₽" : "$";
  return limit > 0
    ? `${curSymbol}${spent.toFixed(3)} / ${curSymbol}${limit.toFixed(0)}`
    : `${curSymbol}${spent.toFixed(4)}`;
}

function healthDotClass(provider: ProviderStatus): string {
  if (!provider.enabled) return "bg-hub-textMuted/50";
  if (provider.health === "GEO_BLOCKED") return "bg-hub-err animate-pulse";
  if (provider.circuit_state === "OPEN" || provider.health === "UNAVAILABLE") {
    return "bg-hub-err";
  }
  if (provider.circuit_state === "HALF_OPEN" || provider.health === "DEGRADED") {
    return "bg-hub-warn";
  }
  return "bg-hub-ok";
}

function humanCircuitLabel(provider: ProviderStatus): string {
  if (provider.health === "GEO_BLOCKED") return "Geo-блок";
  if (provider.circuit_state === "OPEN") return "Пауза";
  if (provider.circuit_state === "HALF_OPEN") return "Проверка";
  if (!provider.enabled) return "Выкл.";
  return "Активен";
}

export function Sidebar({
  conversations,
  activeConversationId,
  providers,
  analytics,
  quotasAnalytics,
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
  userInitials = "OH",
  userDisplayName = "Профиль",
  activeNodeLabel = "Локально",
  isTunnelNode = false,
}: SidebarProps) {
  const [gatewayPopoverOpen, setGatewayPopoverOpen] = useState(false);
  const popoverContainerRef = useRef<HTMLDivElement | null>(null);

  const chatProjects = useHubStore((s) => s.chatProjects);
  const dialogOrgById = useHubStore((s) => s.dialogOrgById);
  const togglePinDialog = useHubStore((s) => s.togglePinDialog);
  const renameDialogLocal = useHubStore((s) => s.renameDialogLocal);
  const createChatProject = useHubStore((s) => s.createChatProject);
  const renameChatProject = useHubStore((s) => s.renameChatProject);
  const deleteChatProject = useHubStore((s) => s.deleteChatProject);
  const toggleChatProjectCollapsed = useHubStore(
    (s) => s.toggleChatProjectCollapsed,
  );
  const assignDialogToProject = useHubStore((s) => s.assignDialogToProject);

  const [projectsSectionOpen, setProjectsSectionOpen] = useState(true);
  const [creatingProject, setCreatingProject] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [editingProjectId, setEditingProjectId] = useState<string | null>(null);
  const [editingProjectName, setEditingProjectName] = useState("");

  const [editingDialogId, setEditingDialogId] = useState<string | null>(null);
  const [editingDialogTitle, setEditingDialogTitle] = useState("");
  const [openMenuDialogId, setOpenMenuDialogId] = useState<string | null>(null);

  const actionMenuContainerRef = useRef<HTMLLIElement | null>(null);
  const newProjectInputRef = useRef<HTMLInputElement | null>(null);
  const cancelInlineEditRef = useRef(false);

  useEffect(() => {
    if (!gatewayPopoverOpen && !openMenuDialogId) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setGatewayPopoverOpen(false);
        setOpenMenuDialogId(null);
      }
    };
    const handleClickOutside = (e: MouseEvent) => {
      if (
        gatewayPopoverOpen &&
        popoverContainerRef.current &&
        !popoverContainerRef.current.contains(e.target as Node)
      ) {
        setGatewayPopoverOpen(false);
      }
      if (
        openMenuDialogId &&
        actionMenuContainerRef.current &&
        !actionMenuContainerRef.current.contains(e.target as Node)
      ) {
        setOpenMenuDialogId(null);
      }
    };
    window.addEventListener("keydown", handleKey);
    window.addEventListener("mousedown", handleClickOutside);
    return () => {
      window.removeEventListener("keydown", handleKey);
      window.removeEventListener("mousedown", handleClickOutside);
    };
  }, [gatewayPopoverOpen, openMenuDialogId]);

  useEffect(() => {
    if (creatingProject) {
      window.requestAnimationFrame(() => newProjectInputRef.current?.focus());
    }
  }, [creatingProject]);

  useEffect(() => {
    if (!openMenuDialogId) return;
    window.requestAnimationFrame(() => {
      actionMenuContainerRef.current?.scrollIntoView({ block: "nearest" });
    });
  }, [openMenuDialogId]);

  const projectIdSet = useMemo(
    () => new Set(chatProjects.map((p) => p.id)),
    [chatProjects],
  );

  const { projectDialogsMap, looseDialogs } = useMemo(() => {
    const byProject = new Map<string, ConversationSummary[]>();
    for (const proj of chatProjects) {
      byProject.set(proj.id, []);
    }
    const unassigned: ConversationSummary[] = [];
    for (const conv of conversations) {
      const assignedId = dialogOrgById[conv.id]?.projectId;
      if (assignedId && projectIdSet.has(assignedId)) {
        byProject.get(assignedId)!.push(conv);
      } else {
        unassigned.push(conv);
      }
    }

    const sortPinnedFirst = (list: ConversationSummary[]) =>
      [...list].sort((a, b) => {
        const aPinned = dialogOrgById[a.id]?.pinned ? 0 : 1;
        const bPinned = dialogOrgById[b.id]?.pinned ? 0 : 1;
        return aPinned - bPinned;
      });

    for (const [key, list] of byProject.entries()) {
      byProject.set(key, sortPinnedFirst(list));
    }

    return {
      projectDialogsMap: byProject,
      looseDialogs: sortPinnedFirst(unassigned),
    };
  }, [chatProjects, conversations, dialogOrgById, projectIdSet]);

  const handleCreateProjectSubmit = () => {
    if (cancelInlineEditRef.current) {
      cancelInlineEditRef.current = false;
      return;
    }
    const trimmed = newProjectName.trim();
    if (trimmed) {
      createChatProject(trimmed);
      setProjectsSectionOpen(true);
    }
    setNewProjectName("");
    setCreatingProject(false);
  };

  const handleRenameProjectSubmit = (projId: string) => {
    if (cancelInlineEditRef.current) {
      cancelInlineEditRef.current = false;
      return;
    }
    const trimmed = editingProjectName.trim();
    if (trimmed) {
      renameChatProject(projId, trimmed);
    }
    setEditingProjectId(null);
    setEditingProjectName("");
  };

  const handleRenameDialogSubmit = (dialogId: string) => {
    if (cancelInlineEditRef.current) {
      cancelInlineEditRef.current = false;
      return;
    }
    renameDialogLocal(dialogId, editingDialogTitle);
    setEditingDialogId(null);
    setEditingDialogTitle("");
  };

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
      const aAlert =
        a.circuit_state !== "CLOSED" || a.health === "GEO_BLOCKED" ? 0 : 1;
      const bAlert =
        b.circuit_state !== "CLOSED" || b.health === "GEO_BLOCKED" ? 0 : 1;
      if (aAlert !== bAlert) return aAlert - bAlert;
      if (a.id === "mock") return -1;
      if (b.id === "mock") return 1;
      return a.display_name.localeCompare(b.display_name);
    });

  const issueProviders = providers.filter(
    (p) =>
      p.enabled &&
      (p.circuit_state !== "CLOSED" ||
        p.health === "GEO_BLOCKED" ||
        p.health === "UNAVAILABLE"),
  );
  const activeProvidersCount = providers.filter(
    (p) =>
      p.enabled &&
      p.circuit_state === "CLOSED" &&
      p.health !== "GEO_BLOCKED",
  ).length;

  const navItems: {
    id: MainView;
    label: string;
    icon: typeof MessageSquare;
    badge?: number;
    dotTone?: "warn" | "info" | "ok";
    dotTitle?: string;
  }[] = [
    { id: "chat", label: "Чат", icon: MessageSquare },
    {
      id: "memory",
      label: "Память и скиллы",
      icon: BrainCircuit,
      badge: pendingApprovalsCount > 0 ? pendingApprovalsCount : undefined,
    },
    {
      id: "orchestrator",
      label: "Оркестратор",
      icon: Workflow,
      dotTone:
        orchestratorIndicator === "approval"
          ? "warn"
          : orchestratorIndicator === "running"
            ? "info"
            : undefined,
      dotTitle:
        orchestratorIndicator === "approval"
          ? "Ожидает HITL-подтверждения"
          : orchestratorIndicator === "running"
            ? "Выполняется DAG-оркестрация"
            : undefined,
    },
    {
      id: "pipelines",
      label: "Пайплайны",
      icon: Layers,
      dotTone: pipelineActiveCount > 0 ? "ok" : undefined,
      dotTitle:
        pipelineActiveCount > 0
          ? `Активных пайплайнов: ${pipelineActiveCount}`
          : undefined,
    },
    { id: "analytics", label: "Аналитика и аудит", icon: BarChart3 },
  ];

  const renderDialogRow = (conv: ConversationSummary, nested = false) => {
    const meta = dialogOrgById[conv.id];
    const displayTitle = meta?.customTitle || conv.title;
    const isPinned = Boolean(meta?.pinned);
    const assignedProjectId = meta?.projectId ?? null;
    const isActive = activeView === "chat" && conv.id === activeConversationId;
    const isEditing = editingDialogId === conv.id;
    const isMenuOpen = openMenuDialogId === conv.id;

    return (
      <li
        key={conv.id}
        ref={isMenuOpen ? actionMenuContainerRef : undefined}
        className={`group relative rounded-xl transition ${
          isMenuOpen ? "z-30" : ""
        } ${
          isActive
            ? "bg-white/[0.12] ring-1 ring-[#D9956E]/45"
            : "hover:bg-white/[0.07]"
        }`}
      >
        <div
          className={`flex items-center justify-between gap-1.5 rounded-xl py-1.5 ${
            nested ? "pl-2 pr-1.5" : "px-2.5"
          }`}
        >
          {isEditing ? (
            <input
              type="text"
              value={editingDialogTitle}
              autoFocus
              onChange={(e) => setEditingDialogTitle(e.target.value)}
              onClick={(e) => e.stopPropagation()}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleRenameDialogSubmit(conv.id);
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  e.stopPropagation();
                  cancelInlineEditRef.current = true;
                  setEditingDialogId(null);
                  setEditingDialogTitle("");
                }
              }}
              onBlur={() => handleRenameDialogSubmit(conv.id)}
              placeholder={conv.title}
              aria-label="Новое название диалога"
              className="min-w-0 flex-1 rounded-lg border border-[#D9956E]/55 bg-black/25 px-2 py-0.5 text-xs text-[#FBF6F0] outline-none placeholder:text-[var(--sidebar-muted)]"
            />
          ) : (
            <button
              type="button"
              onClick={() => {
                onChangeView("chat");
                onSelectConversation(conv.id);
              }}
              onDoubleClick={(e) => {
                e.preventDefault();
                cancelInlineEditRef.current = false;
                setOpenMenuDialogId(null);
                setEditingDialogId(conv.id);
                setEditingDialogTitle(displayTitle);
              }}
              title={`${displayTitle} (двойной клик — переименовать)`}
              className="flex min-w-0 flex-1 items-center gap-2 text-left text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
            >
              {isPinned ? (
                <Pin
                  className="h-3.5 w-3.5 shrink-0 text-[#D9956E]"
                  strokeWidth={2}
                />
              ) : (
                <MessageSquare
                  className="h-3.5 w-3.5 shrink-0 text-[var(--sidebar-muted)]"
                  strokeWidth={1.75}
                />
              )}
              <span
                className={`truncate font-medium ${
                  isActive
                    ? "text-[#FBF6F0]"
                    : "text-[var(--sidebar-secondary)] group-hover:text-[#FBF6F0]"
                }`}
              >
                {displayTitle}
              </span>
            </button>
          )}

          {!isEditing && (
            <button
              type="button"
              aria-label={`Действия для ${displayTitle}`}
              aria-expanded={isMenuOpen}
              onClick={(e) => {
                e.stopPropagation();
                setOpenMenuDialogId((prev) =>
                  prev === conv.id ? null : conv.id,
                );
              }}
              className={`shrink-0 rounded-lg p-1 text-[var(--sidebar-muted)] transition hover:bg-white/10 hover:text-[#FBF6F0] focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 ${
                isMenuOpen
                  ? "opacity-100 bg-white/10 text-[#FBF6F0]"
                  : "opacity-0 group-hover:opacity-100"
              }`}
            >
              <MoreHorizontal className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {isMenuOpen && (
          <div
            role="menu"
            aria-label={`Меню диалога ${displayTitle}`}
            className="glass-island-strong absolute right-1 top-full z-40 mt-1 w-48 rounded-xl p-1.5 text-xs text-hub-text [text-shadow:none]"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                togglePinDialog(conv.id);
                setOpenMenuDialogId(null);
              }}
              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left transition hover:bg-hub-elevated/80"
            >
              <Pin className="h-3.5 w-3.5 text-[#8C4A28]" />
              <span>{isPinned ? "Открепить" : "Закрепить"}</span>
            </button>

            <button
              type="button"
              role="menuitem"
              onClick={() => {
                cancelInlineEditRef.current = false;
                setOpenMenuDialogId(null);
                setEditingDialogId(conv.id);
                setEditingDialogTitle(displayTitle);
              }}
              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left transition hover:bg-hub-elevated/80"
            >
              <Pencil className="h-3.5 w-3.5 text-hub-textSecondary" />
              <span>Переименовать</span>
            </button>

            <div className="my-1 border-t border-hub-border/70 pt-1">
              <div className="px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-hub-textMuted">
                В проект
              </div>
              {chatProjects.length === 0 ? (
                <div className="px-2.5 py-1 text-[11px] text-hub-textMuted">
                  Создайте проект выше (+)
                </div>
              ) : (
                <div className="max-h-32 overflow-y-auto">
                  {assignedProjectId && (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        assignDialogToProject(conv.id, null);
                        setOpenMenuDialogId(null);
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1 text-left text-[11px] text-hub-textSecondary transition hover:bg-hub-elevated/80"
                    >
                      <span>Без проекта</span>
                    </button>
                  )}
                  {chatProjects.map((proj) => {
                    const inThis = assignedProjectId === proj.id;
                    return (
                      <button
                        key={proj.id}
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          assignDialogToProject(conv.id, proj.id);
                          setOpenMenuDialogId(null);
                        }}
                        className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1 text-left text-[11px] transition hover:bg-hub-elevated/80"
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          <Folder className="h-3 w-3 shrink-0 text-[#8C4A28]" />
                          <span className="truncate">{proj.name}</span>
                        </span>
                        {inThis && (
                          <Check className="h-3 w-3 shrink-0 text-[#8C4A28]" />
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="my-1 border-t border-hub-border/70 pt-1">
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpenMenuDialogId(null);
                  onDeleteConversation(conv.id);
                }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-hub-err transition hover:bg-hub-errBg"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Удалить диалог</span>
              </button>
            </div>
          </div>
        )}
      </li>
    );
  };

  const hasSavings = (analytics?.estimated_savings_usd ?? 0) > 0;
  const footerSummaryTitle = hasSavings
    ? `Экономия +$${analytics!.estimated_savings_usd.toFixed(4)}`
    : `Расход $${(analytics?.total_cost_usd ?? 0).toFixed(4)} · ${(
        analytics?.total_cost_rub ?? 0
      ).toFixed(2)} ₽`;
  const footerSummarySubtitle =
    issueProviders.length > 0
      ? `Сбой: ${issueProviders.length} · ${activeProvidersCount} ок`
      : `Онлайн · ${activeProvidersCount} кан.`;

  return (
    <aside className="glass-smoked lg-glass relative flex h-full w-64 shrink-0 flex-col rounded-[26px]">
      {/* Brand (clickable -> Home Overview) + Smoked Glass New Chat Pill */}
      <div className="flex shrink-0 items-center justify-between border-b border-white/10 px-4 py-3.5">
        <button
          type="button"
          onClick={() => onChangeView("home")}
          aria-current={activeView === "home" ? "page" : undefined}
          title="Главная страница OmniAI Hub"
          className={`tactile-btn -ml-1.5 flex items-center gap-2.5 rounded-xl px-1.5 py-1 text-left transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/45 ${
            activeView === "home"
              ? "bg-[rgba(184,104,62,0.22)] ring-1 ring-[#D9956E]/55"
              : "hover:bg-white/[0.06]"
          }`}
        >
          <div
            className="flex h-7 w-7 items-center justify-center rounded-full border shadow-sm"
            style={{
              background: "var(--sidebar-brand-bg, rgba(255, 255, 255, 0.08))",
              borderColor:
                activeView === "home"
                  ? "var(--sidebar-brand-border-active, rgba(224, 152, 108, 0.72))"
                  : "var(--sidebar-brand-border, rgba(217, 149, 110, 0.42))",
              boxShadow:
                "var(--sidebar-brand-shadow, inset 0 1px 0 rgba(255, 232, 218, 0.32))",
            }}
          >
            <span
              className="h-2.5 w-2.5 rounded-full"
              style={{
                background:
                  "var(--sidebar-brand-dot, linear-gradient(135deg, #D9956E 0%, #B56840 100%))",
              }}
            />
          </div>
          <span className="text-sm font-semibold tracking-tight text-[var(--sidebar-text)]">
            OmniAI Hub
          </span>
        </button>

        <button
          type="button"
          onClick={() => {
            onChangeView("chat");
            onCreateConversation();
          }}
          title="Новый диалог"
          className="sidebar-chip tactile-btn inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
        >
          <Plus className="h-3.5 w-3.5" strokeWidth={2} />
          <span>Чат</span>
        </button>
      </div>

      {/* Primary Navigation */}
      <nav
        aria-label="Основные разделы"
        className="shrink-0 border-b border-white/10 px-3 py-3"
      >
        <ul className="space-y-1.5">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeView === item.id;
            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onChangeView(item.id)}
                  aria-current={isActive ? "page" : undefined}
                  className={`tactile-btn flex w-full items-center justify-between gap-2 rounded-[14px] px-3 py-2 text-xs font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 ${
                    isActive
                      ? "glass-smoked-active"
                      : "border border-transparent text-[var(--sidebar-secondary)] hover:bg-[var(--sidebar-hover)] hover:text-[var(--sidebar-text)]"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <Icon
                      className="h-4 w-4 shrink-0"
                      strokeWidth={isActive ? 2 : 1.75}
                      style={
                        isActive
                          ? { color: "var(--nav-active-dot)" }
                          : undefined
                      }
                    />
                    <span className="truncate">{item.label}</span>
                  </span>

                  <span className="flex shrink-0 items-center gap-1.5">
                    {item.badge !== undefined && (
                      <span
                        className="tabular-nums rounded-full px-1.5 py-0.5 text-[11px] font-semibold"
                        style={{
                          backgroundColor:
                            "var(--sidebar-badge-bg, rgba(181, 104, 64, 0.25))",
                          color: "var(--sidebar-badge-fg, #EDC2A8)",
                        }}
                      >
                        {item.badge}
                      </span>
                    )}
                    {item.dotTone && (
                      <span
                        title={item.dotTitle}
                        className={`h-1.5 w-1.5 rounded-full ${
                          item.dotTone === "warn"
                            ? "bg-amber-400 animate-pulse"
                            : item.dotTone === "ok"
                              ? "bg-emerald-400 animate-pulse"
                              : "bg-[#D9956E] animate-pulse"
                        }`}
                      />
                    )}
                    {isActive && !item.dotTone && item.badge === undefined && (
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: "var(--nav-active-dot)" }}
                      />
                    )}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      {/* Full-height Scrollable Projects & Conversations */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 pb-3 pt-3">
        {/* Visual Chat Projects Section */}
        <div>
          <div className="mb-1.5 flex items-center justify-between px-2">
            <button
              type="button"
              onClick={() => setProjectsSectionOpen((prev) => !prev)}
              aria-expanded={projectsSectionOpen}
              className="flex items-center gap-1.5 text-[11px] font-medium tracking-wide text-[var(--sidebar-muted)] transition hover:text-[var(--sidebar-text)]"
            >
              <ChevronRight
                className={`h-3 w-3 transition-transform duration-[460ms] [transition-timing-function:cubic-bezier(0.16,1,0.3,1)] ${
                  projectsSectionOpen ? "rotate-90" : "rotate-0"
                }`}
              />
              <span>Проекты</span>
            </button>

            <button
              type="button"
              onClick={() => {
                cancelInlineEditRef.current = false;
                setProjectsSectionOpen(true);
                setCreatingProject((prev) => !prev);
              }}
              title="Создать папку проекта"
              aria-label="Создать проект чатов"
              className="rounded-md p-0.5 text-[var(--sidebar-muted)] transition hover:bg-white/10 hover:text-[#FBF6F0] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>

          {creatingProject && (
            <div className="mb-2 px-1">
              <input
                ref={newProjectInputRef}
                type="text"
                value={newProjectName}
                onChange={(e) => setNewProjectName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    handleCreateProjectSubmit();
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    cancelInlineEditRef.current = true;
                    setNewProjectName("");
                    setCreatingProject(false);
                  }
                }}
                onBlur={handleCreateProjectSubmit}
                placeholder="Название проекта..."
                aria-label="Название нового проекта"
                className="w-full rounded-lg border border-[#D9956E]/55 bg-black/25 px-2.5 py-1 text-xs text-[#FBF6F0] outline-none placeholder:text-[var(--sidebar-muted)]"
              />
            </div>
          )}

          {chatProjects.length > 0 && (() => {
            const hasOpenMenuInProjects = chatProjects.some((proj) =>
              (projectDialogsMap.get(proj.id) ?? []).some(
                (conv) => conv.id === openMenuDialogId,
              ),
            );
            return (
              <div
                className="glass-accordion"
                data-open={projectsSectionOpen ? "true" : "false"}
                aria-hidden={!projectsSectionOpen}
              >
                <div
                  className={`glass-accordion-inner ${
                    projectsSectionOpen && hasOpenMenuInProjects
                      ? "overflow-visible"
                      : "overflow-hidden"
                  }`}
                >
                  <ul className="space-y-1">
                    {chatProjects.map((proj) => {
                      const projDialogs = projectDialogsMap.get(proj.id) ?? [];
                      const isEditingProj = editingProjectId === proj.id;
                      const isExpanded = !proj.collapsed;
                      const hasOpenMenuHere = projDialogs.some(
                        (conv) => conv.id === openMenuDialogId,
                      );
                      return (
                        <li key={proj.id}>
                          <div className="group flex items-center justify-between gap-1 rounded-xl px-2 py-1 transition hover:bg-white/[0.06]">
                            {isEditingProj ? (
                              <input
                                type="text"
                                value={editingProjectName}
                                autoFocus
                                onChange={(e) =>
                                  setEditingProjectName(e.target.value)
                                }
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") {
                                    e.preventDefault();
                                    handleRenameProjectSubmit(proj.id);
                                  } else if (e.key === "Escape") {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    cancelInlineEditRef.current = true;
                                    setEditingProjectId(null);
                                    setEditingProjectName("");
                                  }
                                }}
                                onBlur={() => handleRenameProjectSubmit(proj.id)}
                                aria-label="Переименовать проект"
                                className="min-w-0 flex-1 rounded-lg border border-[#D9956E]/55 bg-black/25 px-2 py-0.5 text-xs text-[#FBF6F0] outline-none"
                              />
                            ) : (
                              <button
                                type="button"
                                onClick={() =>
                                  toggleChatProjectCollapsed(proj.id)
                                }
                                aria-expanded={isExpanded}
                                className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-xs text-[var(--sidebar-secondary)] transition hover:text-[#FBF6F0]"
                              >
                                <ChevronRight
                                  className={`h-3 w-3 shrink-0 text-[var(--sidebar-muted)] transition-transform duration-[460ms] [transition-timing-function:cubic-bezier(0.16,1,0.3,1)] ${
                                    isExpanded ? "rotate-90" : "rotate-0"
                                  }`}
                                />
                                {proj.collapsed ? (
                                  <Folder className="h-3.5 w-3.5 shrink-0 text-[#D9956E]" />
                                ) : (
                                  <FolderOpen className="h-3.5 w-3.5 shrink-0 text-[#D9956E]" />
                                )}
                                <span className="truncate font-medium">
                                  {proj.name}
                                </span>
                              </button>
                            )}

                            {!isEditingProj && (
                              <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
                                <button
                                  type="button"
                                  title="Переименовать проект"
                                  aria-label={`Переименовать проект ${proj.name}`}
                                  onClick={() => {
                                    cancelInlineEditRef.current = false;
                                    setEditingProjectId(proj.id);
                                    setEditingProjectName(proj.name);
                                  }}
                                  className="rounded-md p-1 text-[var(--sidebar-muted)] hover:bg-white/10 hover:text-[#FBF6F0]"
                                >
                                  <Pencil className="h-3 w-3" />
                                </button>
                                <button
                                  type="button"
                                  title="Удалить проект (чаты останутся в общем списке)"
                                  aria-label={`Удалить проект ${proj.name}`}
                                  onClick={() => deleteChatProject(proj.id)}
                                  className="rounded-md p-1 text-[var(--sidebar-muted)] hover:bg-rose-500/20 hover:text-rose-300"
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              </div>
                            )}
                          </div>

                          <div
                            className="glass-accordion"
                            data-open={isExpanded ? "true" : "false"}
                            aria-hidden={!isExpanded}
                          >
                            <div
                              className={`glass-accordion-inner ${
                                isExpanded && hasOpenMenuHere
                                  ? "overflow-visible"
                                  : "overflow-hidden"
                              }`}
                            >
                              <div className="ml-2.5 mt-0.5 border-l border-white/10 pl-2">
                                {projDialogs.length === 0 ? (
                                  <div className="px-2 py-1 text-[11px] text-[var(--sidebar-muted)]/75">
                                    Переместите чат через •••
                                  </div>
                                ) : (
                                  <ul className="space-y-0.5">
                                    {projDialogs.map((conv) =>
                                      renderDialogRow(conv, true),
                                    )}
                                  </ul>
                                )}
                              </div>
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              </div>
            );
          })()}
        </div>

        {/* Unassigned Dialogs Section (pinned first) */}
        <div>
          <div className="mb-1.5 flex items-center justify-between px-2 text-[11px] font-medium tracking-wide text-[var(--sidebar-muted)]">
            <span>Диалоги</span>
          </div>

          {conversations.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/15 px-3 py-3 text-center text-xs text-[var(--sidebar-muted)]">
              Нет диалогов. Нажмите «+ Чат».
            </div>
          ) : looseDialogs.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/15 px-3 py-2 text-center text-[11px] text-[var(--sidebar-muted)]">
              Все диалоги распределены по проектам.
            </div>
          ) : (
            <ul className="space-y-0.5">
              {looseDialogs.map((conv) => renderDialogRow(conv))}
            </ul>
          )}
        </div>
      </div>

      {/* Bottom 2-Row Footer Card (.glass-smoked-footer) */}
      <div
        ref={popoverContainerRef}
        className="glass-smoked-footer relative z-20 mx-2.5 mb-2.5 shrink-0 rounded-[18px] p-2"
      >
        {gatewayPopoverOpen && (
          <div
            role="region"
            aria-label="Состояние провайдеров шлюза"
            className="glass-island-strong absolute bottom-full left-0 right-0 z-30 mb-2.5 rounded-2xl p-3 text-hub-text [text-shadow:none]"
          >
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-hub-text">
                <Activity className="h-3.5 w-3.5 text-hub-accentText" />
                <span>Активные каналы</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setGatewayPopoverOpen(false);
                  onOpenSettings();
                }}
                className="rounded text-[11px] font-medium text-hub-accentText transition hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
              >
                Все ({providers.length}) →
              </button>
            </div>

            <div className="max-h-56 divide-y divide-hub-border/70 overflow-y-auto pr-0.5">
              {visibleProviders.length === 0 ? (
                <div className="py-3 text-center text-xs text-hub-textMuted">
                  Нет настроенных провайдеров.
                </div>
              ) : (
                visibleProviders.map((prov) => {
                  const isOpen = prov.circuit_state !== "CLOSED";
                  const isGeoBlocked = prov.health === "GEO_BLOCKED";
                  const sliding: ProviderSlidingQuotaStatus | undefined =
                    quotasAnalytics?.providers.find(
                      (q) => q.provider_id === prov.id,
                    );
                  const w5h = sliding?.windows.find(
                    (w) => w.window_key === "5h" && w.limit > 0,
                  );
                  const w7d = sliding?.windows.find(
                    (w) => w.window_key === "7d" && w.limit > 0,
                  );
                  const mainWin = w5h ?? w7d;
                  const remPct = mainWin?.pct_remaining;

                  return (
                    <div
                      key={prov.id}
                      className="flex items-center justify-between gap-2 py-2 first:pt-0.5 last:pb-0.5"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`h-2 w-2 shrink-0 rounded-full ${healthDotClass(prov)}`}
                          />
                          <span className="truncate text-xs font-medium text-hub-text">
                            {prov.display_name}
                          </span>
                        </div>
                        {mainWin &&
                        remPct !== null &&
                        remPct !== undefined ? (
                          <div className="mt-1 pl-3.5">
                            <div className="tabular-nums flex items-center justify-between gap-1 text-[10px] text-hub-textMuted">
                              <span>
                                {mainWin.window_key}: ост.{" "}
                                {Math.round(remPct)}%
                              </span>
                              <span>
                                {(mainWin.remaining ?? 0).toLocaleString(
                                  "ru-RU",
                                )}{" "}
                                tok
                              </span>
                            </div>
                            <div className="mt-0.5 h-1 w-full overflow-hidden rounded-full bg-[#DDD4CA]">
                              <div
                                className={`h-full rounded-full ${
                                  mainWin.exhausted
                                    ? "bg-rose-600"
                                    : remPct < 25
                                      ? "bg-amber-600"
                                      : "bg-gradient-to-r from-[#9E522A] to-[#D9956E]"
                                }`}
                                style={{
                                  width: `${Math.max(0, Math.min(100, remPct))}%`,
                                }}
                              />
                            </div>
                          </div>
                        ) : (
                          <div className="tabular-nums mt-0.5 truncate pl-3.5 text-[11px] text-hub-textMuted">
                            {formatQuotaSummary(prov)}
                          </div>
                        )}
                      </div>

                      <div className="flex shrink-0 items-center gap-1">
                        <span
                          className={`rounded-md px-1.5 py-0.5 text-[11px] font-medium ${
                            isGeoBlocked || isOpen
                              ? "bg-hub-errBg text-hub-err"
                              : "bg-hub-elevated text-hub-textSecondary"
                          }`}
                        >
                          {humanCircuitLabel(prov)}
                        </span>
                        {isOpen && (
                          <button
                            type="button"
                            title="Сбросить защитную паузу (Circuit Breaker)"
                            aria-label={`Сбросить паузу ${prov.display_name}`}
                            onClick={() => onResetCircuit(prov.id)}
                            className="rounded-md p-1 text-hub-warn transition hover:bg-hub-warnBg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-warn/40"
                          >
                            <RotateCcw className="h-3 w-3" />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <div className="mt-2 flex items-center justify-between gap-2 border-t border-hub-border/70 pt-2 text-[11px]">
              <span className="tabular-nums text-hub-textMuted">
                Расход: ${(analytics?.total_cost_usd ?? 0).toFixed(4)}
              </span>
              <button
                type="button"
                onClick={() => {
                  setGatewayPopoverOpen(false);
                  onChangeView("analytics");
                }}
                className="font-medium text-hub-accentText transition hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
              >
                Открыть Аналитику →
              </button>
            </div>
          </div>
        )}

        {/* Row 1: Settings + Compact Profile/Node Pill */}
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => onOpenSettings("providers")}
            className="tactile-btn flex min-w-0 items-center gap-2 rounded-xl px-2.5 py-2 text-left text-xs font-medium text-[var(--sidebar-secondary)] hover:bg-white/[0.08] hover:text-[#FBF6F0] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
          >
            <Settings className="h-4 w-4 shrink-0 text-[var(--sidebar-muted)]" />
            <span>Настройки</span>
          </button>

          <button
            type="button"
            onClick={() => onOpenSettings("profile")}
            title={`${userDisplayName} · Узел: ${activeNodeLabel}`}
            className="tactile-btn flex min-w-0 flex-1 items-center justify-end gap-1.5 rounded-xl border border-white/10 bg-white/[0.04] px-2 py-1.5 text-left transition hover:bg-white/[0.1] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
          >
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#D9956E] to-[#9E522A] text-[9px] font-bold text-[#1C100A]">
              {userInitials}
            </span>
            <span className="flex min-w-0 items-center gap-1 text-[10px] font-medium text-[#EFE4D8]">
              <span
                className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                  isTunnelNode ? "bg-sky-400" : "bg-emerald-400"
                }`}
              />
              <span className="truncate">{activeNodeLabel}</span>
            </span>
          </button>
        </div>

        <div className="my-1 border-t border-white/10" />

        {/* Row 2: Economy & Gateway Card */}
        <button
          type="button"
          onClick={() => setGatewayPopoverOpen((prev) => !prev)}
          aria-expanded={gatewayPopoverOpen}
          className="tactile-btn flex w-full items-center gap-2.5 rounded-xl px-2 py-1.5 text-left hover:bg-white/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
        >
          <span
            className={`relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full border shadow-[inset_0_1px_0_rgba(255,255,255,0.45)] ${
              issueProviders.length > 0
                ? "border-amber-300/45 bg-amber-500/20 text-amber-200"
                : "border-emerald-300/40 bg-emerald-500/20 text-emerald-200"
            }`}
          >
            {issueProviders.length > 0 ? (
              <ShieldAlert className="h-4 w-4" />
            ) : (
              <Wallet className="h-4 w-4" />
            )}
            <span
              className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-[#2a2019] ${
                issueProviders.length > 0 ? "bg-amber-400" : "bg-emerald-400"
              }`}
            />
          </span>

          <div className="min-w-0 flex-1">
            <div className="tabular-nums truncate text-xs font-semibold text-[#FBF6F0]">
              {footerSummaryTitle}
            </div>
            <div className="tabular-nums truncate text-[11px] text-[var(--sidebar-muted)]">
              {footerSummarySubtitle}
            </div>
          </div>

          <ChevronsUpDown className="h-3.5 w-3.5 shrink-0 text-[var(--sidebar-muted)]" />
        </button>
      </div>
    </aside>
  );
}
