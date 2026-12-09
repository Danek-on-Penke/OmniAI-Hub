/** Minimalist recessed glass TopBar controls inside the main workspace window. */

import { AudioLines, Code2, Globe, Image, Moon, ShieldAlert, Sun } from "lucide-react";
import type { WsConnectionStatus } from "../api/ws";
import type { WebBridgeChallengePayload } from "../types/ws";
import {
  useHubStore,
  type MemoryTab,
  type WorkspaceMode,
} from "../store/useHubStore";

interface TopBarProps {
  wsStatus: WsConnectionStatus;
  lastWsSeq: number;
  pendingApprovalsCount: number;
  webBridgeChallenge?: WebBridgeChallengePayload | null;
  onOpenWebBridgeAlert?: () => void;
  isChatView?: boolean;
  isHomeView?: boolean;
  homeGreetingLabel?: string;
  workspaceMode?: WorkspaceMode;
  workbenchCollapsed?: boolean;
  activeViewLabel?: string;
  onRestoreWorkbench?: () => void;
  onOpenMemoryTab: (tab: MemoryTab) => void;
}

const RESTORE_MODE_META: Record<
  Exclude<WorkspaceMode, "chat">,
  { label: string; title: string; icon: typeof Code2 }
> = {
  code: {
    label: "Код",
    title: "Развернуть панель «Код (IDE)»",
    icon: Code2,
  },
  media: {
    label: "Медиа",
    title: "Развернуть панель «Медиа-студия»",
    icon: Image,
  },
  audio: {
    label: "Аудио",
    title: "Развернуть панель «Аудио-студия»",
    icon: AudioLines,
  },
};

const TOPBAR_GLASS_CAPSULE = "topbar-glass-pill lg-glass";

export function TopBar({
  wsStatus,
  lastWsSeq,
  pendingApprovalsCount,
  webBridgeChallenge = null,
  onOpenWebBridgeAlert,
  isChatView = false,
  isHomeView = false,
  workspaceMode = "chat",
  workbenchCollapsed = false,
  activeViewLabel,
  homeGreetingLabel,
  onRestoreWorkbench,
  onOpenMemoryTab,
}: TopBarProps) {
  const wsLabel =
    wsStatus === "connected"
      ? "Шлюз подключён"
      : wsStatus === "reconnecting"
        ? "Переподключение…"
        : wsStatus === "connecting"
          ? "Подключение…"
          : "Шлюз офлайн";

  const restoreMeta =
    isChatView && workspaceMode !== "chat" && workbenchCollapsed
      ? RESTORE_MODE_META[workspaceMode]
      : null;

  const themeMode = useHubStore((s) => s.themeMode);
  const toggleThemeMode = useHubStore((s) => s.toggleThemeMode);
  const nextThemeTitle =
    themeMode === "dark" ? "Светлая тема" : "Тёмная тема";

  return (
    <header className="flex min-h-[32px] flex-wrap items-center justify-between gap-2.5 bg-transparent">
      {/* Left Cluster: Minimalist section label on non-chat views; greeting/date on Home; completely airy on Chat */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        {isHomeView && homeGreetingLabel ? (
          <span
            className={`inline-flex items-center rounded-xl px-3.5 py-1 text-xs font-semibold text-hub-text ${TOPBAR_GLASS_CAPSULE}`}
          >
            {homeGreetingLabel}
          </span>
        ) : !isChatView && activeViewLabel ? (
          <span
            className={`inline-flex items-center rounded-xl px-3 py-1 text-xs font-semibold text-hub-text ${TOPBAR_GLASS_CAPSULE}`}
          >
            {activeViewLabel}
          </span>
        ) : null}
      </div>

      {/* Right Utilities Cluster: Collapsed Workbench Restore Tab, HITL Badge, Gateway Status Pill */}
      <div className="flex shrink-0 items-center gap-2">
        {restoreMeta && onRestoreWorkbench && (
          <button
            type="button"
            onClick={onRestoreWorkbench}
            title={restoreMeta.title}
            className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-[#9E522A]/45 bg-[rgba(158,82,42,0.16)] px-2.5 py-1.5 text-[11px] font-semibold text-[#7C3B1A] shadow-sm hover:bg-[rgba(158,82,42,0.24)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/35"
          >
            <restoreMeta.icon className="h-3.5 w-3.5 shrink-0" />
            <span>{restoreMeta.label} ◂</span>
          </button>
        )}

        {webBridgeChallenge && onOpenWebBridgeAlert && (
          <button
            type="button"
            onClick={onOpenWebBridgeAlert}
            title={`Сайт ${webBridgeChallenge.display_name} запросил ${
              webBridgeChallenge.challenge_type === "CAPTCHA_REQUIRED"
                ? "проверку безопасности"
                : "вход"
            }`}
            className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-amber-700/45 bg-amber-500/18 px-2.5 py-1.5 text-[11px] font-semibold text-amber-900 backdrop-blur-md hover:bg-amber-500/28 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
          >
            <Globe className="h-3.5 w-3.5 shrink-0" />
            <span>
              {webBridgeChallenge.display_name}:{" "}
              {webBridgeChallenge.challenge_type === "CAPTCHA_REQUIRED"
                ? "проверка"
                : "вход"}
            </span>
          </button>
        )}

        {pendingApprovalsCount > 0 && (
          <button
            type="button"
            onClick={() => onOpenMemoryTab("mcp")}
            title="Ожидающие подтверждения HITL"
            className="tactile-btn tabular-nums inline-flex items-center gap-1 rounded-xl border border-[#9E522A]/40 bg-[rgba(158,82,42,0.16)] px-2.5 py-1.5 text-xs font-semibold text-[#7C3B1A] backdrop-blur-md hover:bg-[rgba(158,82,42,0.25)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40"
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

        <button
          type="button"
          onClick={toggleThemeMode}
          title={nextThemeTitle}
          aria-label={nextThemeTitle}
          className={`tactile-btn inline-flex h-8 w-8 items-center justify-center rounded-xl text-hub-textSecondary transition-colors hover:text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-hub-accent/40 ${TOPBAR_GLASS_CAPSULE}`}
        >
          {themeMode === "dark" ? (
            <Sun className="h-3.5 w-3.5 text-[#E69E70]" />
          ) : (
            <Moon className="h-3.5 w-3.5 text-[#8C4A28]" />
          )}
        </button>
      </div>
    </header>
  );
}
