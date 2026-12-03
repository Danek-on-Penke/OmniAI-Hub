import { useQuery } from "@tanstack/react-query";
import {
  Check,
  Copy,
  ExternalLink,
  FileCode,
  FolderGit2,
  GitCompare,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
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
import { GlassSelect, type GlassSelectOption } from "../GlassSelect";
import { MarkdownRenderer } from "../MarkdownRenderer";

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

const EXT_TO_LANG: Record<string, string> = {
  ts: "typescript",
  tsx: "tsx",
  js: "javascript",
  jsx: "jsx",
  mjs: "javascript",
  cjs: "javascript",
  py: "python",
  json: "json",
  css: "css",
  scss: "scss",
  html: "html",
  xml: "xml",
  sql: "sql",
  rs: "rust",
  md: "markdown",
  yml: "yaml",
  yaml: "yaml",
  toml: "toml",
  sh: "bash",
  ps1: "powershell",
  dockerfile: "dockerfile",
};

function inferCodeLanguage(relPath: string): string {
  const lower = relPath.toLowerCase();
  if (lower.endsWith("dockerfile")) return "dockerfile";
  const dotIdx = lower.lastIndexOf(".");
  if (dotIdx < 0) return "text";
  const ext = lower.slice(dotIdx + 1);
  return EXT_TO_LANG[ext] ?? "text";
}

function wrapAsCodeFence(lang: string, body: string): string {
  let maxBackticks = 2;
  const matches = body.match(/`+/g);
  if (matches) {
    for (const m of matches) {
      if (m.length > maxBackticks) maxBackticks = m.length;
    }
  }
  const fence = "`".repeat(maxBackticks + 1);
  const normalized = body.endsWith("\n") ? body : `${body}\n`;
  return `${fence}${lang}\n${normalized}${fence}`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} МБ`;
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

  // --- Files tab state ---
  const [fileFilter, setFileFilter] = useState("");
  const [debouncedFilter, setDebouncedFilter] = useState("");
  const [selectedFilePath, setSelectedFilePath] = useState<string | null>(null);
  const [attachedFileFeedback, setAttachedFileFeedback] = useState<
    string | null
  >(null);
  const [copiedCode, setCopiedCode] = useState(false);

  // --- Terminal / Diff run & task selection ---
  const [manualRunId, setManualRunId] = useState<string | null>(null);
  const [manualTaskId, setManualTaskId] = useState<string | null>(null);
  const [logFilter, setLogFilter] = useState("");
  const terminalEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedFilter(fileFilter.trim());
    }, 180);
    return () => window.clearTimeout(timer);
  }, [fileFilter]);

  useEffect(() => {
    setSelectedFilePath(null);
  }, [activeProject?.id]);

  const filesQuery = useQuery({
    queryKey: ["workbench-files", activeProject?.id, debouncedFilter],
    queryFn: () =>
      apiClient!.listProjectFiles(
        activeProject!.id,
        debouncedFilter || undefined,
        100,
      ),
    enabled: Boolean(isOpen && apiClient && activeProject && codeTab === "files"),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const fileList = useMemo(() => filesQuery.data ?? [], [filesQuery.data]);
  const effectiveFilePath = useMemo(() => {
    if (
      selectedFilePath &&
      fileList.some((item) => item.rel_path === selectedFilePath)
    ) {
      return selectedFilePath;
    }
    return fileList[0]?.rel_path ?? null;
  }, [fileList, selectedFilePath]);

  const fileContentQuery = useQuery({
    queryKey: [
      "workbench-file-content",
      activeProject?.id,
      effectiveFilePath,
    ],
    queryFn: () =>
      apiClient!.readProjectFile(activeProject!.id, effectiveFilePath!),
    enabled: Boolean(
      isOpen &&
        apiClient &&
        activeProject &&
        effectiveFilePath &&
        codeTab === "files",
    ),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const handleAttachCurrentFile = (relPath: string) => {
    onAttachFileChip(relPath);
    setAttachedFileFeedback(relPath);
    window.setTimeout(() => {
      setAttachedFileFeedback((prev) => (prev === relPath ? null : prev));
    }, 1400);
  };

  const handleCopyFileContent = async () => {
    const content = fileContentQuery.data?.content;
    if (!content) return;
    try {
      await navigator.clipboard.writeText(content);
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
  ]);

  useEffect(() => {
    if (codeTab === "terminal") {
      terminalEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [codeTab, selectedTaskLogs.length]);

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
        description:
          orchestratorTaskUpdates[task.id]?.status ?? task.status,
      })),
    [orchestratorTaskUpdates, runTasks],
  );

  const fileLanguage = effectiveFilePath
    ? inferCodeLanguage(effectiveFilePath)
    : "text";

  const projectOptions: GlassSelectOption[] = useMemo(
    () =>
      projects.map((p) => ({
        value: p.id,
        label: p.name,
        description: p.root_path,
      })),
    [projects],
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Sub-tabs + Git Project Switcher Bar (strictly visible in Code IDE mode) */}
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
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3.5">
        {codeTab === "files" && (
          <>
            {!activeProject ? (
              <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center">
                <FolderGit2 className="h-7 w-7 text-[#8C4A28]" />
                <div className="mt-3 text-sm font-semibold text-hub-text">
                  Проект не выбран
                </div>
                <p className="mt-1 max-w-xs text-xs text-hub-textSecondary">
                  Подключите или выберите локальный проект, чтобы просматривать
                  исходники и добавлять их в контекст через @file.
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
              <div className="flex min-h-0 flex-1 flex-col gap-3">
                {/* File Filter & Refresh */}
                <div className="flex shrink-0 items-center gap-2">
                  <div className="glass-input flex min-w-0 flex-1 items-center gap-2 rounded-xl px-2.5 py-1.5">
                    <Search className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
                    <input
                      type="text"
                      value={fileFilter}
                      onChange={(e) => setFileFilter(e.target.value)}
                      placeholder={`Фильтр файлов в ${activeProject.name}...`}
                      className="w-full bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => void filesQuery.refetch()}
                    disabled={filesQuery.isFetching}
                    title="Обновить список файлов"
                    className="tactile-btn inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-[#C6B6A6]/45 bg-white/60 text-hub-textSecondary hover:bg-white/85"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${
                        filesQuery.isFetching ? "animate-spin" : ""
                      }`}
                    />
                  </button>
                </div>

                {/* File list */}
                <div className="glass-inner-card max-h-40 shrink-0 overflow-y-auto rounded-2xl p-1.5">
                  {filesQuery.isLoading ? (
                    <div className="flex items-center justify-center gap-2 py-6 text-xs text-hub-textMuted">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      <span>Загрузка файлов...</span>
                    </div>
                  ) : fileList.length === 0 ? (
                    <div className="py-5 text-center text-xs text-hub-textMuted">
                      Файлы не найдены
                    </div>
                  ) : (
                    <div className="space-y-0.5">
                      {fileList.map((entry) => {
                        const selected = entry.rel_path === effectiveFilePath;
                        const wasAttached =
                          attachedFileFeedback === entry.rel_path;
                        return (
                          <div
                            key={entry.rel_path}
                            className={`group flex items-center justify-between gap-2 rounded-xl px-2.5 py-1.5 text-xs transition ${
                              selected
                                ? "border border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] text-hub-text"
                                : "text-hub-textSecondary hover:bg-white/55 hover:text-hub-text"
                            }`}
                          >
                            <button
                              type="button"
                              onClick={() => setSelectedFilePath(entry.rel_path)}
                              className="flex min-w-0 flex-1 items-center gap-2 text-left"
                            >
                              <FileCode className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
                              <span className="truncate font-mono text-[11px]">
                                {entry.rel_path}
                              </span>
                            </button>
                            <div className="flex shrink-0 items-center gap-1.5">
                              <span className="tabular-nums text-[10px] text-hub-textMuted">
                                {formatBytes(entry.size_bytes)}
                              </span>
                              <button
                                type="button"
                                onClick={() =>
                                  handleAttachCurrentFile(entry.rel_path)
                                }
                                title="Прикрепить к запросу как @file"
                                className={`inline-flex items-center gap-0.5 rounded-full border px-2 py-0.5 text-[10px] font-medium transition ${
                                  wasAttached
                                    ? "border-emerald-600/35 bg-emerald-500/15 text-emerald-800"
                                    : "border-[#B56840]/30 bg-white/75 text-[#8C4A28] opacity-90 hover:bg-white"
                                }`}
                              >
                                {wasAttached ? (
                                  <>
                                    <Check className="h-2.5 w-2.5" />
                                    <span>@file</span>
                                  </>
                                ) : (
                                  <>
                                    <Plus className="h-2.5 w-2.5" />
                                    <span>@file</span>
                                  </>
                                )}
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {/* Selected File Preview */}
                <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl glass-code-surface">
                  {effectiveFilePath ? (
                    <>
                      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#C6B6A6]/35 px-3 py-2">
                        <div className="min-w-0">
                          <div className="truncate font-mono text-[11px] font-semibold text-hub-text">
                            {effectiveFilePath}
                          </div>
                          {fileContentQuery.data && (
                            <div className="tabular-nums text-[10px] text-hub-textMuted">
                              {formatBytes(fileContentQuery.data.size_bytes)}
                              {fileContentQuery.data.truncated
                                ? " · показана часть файла"
                                : ""}
                            </div>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void handleCopyFileContent()}
                            disabled={!fileContentQuery.data?.content}
                            className="tactile-btn inline-flex items-center gap-1 rounded-lg border border-[#C6B6A6]/45 bg-white/75 px-2 py-1 text-[11px] font-medium text-hub-textSecondary hover:text-hub-text disabled:opacity-45"
                          >
                            {copiedCode ? (
                              <Check className="h-3 w-3 text-emerald-700" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                            <span>{copiedCode ? "Скопировано" : "Копия"}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              handleAttachCurrentFile(effectiveFilePath)
                            }
                            className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px]"
                          >
                            {attachedFileFeedback === effectiveFilePath ? (
                              <Check className="h-3 w-3" />
                            ) : (
                              <Plus className="h-3 w-3" />
                            )}
                            <span>В @file</span>
                          </button>
                        </div>
                      </div>

                      <div className="min-h-0 flex-1 overflow-auto p-3 text-xs">
                        {fileContentQuery.isLoading ? (
                          <div className="flex items-center justify-center gap-2 py-8 text-hub-textMuted">
                            <Loader2 className="h-4 w-4 animate-spin" />
                            <span>Чтение файла...</span>
                          </div>
                        ) : fileContentQuery.error ? (
                          <div className="rounded-xl border border-hub-err/30 bg-hub-errBg p-3 text-xs text-hub-err">
                            Не удалось прочитать файл:{" "}
                            {fileContentQuery.error instanceof Error
                              ? fileContentQuery.error.message
                              : "ошибка"}
                          </div>
                        ) : fileContentQuery.data ? (
                          fileContentQuery.data.content.length <= 120_000 ? (
                            <MarkdownRenderer
                              content={wrapAsCodeFence(
                                fileLanguage,
                                fileContentQuery.data.content,
                              )}
                            />
                          ) : (
                            <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-[#1c1917]">
                              {fileContentQuery.data.content}
                            </pre>
                          )
                        ) : null}
                      </div>
                    </>
                  ) : (
                    <div className="flex flex-1 items-center justify-center p-4 text-xs text-hub-textMuted">
                      Выберите файл выше для просмотра кода
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}

        {(codeTab === "terminal" || codeTab === "diff") && (
          <div className="flex min-h-0 flex-1 flex-col gap-3">
            {orchestratorRuns.length === 0 ? (
              <div className="glass-inner-card flex flex-1 flex-col items-center justify-center rounded-2xl p-6 text-center">
                <Terminal className="h-7 w-7 text-[#8C4A28]" />
                <div className="mt-3 text-sm font-semibold text-hub-text">
                  Прогонов оркестратора пока нет
                </div>
                <p className="mt-1 max-w-xs text-xs text-hub-textSecondary">
                  Запустите задачу через мультиагентный оркестратор, чтобы
                  видеть live-логи ConPTY и git diff прямо здесь.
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
                {/* Run & Task Selectors */}
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {runOptions.length > 0 && activeRun && (
                    <div className="min-w-[160px] flex-1">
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
                    <div className="min-w-[150px] flex-1">
                      <GlassSelect
                        ariaLabel="Выбор задачи DAG"
                        value={selectedTask.id}
                        onChange={(val) => setManualTaskId(val)}
                        options={taskOptions}
                        size="sm"
                      />
                    </div>
                  )}
                </div>

                {codeTab === "terminal" ? (
                  <>
                    <div className="flex shrink-0 items-center justify-between gap-2">
                      <div className="glass-input flex min-w-0 flex-1 items-center gap-2 rounded-xl px-2.5 py-1.5">
                        <Search className="h-3.5 w-3.5 shrink-0 text-hub-textMuted" />
                        <input
                          type="text"
                          value={logFilter}
                          onChange={(e) => setLogFilter(e.target.value)}
                          placeholder="Фильтр вывода терминала..."
                          className="w-full bg-transparent text-xs text-hub-text placeholder:text-hub-textMuted focus:outline-none"
                        />
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5 text-[11px]">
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
                ) : (
                  <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden">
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
                      <div className="glass-inner-card max-h-36 shrink-0 overflow-y-auto rounded-2xl p-1.5">
                        <div className="space-y-1">
                          {changedFiles.map((file) => (
                            <div
                              key={file.path}
                              className="flex items-center justify-between gap-2 rounded-xl px-2.5 py-1 text-xs hover:bg-white/55"
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                <span
                                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${CHANGE_TYPE_BADGE[file.change_type]}`}
                                >
                                  {file.change_type}
                                </span>
                                <span className="truncate font-mono text-[11px] text-hub-text">
                                  {file.path}
                                </span>
                              </div>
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
                          ))}
                        </div>
                      </div>
                    )}

                    <div className="glass-code-surface min-h-0 flex-1 overflow-auto rounded-2xl p-3 text-xs">
                      {diffPatch.trim() ? (
                        <MarkdownRenderer
                          content={wrapAsCodeFence("diff", diffPatch)}
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center text-center text-hub-textMuted">
                          Патч изменений (diff) пока пуст для выбранной задачи
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
