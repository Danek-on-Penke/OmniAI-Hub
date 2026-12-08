import {
  Activity,
  AudioLines,
  Code2,
  Image as ImageIcon,
  PanelRightClose,
  X,
} from "lucide-react";
import { useMemo } from "react";
import type { HubApiClient } from "../api/client";
import {
  useHubStore,
  type MemoryTab,
  type WorkspaceMode,
} from "../store/useHubStore";
import type { OrchestratorRun, Project } from "../types/api";
import { AudioWorkbenchPanel } from "./workbench/AudioWorkbenchPanel";
import { CodeWorkbenchPanel } from "./workbench/CodeWorkbenchPanel";
import {
  MediaWorkbenchPanel,
  type MediaStudioKind,
} from "./workbench/MediaWorkbenchPanel";

export interface ChatWorkbenchProps {
  isOpen?: boolean;
  mode: Exclude<WorkspaceMode, "chat">;
  apiClient: HubApiClient | null;
  projects: Project[];
  activeProject: Project | null;
  onSelectProject?: (projectId: string) => void;
  isActivatingProject?: boolean;
  orchestratorRuns: OrchestratorRun[];
  conversationId: string | null;
  mediaType: MediaStudioKind;
  mediaAspectRatio: string;
  mediaStyle: string;
  audioModeLabel: string;
  audioLanguage: string;
  audioTempoOrDuration: string;
  mockEnabled?: boolean;
  onInsertTranscriptToChat?: (text: string) => void;
  onAttachFileChip: (relPath: string) => void;
  onNavigateToMemory?: (tab: MemoryTab, target?: string) => void;
  onNavigateToOrchestrator?: () => void;
  onCollapse: () => void;
  onCloseToChat: () => void;
}

const ACTIVE_RUN_STATUSES = new Set([
  "PLANNING",
  "AWAITING_PLAN_APPROVAL",
  "CONTRACT_FREEZING",
  "EXECUTING",
  "VERIFYING",
  "AWAITING_MERGE_APPROVAL",
  "MERGING",
]);

const MODE_META: Record<
  Exclude<WorkspaceMode, "chat">,
  { title: string; icon: typeof Code2 }
> = {
  code: { title: "Код (IDE)", icon: Code2 },
  media: { title: "Медиа-студия", icon: ImageIcon },
  audio: { title: "Аудио-студия", icon: AudioLines },
};

export function ChatWorkbench({
  isOpen = true,
  mode,
  apiClient,
  projects,
  activeProject,
  onSelectProject,
  isActivatingProject = false,
  orchestratorRuns,
  conversationId,
  mediaType,
  mediaAspectRatio,
  mediaStyle,
  audioModeLabel,
  audioLanguage,
  audioTempoOrDuration,
  mockEnabled = false,
  onInsertTranscriptToChat,
  onAttachFileChip,
  onNavigateToMemory,
  onNavigateToOrchestrator,
  onCollapse,
  onCloseToChat,
}: ChatWorkbenchProps) {
  const orchestratorRunEvents = useHubStore((s) => s.orchestratorRunEvents);
  const pipelineStageUpdates = useHubStore((s) => s.pipelineStageUpdates);

  const backgroundSummary = useMemo(() => {
    const activeOrchCount = orchestratorRuns.filter((run) => {
      const status = orchestratorRunEvents[run.id]?.status ?? run.status;
      return ACTIVE_RUN_STATUSES.has(status);
    }).length;
    const activePipelineCount = Object.values(pipelineStageUpdates).filter(
      (u) => u.status === "RUNNING" || u.status === "PENDING",
    ).length;
    const total = activeOrchCount + activePipelineCount;
    return { total, activeOrchCount, activePipelineCount };
  }, [orchestratorRunEvents, orchestratorRuns, pipelineStageUpdates]);

  const meta = MODE_META[mode];
  const ModeIcon = meta.icon;

  return (
    <aside
      aria-label={`Панель среды: ${meta.title}`}
      className="flex h-full min-h-0 flex-col bg-[rgba(248,243,237,0.42)]"
    >
      {/* Workbench Header */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[#604430]/20 px-3.5 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg border border-[#9E522A]/35 bg-[rgba(158,82,42,0.14)] text-[#7C3B1A]">
            <ModeIcon className="h-3.5 w-3.5" />
          </span>
          <span className="truncate text-xs font-semibold text-hub-text">
            {meta.title}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {backgroundSummary.total > 0 && (
            <button
              type="button"
              onClick={onNavigateToOrchestrator}
              title={`Активные фоновые задачи: оркестратор (${backgroundSummary.activeOrchCount}), пайплайны (${backgroundSummary.activePipelineCount})`}
              className="tabular-nums inline-flex items-center gap-1 rounded-full border border-[#9E522A]/40 bg-[rgba(158,82,42,0.16)] px-2 py-0.5 text-[10px] font-semibold text-[#7C3B1A] hover:bg-[rgba(158,82,42,0.24)]"
            >
              <Activity className="h-3 w-3 animate-pulse" />
              <span>Фон: {backgroundSummary.total}</span>
            </button>
          )}

          <button
            type="button"
            onClick={onCollapse}
            title="Свернуть верстак"
            aria-label="Свернуть верстак"
            className="tactile-btn hidden h-7 w-7 items-center justify-center rounded-lg border border-[#604430]/25 bg-white/65 text-hub-textSecondary hover:bg-white/90 hover:text-hub-text lg:inline-flex"
          >
            <PanelRightClose className="h-3.5 w-3.5" />
          </button>

          <button
            type="button"
            onClick={onCloseToChat}
            title="Вернуться в обычный режим чата"
            aria-label="Вернуться в обычный режим чата"
            className="tactile-btn inline-flex h-7 w-7 items-center justify-center rounded-lg border border-[#604430]/25 bg-white/65 text-hub-textSecondary hover:bg-white/90 hover:text-hub-text"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Specialized Panel */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {mode === "code" ? (
          <CodeWorkbenchPanel
            isOpen={isOpen}
            apiClient={apiClient}
            projects={projects}
            activeProject={activeProject}
            onSelectProject={onSelectProject}
            isActivatingProject={isActivatingProject}
            orchestratorRuns={orchestratorRuns}
            conversationId={conversationId}
            onAttachFileChip={onAttachFileChip}
            onNavigateToMemory={onNavigateToMemory}
            onNavigateToOrchestrator={onNavigateToOrchestrator}
          />
        ) : mode === "media" ? (
          <MediaWorkbenchPanel
            isOpen={isOpen}
            apiClient={apiClient}
            selectedMediaType={mediaType}
            aspectRatio={mediaAspectRatio}
            styleLabel={mediaStyle}
          />
        ) : (
          <AudioWorkbenchPanel
            isOpen={isOpen}
            apiClient={apiClient}
            audioModeLabel={audioModeLabel}
            audioLanguage={audioLanguage}
            audioTempoOrDuration={audioTempoOrDuration}
            mockEnabled={mockEnabled}
            onInsertTextToChat={onInsertTranscriptToChat}
          />
        )}
      </div>
    </aside>
  );
}
