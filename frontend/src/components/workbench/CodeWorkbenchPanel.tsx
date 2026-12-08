/** Full Smoked Quartz IDE workbench: multi-tab Monaco Editor, File Tree CRUD, xterm.js live Shell, Orchestrator Logs & Monaco DiffEditor. */

import Editor, { DiffEditor, type Monaco } from "@monaco-editor/react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  Columns2,
  Copy,
  ExternalLink,
  FileCode,
  FolderGit2,
  GitCompare,
  Loader2,
  PanelLeft,
  PanelLeftClose,
  Plus,
  Rows2,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { HubApiClient } from "../../api/client";
import {
  useHubStore,
  type MemoryTab,
  type WorkbenchCodeTab,
} from "../../store/useHubStore";
import type {
  DagTaskStatusItem,
  OrchestratorDiffFile,
  OrchestratorRun,
  Project,
} from "../../types/api";
import {
  ensureSmokedQuartzMonacoTheme,
  getMonacoTheme,
  inferMonacoLanguage,
  initLocalMonaco,
  parseUnifiedDiffByFile,
} from "../../utils/monacoSetup";
import { GlassSelect, type GlassSelectOption } from "../GlassSelect";
import { IdeFileTree } from "./IdeFileTree";
import { ProjectInteractiveTerminal } from "./ProjectInteractiveTerminal";

// Guarantee local-only Monaco bundler configuration before rendering Editor/DiffEditor.
initLocalMonaco();

export interface CodeWorkbenchPanelProps {
  isOpen?: boolean;
  apiClient: HubApiClient | null;
  projects: Project[];
  activeProject: Project | null;
  onSelectProject?: (projectId: string) => void;
  isActivatingProject?: boolean;
  orchestratorRuns: OrchestratorRun[];
  conversationId: string | null;
  onAttachFileChip: (relPath: string) => void;
  onNavigateToMemory?: (tab: MemoryTab, target?: string) => void;
  onNavigateToOrchestrator?: () => void;
}

interface OpenIdeTab {
  path: string;
  savedContent: string;
  content: string;
  sizeBytes: number;
  truncated: boolean;
  loading: boolean;
  loadError: string | null;
}

type TerminalSubTab = "shell" | "logs";

const CODE_TABS: ReadonlyArray<{
  id: WorkbenchCodeTab;
  label: string;
  icon: typeof FileCode;
}> = [
  { id: "files", label: "Файлы", icon: FileCode },
  { id: "terminal", label: "Терминал", icon: Terminal },
  { id: "diff", label: "Ревью / Diff", icon: GitCompare },
];

const ACTIVE_RUN_STATUSES = new Set([
  "PLANNING",
  "AWAITING_PLAN_APPROVAL",
  "CONTRACT_FREEZING",
  "EXECUTING",
  "VERIFYING",
  "AWAITING_MERGE_APPROVAL",
  "MERGING",
]);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} МБ`;
}

function getBaseName(relPath: string): string {
  const idx = relPath.lastIndexOf("/");
  return idx >= 0 ? relPath.slice(idx + 1) : relPath;
}

function buildMonacoTabUri(projectId: string, relPath: string): string {
  const safePath = encodeURI(relPath)
    .replace(/#/g, "%23")
    .replace(/\?/g, "%3F");
  return `omniai://${encodeURIComponent(projectId)}/${safePath}`;
}

const IMMUTABLE_CORE_PREFIXES = [
  "backend/app/core/security.py",
  "backend/app/core/guardrails.py",
  "backend/app/guardrails/",
  "backend/app/api/middleware.py",
  "backend/app/core/database.py",
  "scripts/dev.ps1",
];

const IMMUTABLE_CORE_TOKEN_RE = /(^|\/)(?:\.env(?:\.[^/]+)?|[^/]*(?:audit|auth)[^/]*)(?:\/|$)/i;

function isImmutableCoreIdePath(relPath: string): boolean {
  const norm = relPath.trim().replace(/\\/g, "/").replace(/^\/+|\/+$/g, "").toLowerCase();
  if (!norm) return false;
  for (const prefix of IMMUTABLE_CORE_PREFIXES) {
    const clean = prefix.toLowerCase().replace(/\/+$/, "");
    if (norm === clean || norm.startsWith(`${clean}/`)) {
      return true;
    }
  }
  return IMMUTABLE_CORE_TOKEN_RE.test(norm);
}

const CHANGE_TYPE_BADGE: Record<OrchestratorDiffFile["change_type"], string> = {
  A: "border-emerald-600/25 bg-emerald-500/12 text-emerald-800",
  M: "border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]",
  D: "border-rose-600/25 bg-rose-500/12 text-rose-800",
  R: "border-amber-600/25 bg-amber-500/12 text-amber-800",
  U: "border-[#C6B6A6]/45 bg-[#EAE2D8]/80 text-hub-textSecondary",
};

export function CodeWorkbenchPanel({
  isOpen = true,
  apiClient,
  projects,
  activeProject,
  onSelectProject,
  isActivatingProject = false,
  orchestratorRuns,
  conversationId,
  onAttachFileChip,
  onNavigateToMemory,
  onNavigateToOrchestrator,
}: CodeWorkbenchPanelProps) {
  const queryClient = useQueryClient();
  const codeTab = useHubStore((s) => s.codeTab);
  const setCodeTab = useHubStore((s) => s.setCodeTab);
  const activeOrchestratorRunId = useHubStore((s) => s.activeOrchestratorRunId);
  const orchestratorRunEvents = useHubStore((s) => s.orchestratorRunEvents);
  const orchestratorTaskUpdates = useHubStore(
    (s) => s.orchestratorTaskUpdates,
  );
  const orchestratorLogs = useHubStore((s) => s.orchestratorLogs);
  const orchestratorExitCodes = useHubStore((s) => s.orchestratorExitCodes);
  const hydrateTaskLogs = useHubStore((s) => s.hydrateTaskLogs);

  // --- IDE File Tree & Multi-Tab Monaco State ---
  const [fileFilter, setFileFilter] = useState("");
  const [debouncedFilter, setDebouncedFilter] = useState("");
  const [showFileTree, setShowFileTree] = useState(true);
  const [openTabs, setOpenTabs] = useState<OpenIdeTab[]>([]);
  const [activeTabPath, setActiveTabPath] = useState<string | null>(null);
  const [cursorPos, setCursorPos] = useState({ line: 1, column: 1 });
  const [isSaving, setIsSaving] = useState(false);
  const [saveNotice, setSaveNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [selfGuardWarning, setSelfGuardWarning] = useState<string | null>(null);
  const [attachedFileFeedback, setAttachedFileFeedback] = useState<
    string | null
  >(null);
  const [copiedCode, setCopiedCode] = useState(false);

  // --- Terminal Sub-Tab & Diff Viewer State ---
  const [terminalSubTab, setTerminalSubTab] = useState<TerminalSubTab>("shell");
  const [manualRunId, setManualRunId] = useState<string | null>(null);
  const [manualTaskId, setManualTaskId] = useState<string | null>(null);
  const [logFilter, setLogFilter] = useState("");
  const [diffSideBySide, setDiffSideBySide] = useState(true);
  const [selectedDiffFilePath, setSelectedDiffFilePath] = useState<
    string | null
  >(null);
  const terminalEndRef = useRef<HTMLDivElement | null>(null);
  const monacoRef = useRef<Monaco | null>(null);
  const themeVariant = useHubStore((s) => s.themeVariant);
  const themeMode = useHubStore((s) => s.themeMode);
  const monacoThemeName = getMonacoTheme(themeVariant, themeMode);

  useEffect(() => {
    monacoRef.current?.editor.setTheme(monacoThemeName);
  }, [monacoThemeName]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedFilter(fileFilter.trim());
    }, 180);
    return () => window.clearTimeout(timer);
  }, [fileFilter]);

  useEffect(() => {
    const projectPrefix = activeProject?.id
      ? `omniai://${encodeURIComponent(activeProject.id)}/`
      : null;
    if (monacoRef.current) {
      for (const model of monacoRef.current.editor.getModels()) {
        const uriStr = model.uri.toString();
        if (
          uriStr.startsWith("omniai://") &&
          (!projectPrefix || !uriStr.startsWith(projectPrefix))
        ) {
          model.dispose();
        }
      }
    }
    setOpenTabs([]);
    setActiveTabPath(null);
    setSaveNotice(null);
    setSaveError(null);
    setSelfGuardWarning(null);
  }, [activeProject?.id]);

  const filesQuery = useQuery({
    queryKey: ["workbench-files", activeProject?.id, debouncedFilter],
    queryFn: () =>
      apiClient!.listProjectFiles(
        activeProject!.id,
        debouncedFilter || undefined,
        500,
        true,
      ),
    enabled: Boolean(isOpen && apiClient && activeProject && codeTab === "files"),
    staleTime: 20_000,
    refetchOnWindowFocus: false,
  });

  const fileEntries = useMemo(() => filesQuery.data ?? [], [filesQuery.data]);

  const openFileTab = useCallback(
    async (relPath: string, forceReload = false) => {
      if (!apiClient || !activeProject) return;
      setSaveError(null);
      setSaveNotice(null);
      setActiveTabPath(relPath);

      const already = openTabs.find((t) => t.path === relPath);
      if (already && !forceReload && !already.loadError) {
        return;
      }

      setOpenTabs((prev) => {
        const exists = prev.some((t) => t.path === relPath);
        if (exists) {
          return prev.map((t) =>
            t.path === relPath
              ? { ...t, loading: true, loadError: null }
              : t,
          );
        }
        return [
          ...prev,
          {
            path: relPath,
            savedContent: "",
            content: "",
            sizeBytes: 0,
            truncated: false,
            loading: true,
            loadError: null,
          },
        ];
      });

      try {
        const res = await apiClient.readProjectFile(activeProject.id, relPath);
        setOpenTabs((prev) =>
          prev.map((t) =>
            t.path === relPath
              ? {
                  ...t,
                  savedContent: res.content,
                  content: res.content,
                  sizeBytes: res.size_bytes,
                  truncated: res.truncated,
                  loading: false,
                  loadError: null,
                }
              : t,
          ),
        );
      } catch (err) {
        const message =
          err instanceof Error ? err.message : "Не удалось прочитать файл";
        setOpenTabs((prev) =>
          prev.map((t) =>
            t.path === relPath
              ? { ...t, loading: false, loadError: message }
              : t,
          ),
        );
      }
    },
    [activeProject, apiClient, openTabs],
  );

  // Auto-open the first readable file when project loads and no tab is open yet
  useEffect(() => {
    if (
      !isOpen ||
      codeTab !== "files" ||
      !activeProject ||
      openTabs.length > 0 ||
      fileEntries.length === 0
    ) {
      return;
    }
    const firstFile = fileEntries.find(
      (entry) => (entry.entry_type ?? "file") === "file",
    );
    if (firstFile) {
      void openFileTab(firstFile.rel_path);
    }
  }, [activeProject, codeTab, fileEntries, isOpen, openFileTab, openTabs.length]);

  const activeTab = useMemo(
    () => openTabs.find((t) => t.path === activeTabPath) ?? null,
    [activeTabPath, openTabs],
  );

  const isTabDirty = (tab: OpenIdeTab): boolean =>
    !tab.loading && !tab.loadError && tab.content !== tab.savedContent;

  const activeTabDirty = activeTab ? isTabDirty(activeTab) : false;

  const updateActiveTabContent = useCallback(
    (nextValue: string) => {
      if (!activeTabPath) return;
      setSaveNotice(null);
      setSaveError(null);
      setOpenTabs((prev) =>
        prev.map((t) =>
          t.path === activeTabPath ? { ...t, content: nextValue } : t,
        ),
      );
    },
    [activeTabPath],
  );

  const saveTab = useCallback(
    async (tabToSave: OpenIdeTab | null) => {
      if (!apiClient || !activeProject || !tabToSave || tabToSave.loading) {
        return;
      }
      setIsSaving(true);
      setSaveError(null);
      setSaveNotice(null);
      try {
        const res = await apiClient.writeProjectFile(activeProject.id, {
          path: tabToSave.path,
          content: tabToSave.content,
        });
        setOpenTabs((prev) =>
          prev.map((t) =>
            t.path === tabToSave.path
              ? {
                  ...t,
                  path: res.rel_path,
                  savedContent: tabToSave.content,
                  sizeBytes: res.size_bytes,
                  truncated: false,
                }
              : t,
          ),
        );
        if (res.warning) {
          setSelfGuardWarning(res.warning);
        }
        setSaveNotice(`Сохранено (${formatBytes(res.size_bytes)})`);
        window.setTimeout(() => setSaveNotice(null), 2200);
        await queryClient.invalidateQueries({
          queryKey: ["workbench-files", activeProject.id],
        });
      } catch (err) {
        setSaveError(
          err instanceof Error ? err.message : "Ошибка сохранения файла",
        );
      } finally {
        setIsSaving(false);
      }
    },
    [activeProject, apiClient, queryClient],
  );

  const saveRef = useRef<() => void>(() => undefined);
  saveRef.current = () => {
    void saveTab(activeTab);
  };

  const handleCloseTab = (targetPath: string) => {
    setOpenTabs((prev) => {
      const idx = prev.findIndex((t) => t.path === targetPath);
      const next = prev.filter((t) => t.path !== targetPath);
      if (activeTabPath === targetPath) {
        const fallback = next[idx] ?? next[idx - 1] ?? null;
        setActiveTabPath(fallback ? fallback.path : null);
      }
      return next;
    });
    if (activeProject?.id && monacoRef.current) {
      const uriStr = buildMonacoTabUri(activeProject.id, targetPath);
      const m = monacoRef.current;
      window.requestAnimationFrame(() => {
        m.editor.getModel(m.Uri.parse(uriStr))?.dispose();
      });
    }
  };

  const handleCreateFile = async (relPath: string) => {
    if (!apiClient || !activeProject) return;
    const res = await apiClient.writeProjectFile(activeProject.id, {
      path: relPath,
      content: "",
    });
    if (res.warning) {
      setSelfGuardWarning(res.warning);
    }
    await queryClient.invalidateQueries({
      queryKey: ["workbench-files", activeProject.id],
    });
    await openFileTab(res.rel_path, true);
  };

  const handleCreateDirectory = async (relPath: string) => {
    if (!apiClient || !activeProject) return;
    const res = await apiClient.createProjectDirectory(activeProject.id, {
      path: relPath,
    });
    if (res.warning) {
      setSelfGuardWarning(res.warning);
    }
    await queryClient.invalidateQueries({
      queryKey: ["workbench-files", activeProject.id],
    });
  };

  const handleDeleteFile = async (relPath: string) => {
    if (!apiClient || !activeProject) return;
    const res = await apiClient.deleteProjectFile(activeProject.id, relPath);
    if (res.warning) {
      setSelfGuardWarning(res.warning);
    }
    handleCloseTab(relPath);
    await queryClient.invalidateQueries({
      queryKey: ["workbench-files", activeProject.id],
    });
  };

  const handleAttachCurrentFile = (relPath: string) => {
    onAttachFileChip(relPath);
    setAttachedFileFeedback(relPath);
    window.setTimeout(() => {
      setAttachedFileFeedback((prev) => (prev === relPath ? null : prev));
    }, 1400);
  };

  const handleCopyFileContent = async () => {
    if (!activeTab?.content) return;
    try {
      await navigator.clipboard.writeText(activeTab.content);
      setCopiedCode(true);
      window.setTimeout(() => setCopiedCode(false), 1400);
    } catch {
      // Ignore clipboard rejection
    }
  };

  // --- Choose active/relevant Orchestrator run ---
  const defaultRun = useMemo(() => {
    if (orchestratorRuns.length === 0) return null;
    if (conversationId) {
      const byConv = orchestratorRuns.find(
        (r) => r.conversation_id === conversationId,
      );
      if (byConv) return byConv;
    }
    if (activeOrchestratorRunId) {
      const byActive = orchestratorRuns.find(
        (r) => r.id === activeOrchestratorRunId,
      );
      if (byActive) return byActive;
    }
    if (activeProject) {
      const byProject = orchestratorRuns.find(
        (r) => r.project_id === activeProject.id,
      );
      if (byProject) return byProject;
    }
    return orchestratorRuns[0];
  }, [
    activeOrchestratorRunId,
    activeProject,
    conversationId,
    orchestratorRuns,
  ]);

  const selectedRunSummary = useMemo(() => {
    if (manualRunId) {
      const found = orchestratorRuns.find((r) => r.id === manualRunId);
      if (found) return found;
    }
    return defaultRun;
  }, [defaultRun, manualRunId, orchestratorRuns]);

  const selectedRunStatus = selectedRunSummary
    ? (orchestratorRunEvents[selectedRunSummary.id]?.status ??
      selectedRunSummary.status)
    : null;
  const isRunActive = Boolean(
    selectedRunStatus && ACTIVE_RUN_STATUSES.has(selectedRunStatus),
  );

  const runDetailQuery = useQuery({
    queryKey: ["workbench-orch-run", selectedRunSummary?.id],
    queryFn: () => apiClient!.getOrchestratorRun(selectedRunSummary!.id),
    enabled: Boolean(
      isOpen &&
        apiClient &&
        selectedRunSummary?.id &&
        (codeTab === "terminal" || codeTab === "diff"),
    ),
    staleTime: 15_000,
    refetchOnWindowFocus: false,
    refetchInterval: isOpen && isRunActive ? 4000 : false,
  });

  const activeRun = runDetailQuery.data ?? selectedRunSummary;
  const runTasks = useMemo(() => activeRun?.tasks ?? [], [activeRun]);

  const selectedTask: DagTaskStatusItem | null = useMemo(() => {
    if (runTasks.length === 0) return null;
    if (manualTaskId) {
      const found = runTasks.find((t) => t.id === manualTaskId);
      if (found) return found;
    }
    return (
      runTasks.find((t) => {
        const st = orchestratorTaskUpdates[t.id]?.status ?? t.status;
        return st === "RUNNING" || st === "VERIFYING" || st === "SELF_HEALING";
      }) ??
      runTasks.find((t) => t.changed_files.length > 0 || t.diff_patch) ??
      runTasks[0]
    );
  }, [manualTaskId, orchestratorTaskUpdates, runTasks]);

  const selectedTaskLogs = useMemo(
    () => (selectedTask ? (orchestratorLogs[selectedTask.id] ?? []) : []),
    [orchestratorLogs, selectedTask],
  );

  useEffect(() => {
    if (
      !isOpen ||
      !apiClient ||
      !activeRun ||
      !selectedTask ||
      codeTab !== "terminal" ||
      terminalSubTab !== "logs" ||
      (orchestratorLogs[selectedTask.id]?.length ?? 0) > 0
    ) {
      return;
    }
    let cancelled = false;
    void apiClient
      .getOrchestratorTaskLogs(activeRun.id, selectedTask.id, 0, 250)
      .then((res) => {
        if (!cancelled && res.items.length > 0) {
          hydrateTaskLogs(selectedTask.id, res.items);
        }
      })
      .catch(() => {
        // Ignore silent log hydration failure
      });
    return () => {
      cancelled = true;
    };
  }, [
    activeRun,
    apiClient,
    codeTab,
    hydrateTaskLogs,
    isOpen,
    orchestratorLogs,
    selectedTask,
    terminalSubTab,
  ]);

  useEffect(() => {
    if (codeTab === "terminal" && terminalSubTab === "logs") {
      terminalEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [codeTab, selectedTaskLogs.length, terminalSubTab]);

  const filteredLogs = useMemo(() => {
    const q = logFilter.trim().toLowerCase();
    if (!q) return selectedTaskLogs;
    return selectedTaskLogs.filter(
      (entry) =>
        entry.chunk_utf8.toLowerCase().includes(q) ||
        entry.stream.toLowerCase().includes(q),
    );
  }, [logFilter, selectedTaskLogs]);

  const matchingWorktree = useMemo(() => {
    if (!activeRun || !selectedTask) return null;
    return (
      activeRun.worktrees.find((wt) => wt.dag_task_id === selectedTask.id) ??
      null
    );
  }, [activeRun, selectedTask]);

  const effectiveTaskStatus = selectedTask
    ? (orchestratorTaskUpdates[selectedTask.id]?.status ?? selectedTask.status)
    : null;
  const effectiveExitCode = selectedTask
    ? (orchestratorExitCodes[selectedTask.id]?.exitCode ??
      selectedTask.exit_code)
    : null;

  const changedFiles = useMemo(() => {
    if (!selectedTask) return [];
    if (selectedTask.changed_files.length > 0) return selectedTask.changed_files;
    return matchingWorktree?.changed_files ?? [];
  }, [matchingWorktree, selectedTask]);

  const diffPatch = useMemo(() => {
    if (!selectedTask) return "";
    if (selectedTask.diff_patch.trim()) return selectedTask.diff_patch;
    return matchingWorktree?.diff_patch ?? "";
  }, [matchingWorktree, selectedTask]);

  const parsedFileDiffs = useMemo(
    () => parseUnifiedDiffByFile(diffPatch),
    [diffPatch],
  );

  const activeDiffEntry = useMemo(() => {
    if (parsedFileDiffs.length === 0) return null;
    if (selectedDiffFilePath) {
      const exact = parsedFileDiffs.find(
        (d) => d.path === selectedDiffFilePath,
      );
      if (exact) return exact;
    }
    return parsedFileDiffs[0];
  }, [parsedFileDiffs, selectedDiffFilePath]);

  const runOptions: GlassSelectOption[] = useMemo(
    () =>
      orchestratorRuns.map((run) => ({
        value: run.id,
        label: run.goal_summary || run.id.slice(0, 8),
        description: `${orchestratorRunEvents[run.id]?.status ?? run.status} · ${run.tasks.length} задач`,
      })),
    [orchestratorRunEvents, orchestratorRuns],
  );

  const taskOptions: GlassSelectOption[] = useMemo(
    () =>
      runTasks.map((task) => ({
        value: task.id,
        label: `${task.task_key}: ${task.title}`,
        description: orchestratorTaskUpdates[task.id]?.status ?? task.status,
      })),
    [orchestratorTaskUpdates, runTasks],
  );

  const projectOptions: GlassSelectOption[] = useMemo(
    () =>
      projects.map((p) => ({
        value: p.id,
        label: p.name,
        description: p.root_path,
      })),
    [projects],
  );

  const activeLang = activeTab ? inferMonacoLanguage(activeTab.path) : "plaintext";
  const activeTabIsCoreProtected = activeTab
    ? isImmutableCoreIdePath(activeTab.path)
    : false;
  const activeMonacoPath =
    activeProject && activeTab
      ? buildMonacoTabUri(activeProject.id, activeTab.path)
      : undefined;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Sub-tabs + Git Project Switcher Bar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#604430]/20 px-3.5 py-2.5">
        <div
          role="tablist"
          aria-label="Инструменты среды Код"
          className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5"
        >
          {CODE_TABS.map((tab) => {
            const active = codeTab === tab.id;
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setCodeTab(tab.id)}
                className={`tactile-btn inline-flex items-center gap-1.5 rounded-[9px] px-2.5 py-1 text-[11px] font-medium whitespace-nowrap ${
                  active
                    ? "glass-segmented-tab-active text-hub-text"
                    : "text-hub-textSecondary hover:text-hub-text"
                }`}
              >
                <Icon
                  className={`h-3 w-3 shrink-0 ${
                    active ? "text-[#7C3B1A]" : "text-hub-textMuted"
                  }`}
                />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {projectOptions.length > 0 ? (
            <div className="min-w-[135px] max-w-[195px]">
              <GlassSelect
                ariaLabel="Активный Git-проект"
                size="xs"
                align="right"
                disabled={isActivatingProject || !onSelectProject}
                value={activeProject?.id ?? ""}
                onChange={(projId) => {
                  if (projId && projId !== activeProject?.id) {
                    onSelectProject?.(projId);
                  }
                }}
                placeholder="Проект…"
                options={projectOptions}
              />
            </div>
          ) : (
            onNavigateToMemory && (
              <button
                type="button"
                onClick={() => onNavigateToMemory("projects")}
                className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-[#604430]/25 bg-white/60 px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:bg-white/85 hover:text-hub-text"
              >
                <FolderGit2 className="h-3 w-3 text-[#7C3B1A]" />
                <span>+ Проект</span>
              </button>
            )
          )}

          {onNavigateToOrchestrator && (
            <button
              type="button"
              onClick={onNavigateToOrchestrator}
              className="tactile-btn inline-flex items-center gap-1 rounded-xl border border-[#604430]/25 bg-white/60 px-2.5 py-1 text-[11px] font-medium text-hub-textSecondary hover:bg-white/85 hover:text-hub-text"
            >
              <span>Оркестратор</span>
              <ExternalLink className="h-3 w-3 text-[#7C3B1A]" />
            </button>
          )}
        </div>
      </div>

      {/* Body */}
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3">
        {codeTab === "files" && (
          <>
            {!activeProject ? (
              <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center">
                <FolderGit2 className="h-7 w-7 text-[#8C4A28]" />
                <div className="mt-3 text-sm font-semibold text-hub-text">
                  Проект не выбран
                </div>
                <p className="mt-1 max-w-xs text-xs text-hub-textSecondary">
                  Подключите или выберите локальный проект для работы в
                  редакторе Monaco и добавления файлов в чат через @file.
                </p>
                {onNavigateToMemory && (
                  <button
                    type="button"
                    onClick={() => onNavigateToMemory("projects")}
                    className="btn-amber-glass tactile-btn mt-4 rounded-xl px-4 py-1.5 text-xs"
                  >
                    Выбрать проект
                  </button>
                )}
              </div>
            ) : (
              <div className="flex min-h-0 flex-1 gap-2.5 overflow-hidden">
                {/* Left Collapsible Tree Column */}
                {showFileTree && (
                  <div className="min-h-0 w-56 shrink-0 lg:w-60">
                    <IdeFileTree
                      projectName={activeProject.name}
                      entries={fileEntries}
                      isLoading={filesQuery.isLoading}
                      isFetching={filesQuery.isFetching}
                      filter={fileFilter}
                      onFilterChange={setFileFilter}
                      activeFilePath={activeTabPath}
                      attachedFileFeedback={attachedFileFeedback}
                      onSelectFile={(path) => void openFileTab(path)}
                      onAttachFileChip={handleAttachCurrentFile}
                      onRefresh={() => void filesQuery.refetch()}
                      onCreateFile={handleCreateFile}
                      onCreateDirectory={handleCreateDirectory}
                      onDeleteFile={handleDeleteFile}
                    />
                  </div>
                )}

                {/* Right Multi-Tab Monaco IDE Column */}
                <div
                  onKeyDown={(e) => {
                    if (
                      (e.ctrlKey || e.metaKey) &&
                      e.key.toLowerCase() === "s"
                    ) {
                      e.preventDefault();
                      saveRef.current();
                    }
                  }}
                  className="glass-code-surface flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-2xl"
                >
                  {/* Open Tabs Strip */}
                  <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[#604430]/20 bg-[#ECE4DB]/70 px-2 py-1.5">
                    <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
                      <button
                        type="button"
                        onClick={() => setShowFileTree((prev) => !prev)}
                        title={
                          showFileTree
                            ? "Скрыть дерево файлов"
                            : "Показать дерево файлов"
                        }
                        aria-label="Переключить дерево файлов"
                        className="tactile-btn inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#604430]/20 bg-white/75 text-hub-textSecondary hover:bg-white hover:text-hub-text"
                      >
                        {showFileTree ? (
                          <PanelLeftClose className="h-3.5 w-3.5 text-[#7C3B1A]" />
                        ) : (
                          <PanelLeft className="h-3.5 w-3.5 text-[#7C3B1A]" />
                        )}
                      </button>

                      {openTabs.map((tab) => {
                        const isActive = tab.path === activeTabPath;
                        const dirty = isTabDirty(tab);
                        return (
                          <div
                            key={tab.path}
                            onClick={() => {
                              setActiveTabPath(tab.path);
                              setSaveError(null);
                              setSaveNotice(null);
                            }}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                setActiveTabPath(tab.path);
                              }
                            }}
                            title={tab.path}
                            className={`group inline-flex max-w-[175px] shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px] transition ${
                              isActive
                                ? "border-[#9E522A]/45 bg-[#F7F3EE] font-semibold text-hub-text shadow-sm"
                                : "border-transparent bg-white/40 text-hub-textSecondary hover:bg-white/75 hover:text-hub-text"
                            }`}
                          >
                            <FileCode className="h-3 w-3 shrink-0 text-[#9E522A]" />
                            <span className="truncate font-mono">
                              {getBaseName(tab.path)}
                            </span>
                            {dirty && (
                              <span
                                title="Есть несохранённые изменения"
                                className="h-2 w-2 shrink-0 rounded-full bg-[#9E522A]"
                              />
                            )}
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                handleCloseTab(tab.path);
                              }}
                              aria-label={`Закрыть ${tab.path}`}
                              className="rounded p-0.5 text-hub-textMuted opacity-65 transition hover:bg-[#604430]/15 hover:text-hub-text group-hover:opacity-100"
                            >
                              <X className="h-2.5 w-2.5" />
                            </button>
                          </div>
                        );
                      })}
                    </div>

                    {activeTab && (
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          disabled={
                            isSaving || activeTab.loading || Boolean(activeTab.loadError)
                          }
                          onClick={() => void saveTab(activeTab)}
                          title="Сохранить файл (Ctrl+S)"
                          className={`tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium disabled:opacity-45 ${
                            activeTabDirty
                              ? "btn-amber-glass"
                              : "border border-[#604430]/25 bg-white/75 text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          {isSaving ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Save className="h-3 w-3" />
                          )}
                          <span>Сохранить</span>
                        </button>

                        <button
                          type="button"
                          onClick={() => void handleCopyFileContent()}
                          disabled={!activeTab.content}
                          title="Скопировать содержимое"
                          className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-[#604430]/25 bg-white/75 px-2 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text disabled:opacity-45"
                        >
                          {copiedCode ? (
                            <Check className="h-3 w-3 text-emerald-700" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>

                        <button
                          type="button"
                          onClick={() => handleAttachCurrentFile(activeTab.path)}
                          title="Прикрепить файл к диалогу"
                          className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-[#9E522A]/35 bg-[rgba(158,82,42,0.12)] px-2 py-1 text-[11px] font-semibold text-[#7C3B1A] hover:bg-[rgba(158,82,42,0.2)]"
                        >
                          {attachedFileFeedback === activeTab.path ? (
                            <Check className="h-3 w-3" />
                          ) : (
                            <Plus className="h-3 w-3" />
                          )}
                          <span>@file</span>
                        </button>
                      </div>
                    )}
                  </div>

                  {/* SelfEditGuard / Save Error Banner */}
                  {activeTabIsCoreProtected && !selfGuardWarning && (
                    <div className="flex shrink-0 items-center gap-1.5 border-b border-amber-700/20 bg-amber-50/90 px-3 py-1 text-[11px] text-amber-950">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-800" />
                      <span>
                        Защищённый контур ядра (SelfEditGuard): ручное
                        редактирование разрешено и фиксируется в{" "}
                        <code className="font-mono">audit_logs</code>.
                      </span>
                    </div>
                  )}

                  {selfGuardWarning && (
                    <div className="flex shrink-0 items-center justify-between gap-2 border-b border-amber-700/25 bg-amber-100/85 px-3 py-1.5 text-[11px] text-amber-950">
                      <span className="flex items-center gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-800" />
                        <span>{selfGuardWarning}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => setSelfGuardWarning(null)}
                        className="shrink-0 rounded p-0.5 hover:bg-amber-900/10"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  )}

                  {saveError && (
                    <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hub-err/25 bg-hub-errBg px-3 py-1.5 text-[11px] text-hub-err">
                      <span>{saveError}</span>
                      <button
                        type="button"
                        onClick={() => setSaveError(null)}
                        className="shrink-0"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  )}

                  {/* Monaco Editor Surface */}
                  <div className="min-h-0 flex-1 overflow-hidden">
                    {!activeTab ? (
                      <div className="flex h-full flex-col items-center justify-center p-6 text-center text-xs text-hub-textMuted">
                        <FileCode className="mb-2 h-6 w-6 text-[#9E522A]/75" />
                        Выберите файл в дереве слева или создайте новый, чтобы
                        открыть редактор Monaco.
                      </div>
                    ) : activeTab.loading ? (
                      <div className="flex h-full items-center justify-center gap-2 text-xs text-hub-textMuted">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        <span>Чтение {activeTab.path}…</span>
                      </div>
                    ) : activeTab.loadError ? (
                      <div className="p-4">
                        <div className="rounded-xl border border-hub-err/30 bg-hub-errBg p-3 text-xs text-hub-err">
                          Не удалось открыть {activeTab.path}:{" "}
                          {activeTab.loadError}
                        </div>
                      </div>
                    ) : (
                      <Editor
                        height="100%"
                        path={activeMonacoPath}
                        language={activeLang}
                        value={activeTab.content}
                        theme={monacoThemeName}
                        beforeMount={(monacoInstance: Monaco) => {
                          monacoRef.current = monacoInstance;
                          ensureSmokedQuartzMonacoTheme(monacoInstance);
                        }}
                        onChange={(val) => updateActiveTabContent(val ?? "")}
                        onMount={(editor, monacoInstance) => {
                          monacoRef.current = monacoInstance;
                          ensureSmokedQuartzMonacoTheme(monacoInstance);
                          editor.addCommand(
                            monacoInstance.KeyMod.CtrlCmd |
                              monacoInstance.KeyCode.KeyS,
                            () => {
                              saveRef.current();
                            },
                          );
                          editor.onDidChangeCursorPosition((ev) => {
                            setCursorPos({
                              line: ev.position.lineNumber,
                              column: ev.position.column,
                            });
                          });
                          editor.onDidChangeModel(() => {
                            const pos = editor.getPosition();
                            setCursorPos({
                              line: pos?.lineNumber ?? 1,
                              column: pos?.column ?? 1,
                            });
                          });
                        }}
                        options={{
                          fontSize: 12.5,
                          lineHeight: 20,
                          fontFamily:
                            '"Cascadia Code", "Cascadia Mono", Consolas, monospace',
                          minimap: { enabled: false },
                          scrollBeyondLastLine: false,
                          smoothScrolling: true,
                          tabSize: 2,
                          automaticLayout: true,
                          wordWrap: "off",
                          padding: { top: 8, bottom: 8 },
                          renderLineHighlight: "line",
                          cursorSmoothCaretAnimation: "on",
                        }}
                      />
                    )}
                  </div>

                  {/* IDE Status Bar */}
                  <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#604430]/20 bg-[#ECE4DB]/75 px-3 py-1 font-mono text-[10px] text-hub-textSecondary">
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="truncate font-semibold text-hub-text">
                        {activeTab ? activeTab.path : "—"}
                      </span>
                      {activeTab && (
                        <span>
                          {formatBytes(activeTab.sizeBytes)}
                          {activeTab.truncated ? " (обрезан >256 КБ)" : ""}
                        </span>
                      )}
                    </div>
                    <div className="flex shrink-0 items-center gap-3 tabular-nums">
                      {saveNotice ? (
                        <span className="font-sans font-semibold text-emerald-800">
                          {saveNotice}
                        </span>
                      ) : activeTabDirty ? (
                        <span className="font-sans font-semibold text-[#9E522A]">
                          Не сохранено · Ctrl+S
                        </span>
                      ) : null}
                      <span>
                        Стр {cursorPos.line}, Кол {cursorPos.column}
                      </span>
                      <span className="uppercase">{activeLang}</span>
                      <span>UTF-8</span>
                    </div>
                  </div>
                </div>
              </div>
            )}
          </>
        )}

        {codeTab === "terminal" && (
          <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden">
            {/* Terminal Mode Sub-Switcher: Live Shell vs Orchestrator Task Logs */}
            <div className="flex shrink-0 flex-wrap items-center justify-between gap-2">
              <div className="glass-segmented inline-flex items-center gap-0.5 rounded-xl p-0.5">
                <button
                  type="button"
                  onClick={() => setTerminalSubTab("shell")}
                  className={`tactile-btn rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                    terminalSubTab === "shell"
                      ? "glass-segmented-tab-active text-hub-text"
                      : "text-hub-textSecondary hover:text-hub-text"
                  }`}
                >
                  Интерактивный Shell
                </button>
                <button
                  type="button"
                  onClick={() => setTerminalSubTab("logs")}
                  className={`tactile-btn rounded-[9px] px-2.5 py-1 text-[11px] font-medium ${
                    terminalSubTab === "logs"
                      ? "glass-segmented-tab-active text-hub-text"
                      : "text-hub-textSecondary hover:text-hub-text"
                  }`}
                >
                  Логи Оркестратора
                </button>
              </div>

              {terminalSubTab === "logs" && orchestratorRuns.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  {effectiveTaskStatus && (
                    <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.14)] px-2.5 py-0.5 font-medium text-[#8C4A28]">
                      {effectiveTaskStatus}
                    </span>
                  )}
                  {effectiveExitCode !== null &&
                    effectiveExitCode !== undefined && (
                      <span
                        className={`tabular-nums rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          effectiveExitCode === 0
                            ? "border-emerald-600/25 bg-emerald-500/12 text-emerald-800"
                            : "border-rose-600/25 bg-rose-500/12 text-rose-800"
                        }`}
                      >
                        exit {effectiveExitCode}
                      </span>
                    )}
                </div>
              )}
            </div>

            {terminalSubTab === "shell" ? (
              <ProjectInteractiveTerminal
                apiClient={apiClient}
                project={activeProject}
                isVisible={isOpen && codeTab === "terminal" && terminalSubTab === "shell"}
              />
            ) : orchestratorRuns.length === 0 ? (
              <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center">
                <Terminal className="h-7 w-7 text-[#8C4A28]" />
                <div className="mt-3 text-sm font-semibold text-hub-text">
                  Прогонов оркестратора пока нет
                </div>
                <p className="mt-1 max-w-xs text-xs text-hub-textSecondary">
                  Запустите задачу в Оркестраторе, чтобы смотреть её логи
                  ConPTY.
                </p>
                {onNavigateToOrchestrator && (
                  <button
                    type="button"
                    onClick={onNavigateToOrchestrator}
                    className="btn-amber-glass tactile-btn mt-4 rounded-xl px-4 py-1.5 text-xs"
                  >
                    Открыть Оркестратор
                  </button>
                )}
              </div>
            ) : (
              <>
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {runOptions.length > 0 && activeRun && (
                    <div className="min-w-[150px] flex-1">
                      <GlassSelect
                        ariaLabel="Выбор прогона оркестратора"
                        value={activeRun.id}
                        onChange={(val) => {
                          setManualRunId(val);
                          setManualTaskId(null);
                        }}
                        options={runOptions}
                        size="sm"
                      />
                    </div>
                  )}
                  {taskOptions.length > 0 && selectedTask && (
                    <div className="min-w-[140px] flex-1">
                      <GlassSelect
                        ariaLabel="Выбор задачи DAG"
                        value={selectedTask.id}
                        onChange={(val) => setManualTaskId(val)}
                        options={taskOptions}
                        size="sm"
                      />
                    </div>
                  )}
                  <div className="glass-input flex min-w-[140px] flex-1 items-center gap-2 rounded-xl px-2.5 py-1.5">
                    <Search className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
                    <input
                      type="text"
                      value={logFilter}
                      onChange={(e) => setLogFilter(e.target.value)}
                      placeholder="Фильтр логов…"
                      className="w-full bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                    />
                  </div>
                </div>

                <div className="glass-terminal min-h-0 flex-1 overflow-auto rounded-2xl p-3 font-mono text-[11px] leading-relaxed">
                  {filteredLogs.length === 0 ? (
                    <div className="flex h-full items-center justify-center text-center text-[#EFE4D8]/65">
                      {selectedTaskLogs.length === 0
                        ? "Логи ConPTY появятся во время или после выполнения задачи"
                        : "Нет строк, совпадающих с фильтром"}
                    </div>
                  ) : (
                    <div className="space-y-1">
                      {filteredLogs.map((entry) => (
                        <div
                          key={`${entry.line_no}-${entry.timestamp}`}
                          className="flex gap-2 whitespace-pre-wrap break-all"
                        >
                          <span className="tabular-nums shrink-0 select-none text-[#EFE4D8]/45">
                            {String(entry.line_no).padStart(3, "0")}
                          </span>
                          <span
                            className={
                              entry.stream === "stderr"
                                ? "text-[#F08A72]"
                                : entry.stream === "system"
                                  ? "text-[#D9956E]"
                                  : "text-[#F5EFE8]"
                            }
                          >
                            {entry.chunk_utf8}
                          </span>
                        </div>
                      ))}
                      <div ref={terminalEndRef} />
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}

        {codeTab === "diff" && (
          <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-hidden">
            {orchestratorRuns.length === 0 ? (
              <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center">
                <GitCompare className="h-7 w-7 text-[#8C4A28]" />
                <div className="mt-3 text-sm font-semibold text-hub-text">
                  Прогонов оркестратора пока нет
                </div>
                <p className="mt-1 max-w-xs text-xs text-hub-textSecondary">
                  Запустите задачу в Оркестраторе, чтобы просматривать изменения
                  в Monaco DiffEditor.
                </p>
                {onNavigateToOrchestrator && (
                  <button
                    type="button"
                    onClick={onNavigateToOrchestrator}
                    className="btn-amber-glass tactile-btn mt-4 rounded-xl px-4 py-1.5 text-xs"
                  >
                    Открыть Оркестратор
                  </button>
                )}
              </div>
            ) : (
              <>
                {/* Run & Task Selectors + Side-by-Side / Inline Toggle */}
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {runOptions.length > 0 && activeRun && (
                    <div className="min-w-[140px] flex-1">
                      <GlassSelect
                        ariaLabel="Выбор прогона оркестратора"
                        value={activeRun.id}
                        onChange={(val) => {
                          setManualRunId(val);
                          setManualTaskId(null);
                          setSelectedDiffFilePath(null);
                        }}
                        options={runOptions}
                        size="sm"
                      />
                    </div>
                  )}
                  {taskOptions.length > 0 && selectedTask && (
                    <div className="min-w-[130px] flex-1">
                      <GlassSelect
                        ariaLabel="Выбор задачи DAG"
                        value={selectedTask.id}
                        onChange={(val) => {
                          setManualTaskId(val);
                          setSelectedDiffFilePath(null);
                        }}
                        options={taskOptions}
                        size="sm"
                      />
                    </div>
                  )}

                  <div className="glass-segmented inline-flex shrink-0 items-center gap-0.5 rounded-xl p-0.5">
                    <button
                      type="button"
                      onClick={() => setDiffSideBySide(true)}
                      className={`tactile-btn inline-flex items-center gap-1 rounded-[9px] px-2 py-1 text-[10px] font-medium ${
                        diffSideBySide
                          ? "glass-segmented-tab-active text-hub-text"
                          : "text-hub-textSecondary hover:text-hub-text"
                      }`}
                    >
                      <Columns2 className="h-3 w-3 text-[#7C3B1A]" />
                      <span>Side-by-Side</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setDiffSideBySide(false)}
                      className={`tactile-btn inline-flex items-center gap-1 rounded-[9px] px-2 py-1 text-[10px] font-medium ${
                        !diffSideBySide
                          ? "glass-segmented-tab-active text-hub-text"
                          : "text-hub-textSecondary hover:text-hub-text"
                      }`}
                    >
                      <Rows2 className="h-3 w-3 text-[#7C3B1A]" />
                      <span>Inline</span>
                    </button>
                  </div>
                </div>

                {selectedTask && (
                  <div className="glass-inner-card flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-2xl px-3 py-2 text-xs">
                    <div className="flex items-center gap-2">
                      {selectedTask.boundary_ok ? (
                        <ShieldCheck className="h-4 w-4 text-emerald-700" />
                      ) : (
                        <ShieldAlert className="h-4 w-4 text-hub-err" />
                      )}
                      <span className="font-medium text-hub-text">
                        {selectedTask.boundary_ok
                          ? "Границы allowed_paths соблюдены"
                          : `Нарушение границ (${selectedTask.boundary_violations.length})`}
                      </span>
                    </div>
                    <span className="tabular-nums text-[11px] text-hub-textMuted">
                      Изменено файлов: {changedFiles.length}
                    </span>
                  </div>
                )}

                {changedFiles.length > 0 && (
                  <div className="glass-inner-card max-h-32 shrink-0 overflow-y-auto rounded-2xl p-1.5">
                    <div className="space-y-1">
                      {changedFiles.map((file) => {
                        const selected = activeDiffEntry?.path === file.path;
                        return (
                          <div
                            key={file.path}
                            className={`flex items-center justify-between gap-2 rounded-xl px-2.5 py-1 text-xs transition ${
                              selected
                                ? "border border-[#9E522A]/35 bg-[rgba(158,82,42,0.12)]"
                                : "hover:bg-white/55"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => setSelectedDiffFilePath(file.path)}
                              className="flex min-w-0 flex-1 items-center gap-2 text-left"
                            >
                              <span
                                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${CHANGE_TYPE_BADGE[file.change_type]}`}
                              >
                                {file.change_type}
                              </span>
                              <span className="truncate font-mono text-[11px] text-hub-text">
                                {file.path}
                              </span>
                            </button>
                            <div className="flex shrink-0 items-center gap-2">
                              <span className="tabular-nums font-mono text-[10px]">
                                <span className="text-emerald-700">
                                  +{file.insertions}
                                </span>{" "}
                                <span className="text-rose-700">
                                  -{file.deletions}
                                </span>
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  handleAttachCurrentFile(file.path)
                                }
                                className="rounded-full border border-[#B56840]/30 bg-white/75 px-2 py-0.5 text-[10px] font-medium text-[#8C4A28] hover:bg-white"
                              >
                                +@file
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                <div className="glass-code-surface flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl">
                  {activeDiffEntry ? (
                    <>
                      <div className="flex shrink-0 items-center justify-between border-b border-[#604430]/20 bg-[#ECE4DB]/75 px-3 py-1 font-mono text-[10px] text-hub-textSecondary">
                        <span className="truncate font-semibold text-hub-text">
                          {activeDiffEntry.path}
                        </span>
                        <span className="uppercase">
                          {inferMonacoLanguage(activeDiffEntry.path)}
                        </span>
                      </div>
                      <div className="min-h-0 flex-1 overflow-hidden">
                        <DiffEditor
                          height="100%"
                          language={inferMonacoLanguage(activeDiffEntry.path)}
                          original={activeDiffEntry.original}
                          modified={activeDiffEntry.modified}
                          theme={monacoThemeName}
                          beforeMount={(monacoInstance: Monaco) => {
                            ensureSmokedQuartzMonacoTheme(monacoInstance);
                          }}
                          options={{
                            readOnly: true,
                            renderSideBySide: diffSideBySide,
                            minimap: { enabled: false },
                            fontSize: 12,
                            lineHeight: 19,
                            fontFamily:
                              '"Cascadia Code", "Cascadia Mono", Consolas, monospace',
                            scrollBeyondLastLine: false,
                            automaticLayout: true,
                            padding: { top: 8, bottom: 8 },
                          }}
                        />
                      </div>
                    </>
                  ) : diffPatch.trim() ? (
                    <DiffEditor
                      height="100%"
                      language="diff"
                      original=""
                      modified={diffPatch}
                      theme={monacoThemeName}
                      beforeMount={(monacoInstance: Monaco) => {
                        ensureSmokedQuartzMonacoTheme(monacoInstance);
                      }}
                      options={{
                        readOnly: true,
                        renderSideBySide: false,
                        minimap: { enabled: false },
                        fontSize: 12,
                        automaticLayout: true,
                      }}
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center p-4 text-center text-xs text-hub-textMuted">
                      Патч изменений (diff) пока пуст для выбранной задачи
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
