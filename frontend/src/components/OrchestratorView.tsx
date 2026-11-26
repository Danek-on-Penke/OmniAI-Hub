/** Stage 4 Multi-Agent Code Orchestrator view: DAG graph, plan editor, live CLI/PTY console, Diff & Boundaries, HITL Merge Gate. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Code2,
  FileText,
  FolderGit2,
  GitBranch,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Trash2,
  Workflow,
  XCircle,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ApiError, type HubApiClient } from "../api/client";
import { useHubStore } from "../store/useHubStore";
import type {
  DagPlan,
  DagTaskSpec,
  DagTaskStatus,
  DagTaskStatusItem,
  OrchestratorDiffFile,
  OrchestratorRun,
  OrchestratorRunStatus,
  Project,
  ProviderModel,
  ProviderStatus,
} from "../types/api";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface OrchestratorViewProps {
  apiClient: HubApiClient;
  projects: Project[];
  activeProject: Project | null;
  providers: ProviderStatus[];
  runs: OrchestratorRun[];
  onSendPtyInput: (runId: string, dagTaskId: string, data: string) => boolean;
  onNavigateToProjects: () => void;
}

type InspectorTab = "terminal" | "diff" | "report";

interface EdgeCoordinate {
  id: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  completedUpstream: boolean;
  highlighted: boolean;
}

const ACTIVE_RUN_STATUSES = new Set<OrchestratorRunStatus>([
  "PLANNING",
  "CONTRACT_FREEZING",
  "EXECUTING",
  "VERIFYING",
  "MERGING",
]);

const TERMINAL_RUN_STATUSES = new Set<OrchestratorRunStatus>([
  "COMPLETED",
  "FAILED",
  "ROLLED_BACK",
  "CANCELLED",
]);

const RUN_STATUS_META: Record<
  OrchestratorRunStatus,
  { label: string; badgeClass: string }
> = {
  PLANNING: {
    label: "Планирование",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-200",
  },
  AWAITING_PLAN_APPROVAL: {
    label: "Ожидает утверждения плана (HITL)",
    badgeClass: "border-amber-500/50 bg-amber-500/15 text-amber-200",
  },
  CONTRACT_FREEZING: {
    label: "Фиксация контрактов",
    badgeClass: "border-sky-500/40 bg-sky-500/15 text-sky-200",
  },
  EXECUTING: {
    label: "Исполнение DAG",
    badgeClass: "border-indigo-500/50 bg-indigo-500/20 text-indigo-200",
  },
  VERIFYING: {
    label: "Верификация",
    badgeClass: "border-violet-500/40 bg-violet-500/15 text-violet-200",
  },
  AWAITING_MERGE_APPROVAL: {
    label: "Ожидает Merge (HITL)",
    badgeClass: "border-amber-500/50 bg-amber-500/20 text-amber-200",
  },
  MERGING: {
    label: "Слияние веток",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-200",
  },
  COMPLETED: {
    label: "Завершён",
    badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  },
  FAILED: {
    label: "Ошибка",
    badgeClass: "border-rose-500/40 bg-rose-500/15 text-rose-300",
  },
  ROLLED_BACK: {
    label: "Откачен",
    badgeClass: "border-orange-500/40 bg-orange-500/15 text-orange-200",
  },
  CANCELLED: {
    label: "Отменён",
    badgeClass: "border-slate-600 bg-slate-800/70 text-slate-300",
  },
};

const TASK_STATUS_META: Record<
  DagTaskStatus,
  { label: string; cardClass: string; badgeClass: string }
> = {
  PENDING: {
    label: "PENDING",
    cardClass: "border-hub-border bg-hub-bg/80",
    badgeClass: "bg-slate-800 text-slate-300 border-slate-700",
  },
  BLOCKED: {
    label: "BLOCKED",
    cardClass: "border-slate-700 bg-slate-900/60 opacity-85",
    badgeClass: "bg-slate-800 text-slate-400 border-slate-700",
  },
  WORKTREE_READY: {
    label: "WORKTREE",
    cardClass: "border-sky-500/40 bg-sky-500/5",
    badgeClass: "bg-sky-500/15 text-sky-200 border-sky-500/40",
  },
  RUNNING: {
    label: "RUNNING",
    cardClass: "border-indigo-500/70 bg-indigo-500/10",
    badgeClass: "bg-indigo-500/25 text-indigo-200 border-indigo-400/50",
  },
  VERIFYING: {
    label: "VERIFYING",
    cardClass: "border-violet-500/60 bg-violet-500/10",
    badgeClass: "bg-violet-500/20 text-violet-200 border-violet-400/50",
  },
  SELF_HEALING: {
    label: "HEALING",
    cardClass: "border-amber-500/60 bg-amber-500/10",
    badgeClass: "bg-amber-500/20 text-amber-200 border-amber-400/50",
  },
  COMPLETED: {
    label: "COMPLETED",
    cardClass: "border-emerald-500/50 bg-emerald-500/10",
    badgeClass: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  },
  FAILED: {
    label: "FAILED",
    cardClass: "border-rose-500/60 bg-rose-500/10",
    badgeClass: "bg-rose-500/20 text-rose-300 border-rose-500/40",
  },
  ESCALATED: {
    label: "ESCALATED",
    cardClass: "border-orange-500/60 bg-orange-500/10",
    badgeClass: "bg-orange-500/20 text-orange-200 border-orange-500/40",
  },
  SKIPPED: {
    label: "SKIPPED",
    cardClass: "border-slate-700 bg-slate-900/50",
    badgeClass: "bg-slate-800 text-slate-400 border-slate-700",
  },
};

function splitListInput(raw: string): string[] {
  return raw
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
}

function extractApiErrorMessages(err: unknown): string[] {
  if (err instanceof ApiError) {
    const detailsErrors = err.details?.errors;
    if (Array.isArray(detailsErrors)) {
      const items = detailsErrors.map((e) => String(e));
      if (items.length > 0) return items;
    }
    return [`${err.errorCode}: ${err.message}`];
  }
  if (err instanceof Error) {
    return [err.message];
  }
  return ["Неизвестная ошибка при обращении к оркестратору."];
}

function computeExecutionColumns(
  tasks: DagTaskStatusItem[],
  executionLevels: string[][],
): DagTaskStatusItem[][] {
  const byKey = new Map<string, DagTaskStatusItem>();
  for (const t of tasks) {
    byKey.set(t.task_key, t);
  }

  const columns: DagTaskStatusItem[][] = [];
  const placed = new Set<string>();

  for (const level of executionLevels) {
    const col: DagTaskStatusItem[] = [];
    for (const key of level) {
      const task = byKey.get(key);
      if (task && !placed.has(key)) {
        col.push(task);
        placed.add(key);
      }
    }
    if (col.length > 0) {
      columns.push(col);
    }
  }

  const unplaced = tasks.filter((t) => !placed.has(t.task_key));
  if (unplaced.length > 0) {
    columns.push(unplaced);
  }
  return columns;
}

function renderDiffLineClass(line: string): string {
  if (
    line.startsWith("diff --git") ||
    line.startsWith("index ") ||
    line.startsWith("--- ") ||
    line.startsWith("+++ ")
  ) {
    return "font-semibold text-slate-200 bg-slate-900/70";
  }
  if (line.startsWith("@@")) {
    return "text-sky-300 bg-sky-500/10";
  }
  if (line.startsWith("+")) {
    return "text-emerald-200 bg-emerald-500/15";
  }
  if (line.startsWith("-")) {
    return "text-rose-200 bg-rose-500/15";
  }
  return "text-slate-300";
}

const NON_PLANNER_MODEL_RE =
  /(flux|kling|tripo|stable[-_ ]?audio|elevenlabs|fish[-_ ]?(audio|speech)|f5[-_ ]?tts|gigaam|whisper|suno|gamma|comfyui|marp|slidev|runway|midjourney|dall[-_ ]?e|bge-m3|embed)/i;

function isPlannerCompatibleModel(
  provider: ProviderStatus,
  model: ProviderModel,
): boolean {
  if (provider.contour === "web_handoff") return false;
  if (model.latency_class === "async_media_job") return false;
  const mods = new Set(model.modalities.map((x) => x.toLowerCase()));
  const tags = new Set(model.role_tags.map((x) => x.toLowerCase()));
  if (mods.has("embedding") || tags.has("obsidian_embedding")) return false;
  if (
    mods.has("image_out") ||
    mods.has("video_out") ||
    mods.has("audio_out") ||
    mods.has("3d_out")
  ) {
    return false;
  }
  if (
    tags.has("presentations_local") ||
    tags.has("image_gen") ||
    tags.has("video_gen") ||
    tags.has("3d_gen") ||
    tags.has("tts") ||
    tags.has("stt_local")
  ) {
    return false;
  }
  const hasTextOrReasoning =
    mods.has("text") || mods.has("reasoning") || mods.has("code");
  if (!hasTextOrReasoning) return false;
  if (
    NON_PLANNER_MODEL_RE.test(model.id) ||
    NON_PLANNER_MODEL_RE.test(model.display_name) ||
    NON_PLANNER_MODEL_RE.test(provider.id)
  ) {
    return false;
  }
  return true;
}

export function OrchestratorView({
  apiClient,
  projects,
  activeProject,
  providers,
  runs,
  onSendPtyInput,
  onNavigateToProjects,
}: OrchestratorViewProps) {
  const queryClient = useQueryClient();
  const {
    activeOrchestratorRunId,
    setActiveOrchestratorRunId,
    orchestratorRunEvents,
    orchestratorTaskUpdates,
    orchestratorLogs,
    orchestratorExitCodes,
    hydrateTaskLogs,
  } = useHubStore();

  // Planner model options from enabled providers (text/reasoning only, no media generators)
  const plannerModelOptions = useMemo(() => {
    const opts: { id: string; label: string }[] = [];
    for (const p of providers) {
      if (!p.enabled) continue;
      for (const m of p.models) {
        if (!m.enabled || !isPlannerCompatibleModel(p, m)) continue;
        opts.push({
          id: m.id,
          label: `${p.display_name} · ${m.display_name}`,
        });
      }
    }
    if (!opts.some((o) => o.id === "mock/mock-reasoning")) {
      opts.unshift({
        id: "mock/mock-reasoning",
        label: "Mock · Reasoning (Offline)",
      });
    }
    return opts;
  }, [providers]);

  const cliProviderOptions = useMemo(() => {
    const cli = providers.filter(
      (p) => p.contour === "cli_agent_bridge" && p.enabled,
    );
    if (cli.length > 0) return cli;
    return [
      {
        id: "mock_cli",
        display_name: "Mock CLI Worker (Offline)",
      } as ProviderStatus,
    ];
  }, [providers]);

  // Selected project for new runs
  const [selectedProjectId, setSelectedProjectId] = useState<string>(
    activeProject?.id ?? projects[0]?.id ?? "",
  );
  useEffect(() => {
    if (activeProject?.id) {
      setSelectedProjectId(activeProject.id);
    } else if (!selectedProjectId && projects.length > 0) {
      setSelectedProjectId(projects[0].id);
    }
  }, [activeProject?.id, projects, selectedProjectId]);

  // Create run form state
  const [newPrompt, setNewPrompt] = useState("");
  const [plannerModelId, setPlannerModelId] = useState("mock/mock-reasoning");
  const [executionModeHint, setExecutionModeHint] = useState<
    "auto" | "multi_agent_orchestrator" | "single_cli_agent"
  >("auto");
  const [showNewRunForm, setShowNewRunForm] = useState(runs.length === 0);
  const [createErrors, setCreateErrors] = useState<string[]>([]);

  // Active run selection
  useEffect(() => {
    if (!activeOrchestratorRunId && runs.length > 0) {
      setActiveOrchestratorRunId(runs[0].id);
    } else if (
      activeOrchestratorRunId &&
      runs.length > 0 &&
      !runs.some((r) => r.id === activeOrchestratorRunId)
    ) {
      setActiveOrchestratorRunId(runs[0].id);
    }
  }, [activeOrchestratorRunId, runs, setActiveOrchestratorRunId]);

  const selectedRunSummary = useMemo(
    () => runs.find((r) => r.id === activeOrchestratorRunId) ?? null,
    [runs, activeOrchestratorRunId],
  );

  const runDetailQuery = useQuery({
    queryKey: ["orchestrator-run", activeOrchestratorRunId],
    queryFn: () => apiClient.getOrchestratorRun(activeOrchestratorRunId!),
    enabled: Boolean(activeOrchestratorRunId),
    refetchInterval: (query) => {
      const st =
        orchestratorRunEvents[activeOrchestratorRunId ?? ""]?.status ??
        query.state.data?.status;
      return st && ACTIVE_RUN_STATUSES.has(st) ? 2000 : false;
    },
  });

  const run = runDetailQuery.data ?? selectedRunSummary;
  const effectiveRunStatus: OrchestratorRunStatus | undefined = run
    ? (orchestratorRunEvents[run.id]?.status ?? run.status)
    : undefined;
  const liveRunMessage = run
    ? orchestratorRunEvents[run.id]?.message
    : undefined;

  // Selected task + inspector tab
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("terminal");

  useEffect(() => {
    if (!run || run.tasks.length === 0) {
      setSelectedTaskId(null);
      return;
    }
    if (!selectedTaskId || !run.tasks.some((t) => t.id === selectedTaskId)) {
      setSelectedTaskId(run.tasks[0].id);
    }
  }, [run, selectedTaskId]);

  const selectedTask = useMemo(() => {
    if (!run) return null;
    return (
      run.tasks.find((t) => t.id === selectedTaskId) ?? run.tasks[0] ?? null
    );
  }, [run, selectedTaskId]);

  // Effective task state combining REST payload + live WS task_update
  const getTaskLive = useCallback(
    (task: DagTaskStatusItem) => {
      const wsUpd = orchestratorTaskUpdates[task.id];
      const exitInfo = orchestratorExitCodes[task.id];
      return {
        status: wsUpd?.status ?? task.status,
        attemptCount: wsUpd?.attempt_count ?? task.attempt_count,
        boundaryOk: wsUpd?.boundary_ok ?? task.boundary_ok,
        boundaryViolations:
          wsUpd?.boundary_violations && wsUpd.boundary_violations.length > 0
            ? wsUpd.boundary_violations
            : task.boundary_violations,
        worktreePath: wsUpd?.worktree_path ?? task.worktree_path,
        branchName: wsUpd?.branch_name ?? task.branch_name,
        verificationSummary: wsUpd?.verification_summary,
        errorSummary: wsUpd?.error_summary ?? task.last_stderr,
        exitCode: exitInfo?.exitCode ?? task.exit_code,
        killedByTimeout: exitInfo?.killedByTimeout ?? false,
      };
    },
    [orchestratorTaskUpdates, orchestratorExitCodes],
  );

  const effectiveRunBoundaryOk = useMemo(() => {
    if (!run) return true;
    if (!run.boundary_ok) return false;
    return run.tasks.every((t) => getTaskLive(t).boundaryOk);
  }, [run, getTaskLive]);

  const selectedTaskLive = selectedTask ? getTaskLive(selectedTask) : null;

  // Hydrate PTY/CLI logs from REST when switching task or as task finishes
  const taskLogsQuery = useQuery({
    queryKey: [
      "orchestrator-task-logs",
      run?.id,
      selectedTask?.id,
      selectedTaskLive?.status,
    ],
    queryFn: () =>
      apiClient.getOrchestratorTaskLogs(run!.id, selectedTask!.id, 0, 2000),
    enabled: Boolean(run?.id && selectedTask?.id),
  });

  useEffect(() => {
    if (selectedTask?.id && taskLogsQuery.data?.items) {
      hydrateTaskLogs(selectedTask.id, taskLogsQuery.data.items);
    }
  }, [selectedTask?.id, taskLogsQuery.data, hydrateTaskLogs]);

  const terminalEntries = selectedTask
    ? (orchestratorLogs[selectedTask.id] ?? taskLogsQuery.data?.items ?? [])
    : [];

  // Terminal autoscroll & interactive stdin
  const [autoScrollTerminal, setAutoScrollTerminal] = useState(true);
  const [stdinValue, setStdinValue] = useState("");
  const [stdinFeedback, setStdinFeedback] = useState<string | null>(null);
  const terminalBottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (autoScrollTerminal && inspectorTab === "terminal") {
      terminalBottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [terminalEntries.length, autoScrollTerminal, inspectorTab]);

  // Plan editor draft when status === AWAITING_PLAN_APPROVAL
  const [draftPlan, setDraftPlan] = useState<DagPlan | null>(null);
  const [planDirty, setPlanDirty] = useState(false);
  const [planErrors, setPlanErrors] = useState<string[]>([]);
  const [actionErrors, setActionErrors] = useState<string[]>([]);
  const [updateAgentsMd, setUpdateAgentsMd] = useState(false);

  useEffect(() => {
    if (run?.dag_plan) {
      setDraftPlan(structuredClone(run.dag_plan));
      setPlanDirty(false);
      setPlanErrors([]);
    } else {
      setDraftPlan(null);
      setPlanDirty(false);
    }
  }, [run?.id, run?.updated_at, run?.dag_plan]);

  // DAG SVG layout computation
  const dagColumns = useMemo(() => {
    if (!run) return [];
    return computeExecutionColumns(run.tasks, run.execution_levels);
  }, [run]);

  const dagCanvasRef = useRef<HTMLDivElement | null>(null);
  const cardRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [edges, setEdges] = useState<EdgeCoordinate[]>([]);

  const recomputeEdges = useCallback(() => {
    const canvas = dagCanvasRef.current;
    if (!canvas || !run) {
      setEdges([]);
      return;
    }
    const canvasRect = canvas.getBoundingClientRect();
    const nextEdges: EdgeCoordinate[] = [];
    const statusByKey = new Map<string, DagTaskStatus>();
    for (const t of run.tasks) {
      statusByKey.set(t.task_key, getTaskLive(t).status);
    }
    const selectedKey = selectedTask?.task_key;

    for (const task of run.tasks) {
      const dstEl = cardRefs.current[task.task_key];
      if (!dstEl) continue;
      const dstRect = dstEl.getBoundingClientRect();
      for (const depKey of task.depends_on) {
        const srcEl = cardRefs.current[depKey];
        if (!srcEl) continue;
        const srcRect = srcEl.getBoundingClientRect();
        const x1 = srcRect.right - canvasRect.left;
        const y1 = srcRect.top + srcRect.height / 2 - canvasRect.top;
        const x2 = dstRect.left - canvasRect.left;
        const y2 = dstRect.top + dstRect.height / 2 - canvasRect.top;
        const upstreamStatus = statusByKey.get(depKey);
        nextEdges.push({
          id: `${depKey}->${task.task_key}`,
          x1,
          y1,
          x2,
          y2,
          completedUpstream: upstreamStatus === "COMPLETED",
          highlighted:
            Boolean(selectedKey) &&
            (selectedKey === task.task_key || selectedKey === depKey),
        });
      }
    }
    setEdges(nextEdges);
  }, [run, selectedTask?.task_key, getTaskLive]);

  useLayoutEffect(() => {
    recomputeEdges();
    const canvas = dagCanvasRef.current;
    if (!canvas || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      recomputeEdges();
    });
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [recomputeEdges, dagColumns]);

  // Mutations
  const invalidateRunQueries = useCallback(
    async (runId?: string) => {
      await queryClient.invalidateQueries({ queryKey: ["orchestrator-runs"] });
      if (runId) {
        await queryClient.invalidateQueries({
          queryKey: ["orchestrator-run", runId],
        });
      }
      await queryClient.invalidateQueries({ queryKey: ["approvals"] });
      await queryClient.invalidateQueries({ queryKey: ["audit"] });
    },
    [queryClient],
  );

  const createRunMutation = useMutation({
    mutationFn: () =>
      apiClient.createOrchestratorRun({
        project_id: selectedProjectId,
        prompt: newPrompt.trim(),
        planner_model_id: plannerModelId || "mock/mock-reasoning",
        execution_mode_hint:
          executionModeHint === "auto" ? null : executionModeHint,
      }),
    onSuccess: async (created) => {
      setCreateErrors([]);
      setNewPrompt("");
      setShowNewRunForm(false);
      setActiveOrchestratorRunId(created.id);
      if (created.tasks.length > 0) {
        setSelectedTaskId(created.tasks[0].id);
      }
      await invalidateRunQueries(created.id);
    },
    onError: (err) => {
      setCreateErrors(extractApiErrorMessages(err));
    },
  });

  const savePlanMutation = useMutation({
    mutationFn: async (plan: DagPlan) =>
      apiClient.updateOrchestratorPlan(run!.id, {
        goal_summary: plan.goal_summary,
        contract_freeze_steps: plan.contract_freeze_steps,
        tasks: plan.tasks,
        post_merge_verification_commands: plan.post_merge_verification_commands,
      }),
    onSuccess: async (updated) => {
      setPlanErrors([]);
      setPlanDirty(false);
      await invalidateRunQueries(updated.id);
    },
    onError: (err) => {
      setPlanErrors(extractApiErrorMessages(err));
    },
  });

  const approveRunMutation = useMutation({
    mutationFn: async () => {
      if (!run) throw new Error("Нет активного прогона.");
      if (planDirty && draftPlan) {
        await apiClient.updateOrchestratorPlan(run.id, {
          goal_summary: draftPlan.goal_summary,
          contract_freeze_steps: draftPlan.contract_freeze_steps,
          tasks: draftPlan.tasks,
          post_merge_verification_commands:
            draftPlan.post_merge_verification_commands,
        });
      }
      return apiClient.approveOrchestratorRun(run.id, {});
    },
    onSuccess: async (updated) => {
      setPlanErrors([]);
      setActionErrors([]);
      setPlanDirty(false);
      await invalidateRunQueries(updated.id);
    },
    onError: (err) => {
      const msgs = extractApiErrorMessages(err);
      setPlanErrors(msgs);
      setActionErrors(msgs);
    },
  });

  const mergeRunMutation = useMutation({
    mutationFn: () =>
      apiClient.mergeOrchestratorRun(run!.id, {
        approval_id: run?.merge_approval_id ?? null,
        update_agents_md: updateAgentsMd,
      }),
    onSuccess: async (updated) => {
      setActionErrors([]);
      await invalidateRunQueries(updated.id);
    },
    onError: (err) => {
      setActionErrors(extractApiErrorMessages(err));
    },
  });

  const rollbackRunMutation = useMutation({
    mutationFn: () =>
      apiClient.rollbackOrchestratorRun(run!.id, {
        reason: "Отменено пользователем из UI Оркестратора",
        cleanup_worktrees: true,
      }),
    onSuccess: async (updated) => {
      setActionErrors([]);
      await invalidateRunQueries(updated.id);
    },
    onError: (err) => {
      setActionErrors(extractApiErrorMessages(err));
    },
  });

  const cleanupRunMutation = useMutation({
    mutationFn: () => apiClient.cleanupOrchestratorRun(run!.id),
    onSuccess: async (updated) => {
      setActionErrors([]);
      await invalidateRunQueries(updated.id);
    },
    onError: (err) => {
      setActionErrors(extractApiErrorMessages(err));
    },
  });

  const isMutatingRun =
    approveRunMutation.isPending ||
    mergeRunMutation.isPending ||
    rollbackRunMutation.isPending ||
    cleanupRunMutation.isPending;

  // Draft task field updaters
  const updateDraftTask = (
    taskKey: string,
    patch: Partial<DagTaskSpec>,
  ) => {
    setDraftPlan((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        tasks: prev.tasks.map((t) =>
          t.task_key === taskKey ? { ...t, ...patch } : t,
        ),
      };
    });
    setPlanDirty(true);
  };

  // Combine diff & changed_files from selectedTask or matching worktree
  const selectedWorktree = useMemo(() => {
    if (!run || !selectedTask) return null;
    return (
      run.worktrees.find((w) => w.dag_task_id === selectedTask.id) ?? null
    );
  }, [run, selectedTask]);

  const effectiveChangedFiles: OrchestratorDiffFile[] = useMemo(() => {
    if (!selectedTask) return [];
    if (selectedTask.changed_files.length > 0) {
      return selectedTask.changed_files;
    }
    return selectedWorktree?.changed_files ?? [];
  }, [selectedTask, selectedWorktree]);

  const effectiveDiffPatch = useMemo(() => {
    if (!selectedTask) return "";
    if (selectedTask.diff_patch) return selectedTask.diff_patch;
    return selectedWorktree?.diff_patch ?? "";
  }, [selectedTask, selectedWorktree]);

  const canMerge =
    effectiveRunStatus === "AWAITING_MERGE_APPROVAL" && effectiveRunBoundaryOk;
  const canRollback =
    Boolean(run) &&
    effectiveRunStatus !== "ROLLED_BACK" &&
    effectiveRunStatus !== "CANCELLED";
  const hasCleanupableWorktrees = Boolean(
    run?.worktrees.some(
      (w) =>
        w.status === "ACTIVE" ||
        w.status === "PENDING_CLEANUP" ||
        w.pending_cleanup,
    ),
  );

  const handleSendStdin = (e: React.FormEvent) => {
    e.preventDefault();
    if (!run || !selectedTask || !stdinValue) return;
    const ok = onSendPtyInput(run.id, selectedTask.id, `${stdinValue}\n`);
    if (ok) {
      setStdinValue("");
      setStdinFeedback(null);
    } else {
      setStdinFeedback("WebSocket не подключён — ввод не отправлен.");
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-hub-bg">
      {/* Top Toolbar: Runs selector + New Run toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hub-border bg-hub-surface px-4 py-2.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-white">
            <Workflow className="h-4 w-4 text-hub-accent" />
            <span>Оркестратор кода</span>
          </div>

          <select
            value={activeOrchestratorRunId ?? ""}
            onChange={(e) => {
              setActiveOrchestratorRunId(e.target.value || null);
              setActionErrors([]);
            }}
            aria-label="Выбор DAG-прогона"
            className="max-w-[340px] rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-200 focus:border-hub-accent focus:outline-none"
          >
            {runs.length === 0 ? (
              <option value="">Нет запусков DAG</option>
            ) : (
              runs.map((r) => {
                const st = orchestratorRunEvents[r.id]?.status ?? r.status;
                return (
                  <option key={r.id} value={r.id}>
                    [{st}] {r.goal_summary.slice(0, 48)}
                  </option>
                );
              })
            )}
          </select>

          <button
            type="button"
            onClick={() => void invalidateRunQueries(run?.id)}
            title="Обновить список и состояние DAG"
            className="inline-flex items-center gap-1 rounded-lg border border-hub-border bg-hub-bg px-2 py-1.5 text-xs text-slate-300 transition hover:border-slate-500 hover:text-white"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          onClick={() => setShowNewRunForm((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>{showNewRunForm ? "Скрыть форму" : "Новый DAG-прогон"}</span>
        </button>
      </div>

      {/* Collapsible New Run Panel */}
      {showNewRunForm && (
        <div className="border-b border-hub-border bg-hub-elevated/40 px-4 py-3">
          {projects.length === 0 ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2.5 text-xs text-amber-200">
              <span>
                Для запуска оркестратора нужен хотя бы один Git-проект с
                включённым локальным путём.
              </span>
              <button
                type="button"
                onClick={onNavigateToProjects}
                className="inline-flex items-center gap-1.5 rounded-md bg-amber-500 px-2.5 py-1 font-medium text-slate-950 hover:bg-amber-400"
              >
                <FolderGit2 className="h-3.5 w-3.5" />
                <span>Открыть Проекты</span>
              </button>
            </div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!selectedProjectId || !newPrompt.trim()) return;
                createRunMutation.mutate();
              }}
              className="space-y-2.5"
            >
              <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Проект (Git repository)
                  </label>
                  <select
                    value={selectedProjectId}
                    onChange={(e) => setSelectedProjectId(e.target.value)}
                    className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-200 focus:border-hub-accent focus:outline-none"
                  >
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.default_branch})
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Модель планировщика DAG
                  </label>
                  <select
                    value={plannerModelId}
                    onChange={(e) => setPlannerModelId(e.target.value)}
                    className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-200 focus:border-hub-accent focus:outline-none"
                  >
                    {plannerModelOptions.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-slate-400">
                    Режим исполнения
                  </label>
                  <select
                    value={executionModeHint}
                    onChange={(e) =>
                      setExecutionModeHint(
                        e.target.value as
                          | "auto"
                          | "multi_agent_orchestrator"
                          | "single_cli_agent",
                      )
                    }
                    className="w-full rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-xs text-slate-200 focus:border-hub-accent focus:outline-none"
                  >
                    <option value="auto">Авто (DAG по сложности)</option>
                    <option value="multi_agent_orchestrator">
                      Мультиагентный DAG (parallel worktrees)
                    </option>
                    <option value="single_cli_agent">
                      Один CLI-воркер (1 worktree)
                    </option>
                  </select>
                </div>
              </div>

              <div className="flex flex-col gap-2 md:flex-row">
                <textarea
                  rows={2}
                  value={newPrompt}
                  onChange={(e) => setNewPrompt(e.target.value)}
                  placeholder="Опишите задачу разработки (например: «Реализовать два независимых модуля A и B с тестами в проекте»)..."
                  className="min-w-0 flex-1 rounded-lg border border-hub-border bg-hub-bg px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-hub-accent focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={
                    createRunMutation.isPending ||
                    !selectedProjectId ||
                    !newPrompt.trim()
                  }
                  className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-hub-accent px-4 py-2 text-xs font-semibold text-white transition hover:bg-hub-accentHover disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {createRunMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Play className="h-3.5 w-3.5" />
                  )}
                  <span>Создать план (DAG)</span>
                </button>
              </div>

              {createErrors.length > 0 && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                  {createErrors.map((err, i) => (
                    <div key={i}>{err}</div>
                  ))}
                </div>
              )}
            </form>
          )}
        </div>
      )}

      {/* Main Content */}
      {!run ? (
        <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
          <Workflow className="mb-3 h-10 w-10 text-slate-600" />
          <h2 className="text-base font-semibold text-slate-200">
            Нет активного DAG-прогона
          </h2>
          <p className="mt-1 max-w-md text-xs text-slate-400">
            Создайте новый DAG-прогон выше или выберите проект во вкладке
            «Память → Проекты», чтобы разбить задачу на параллельные
            git worktree-ветки с изоляцией границ и HITL Merge Gate.
          </p>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {/* Run Status & HITL Control Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hub-border bg-hub-surface/70 px-4 py-2.5">
            <div className="min-w-0 flex-1 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                {effectiveRunStatus && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${RUN_STATUS_META[effectiveRunStatus].badgeClass}`}
                  >
                    {ACTIVE_RUN_STATUSES.has(effectiveRunStatus) && (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    )}
                    <span>{RUN_STATUS_META[effectiveRunStatus].label}</span>
                  </span>
                )}

                {effectiveRunBoundaryOk ? (
                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                    <ShieldCheck className="h-3 w-3" />
                    <span>Границы OK</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full border border-rose-500/50 bg-rose-500/15 px-2 py-0.5 text-[11px] font-semibold text-rose-200">
                    <ShieldAlert className="h-3 w-3" />
                    <span>PATH_BOUNDARY_VIOLATION</span>
                  </span>
                )}

                <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-400">
                  <GitBranch className="h-3 w-3" />
                  <span>{run.base_branch}</span>
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  tag: {run.rollback_tag}
                </span>
              </div>

              <div className="truncate text-xs font-medium text-slate-100">
                {run.goal_summary}
              </div>
              {liveRunMessage && (
                <div className="truncate text-[11px] text-sky-300">
                  {liveRunMessage}
                </div>
              )}
            </div>

            {/* Action Buttons */}
            <div className="flex flex-wrap items-center gap-2">
              {effectiveRunStatus === "AWAITING_MERGE_APPROVAL" && (
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-2.5 py-1.5 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={updateAgentsMd}
                    onChange={(e) => setUpdateAgentsMd(e.target.checked)}
                    className="accent-hub-accent"
                  />
                  <span>Обновить AGENTS.md</span>
                </label>
              )}

              <button
                type="button"
                disabled={!canMerge || isMutatingRun}
                onClick={() => mergeRunMutation.mutate()}
                title={
                  effectiveRunStatus !== "AWAITING_MERGE_APPROVAL"
                    ? "Merge доступен только в статусе AWAITING_MERGE_APPROVAL"
                    : !effectiveRunBoundaryOk
                      ? "Merge заблокирован из-за нарушения границ allowed_paths"
                      : "Утвердить слияние worktree-веток в целевую ветку"
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:bg-slate-800 disabled:text-slate-500"
              >
                {mergeRunMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5" />
                )}
                <span>Подтвердить Merge (HITL)</span>
              </button>

              {canRollback && (
                <button
                  type="button"
                  disabled={isMutatingRun}
                  onClick={() => rollbackRunMutation.mutate()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/25 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {rollbackRunMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RotateCcw className="h-3.5 w-3.5" />
                  )}
                  <span>Отменить (Abort & Rollback)</span>
                </button>
              )}

              {hasCleanupableWorktrees &&
                !ACTIVE_RUN_STATUSES.has(effectiveRunStatus ?? "FAILED") && (
                  <button
                    type="button"
                    disabled={isMutatingRun}
                    onClick={() => cleanupRunMutation.mutate()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-50"
                  >
                    {cleanupRunMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="h-3.5 w-3.5" />
                    )}
                    <span>Очистить worktrees</span>
                  </button>
                )}
            </div>
          </div>

          {!effectiveRunBoundaryOk && (
            <div className="flex items-start gap-2 border-b border-rose-500/40 bg-rose-500/15 px-4 py-2 text-xs text-rose-200">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <div>
                <div className="font-semibold">
                  Слияние заблокировано: обнаружено нарушение границ{" "}
                  <code>allowed_paths</code>!
                </div>
                {run.boundary_violations.length > 0 && (
                  <ul className="mt-1 list-disc pl-4 font-mono text-[11px]">
                    {run.boundary_violations.map((v, i) => (
                      <li key={i}>{v}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {actionErrors.length > 0 && (
            <div className="border-b border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
              {actionErrors.map((e, i) => (
                <div key={i}>{e}</div>
              ))}
            </div>
          )}

          {/* Split Workspace: Left DAG + Plan Editor | Right Inspector */}
          <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12">
            {/* Left column: DAG Graph & Pre-approval Editor */}
            <div className="flex min-h-0 flex-col overflow-y-auto border-b border-hub-border lg:col-span-6 lg:border-b-0 lg:border-r">
              {/* Interactive DAG Graph Canvas */}
              <div className="border-b border-hub-border bg-hub-bg/60 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Граф исполнения (DAG · уровни {dagColumns.length})
                  </div>
                  <div className="text-[11px] text-slate-500">
                    Узлов: {run.tasks.length} · Worktrees:{" "}
                    {run.worktrees.length}
                  </div>
                </div>

                <div className="overflow-x-auto rounded-xl border border-hub-border bg-hub-surface/60 p-4">
                  <div ref={dagCanvasRef} className="relative min-w-max">
                    {/* SVG dependency edges overlay */}
                    <svg
                      className="pointer-events-none absolute inset-0 h-full w-full"
                      aria-hidden="true"
                    >
                      <defs>
                        <marker
                          id="dag-arrow"
                          viewBox="0 0 10 10"
                          refX="8"
                          refY="5"
                          markerWidth="6"
                          markerHeight="6"
                          orient="auto-start-reverse"
                        >
                          <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
                        </marker>
                        <marker
                          id="dag-arrow-active"
                          viewBox="0 0 10 10"
                          refX="8"
                          refY="5"
                          markerWidth="6"
                          markerHeight="6"
                          orient="auto-start-reverse"
                        >
                          <path d="M 0 1 L 10 5 L 0 9 z" fill="#6366f1" />
                        </marker>
                      </defs>
                      {edges.map((edge) => {
                        const dx = Math.max(24, (edge.x2 - edge.x1) * 0.5);
                        const d = `M ${edge.x1} ${edge.y1} C ${edge.x1 + dx} ${edge.y1}, ${edge.x2 - dx} ${edge.y2}, ${edge.x2} ${edge.y2}`;
                        return (
                          <path
                            key={edge.id}
                            d={d}
                            fill="none"
                            stroke={
                              edge.highlighted
                                ? "#818cf8"
                                : edge.completedUpstream
                                  ? "#10b981"
                                  : "#475569"
                            }
                            strokeWidth={edge.highlighted ? 2.2 : 1.5}
                            strokeDasharray={
                              edge.completedUpstream ? undefined : "4 3"
                            }
                            markerEnd={
                              edge.highlighted
                                ? "url(#dag-arrow-active)"
                                : "url(#dag-arrow)"
                            }
                          />
                        );
                      })}
                    </svg>

                    <div className="relative z-10 flex items-start gap-8">
                      {dagColumns.map((col, colIdx) => (
                        <div key={colIdx} className="flex flex-col gap-3">
                          <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                            Уровень {colIdx + 1}
                          </div>
                          {col.map((task) => {
                            const live = getTaskLive(task);
                            const meta = TASK_STATUS_META[live.status];
                            const isSelected = selectedTask?.id === task.id;
                            return (
                              <button
                                key={task.id}
                                type="button"
                                ref={(el) => {
                                  cardRefs.current[task.task_key] = el;
                                }}
                                onClick={() => setSelectedTaskId(task.id)}
                                className={`w-60 rounded-xl border p-3 text-left transition ${meta.cardClass} ${
                                  isSelected
                                    ? "ring-2 ring-hub-accent ring-offset-2 ring-offset-hub-bg"
                                    : "hover:border-slate-500"
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="truncate font-mono text-[11px] font-semibold text-slate-200">
                                    {task.task_key}
                                  </span>
                                  <span
                                    className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${meta.badgeClass}`}
                                  >
                                    {(live.status === "RUNNING" ||
                                      live.status === "VERIFYING" ||
                                      live.status === "SELF_HEALING") && (
                                      <Loader2 className="h-2.5 w-2.5 animate-spin" />
                                    )}
                                    {live.status === "COMPLETED" && (
                                      <CheckCircle2 className="h-2.5 w-2.5" />
                                    )}
                                    {live.status === "FAILED" && (
                                      <XCircle className="h-2.5 w-2.5" />
                                    )}
                                    {live.status === "PENDING" && (
                                      <Clock className="h-2.5 w-2.5" />
                                    )}
                                    <span>{meta.label}</span>
                                  </span>
                                </div>

                                <div className="mt-1 line-clamp-2 text-xs font-medium text-white">
                                  {task.title}
                                </div>

                                <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-400">
                                  <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-slate-300">
                                    {task.assigned_provider_id}
                                  </span>
                                  <span>
                                    Попытка {live.attemptCount}/
                                    {task.max_attempts}
                                  </span>
                                  {!live.boundaryOk && (
                                    <span className="inline-flex items-center gap-0.5 rounded bg-rose-500/20 px-1.5 py-0.5 font-semibold text-rose-300">
                                      <AlertTriangle className="h-2.5 w-2.5" />
                                      Границы!
                                    </span>
                                  )}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {/* Pre-start Plan Approval & Editor */}
              {effectiveRunStatus === "AWAITING_PLAN_APPROVAL" && draftPlan && (
                <div className="space-y-3 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3">
                    <div>
                      <div className="text-xs font-semibold text-amber-200">
                        Редактор плана перед запуском (HITL)
                      </div>
                      <div className="text-[11px] text-amber-200/80">
                        Проверьте или скорректируйте{" "}
                        <code>allowed_paths</code>, провайдеров и зависимости{" "}
                        <code>depends_on</code>, затем утвердите план.
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={
                          !planDirty ||
                          savePlanMutation.isPending ||
                          approveRunMutation.isPending
                        }
                        onClick={() => savePlanMutation.mutate(draftPlan)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-slate-500 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {savePlanMutation.isPending ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Save className="h-3.5 w-3.5" />
                        )}
                        <span>Сохранить план</span>
                      </button>

                      <button
                        type="button"
                        disabled={
                          approveRunMutation.isPending ||
                          savePlanMutation.isPending
                        }
                        onClick={() => approveRunMutation.mutate()}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-amber-400 disabled:opacity-50"
                      >
                        {approveRunMutation.isPending ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Play className="h-3.5 w-3.5" />
                        )}
                        <span>Утвердить план и запустить</span>
                      </button>
                    </div>
                  </div>

                  {planErrors.length > 0 && (
                    <div className="rounded-xl border border-rose-500/50 bg-rose-500/15 p-3 text-xs text-rose-200">
                      <div className="mb-1 font-semibold">
                        Ошибки валидации DAG-плана:
                      </div>
                      <ul className="list-disc space-y-0.5 pl-4 font-mono text-[11px]">
                        {planErrors.map((err, i) => (
                          <li key={i}>{err}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div>
                    <label className="mb-1 block text-[11px] font-medium text-slate-400">
                      Общая цель прогона (goal_summary)
                    </label>
                    <input
                      type="text"
                      value={draftPlan.goal_summary}
                      onChange={(e) => {
                        setDraftPlan({
                          ...draftPlan,
                          goal_summary: e.target.value,
                        });
                        setPlanDirty(true);
                      }}
                      className="w-full rounded-lg border border-hub-border bg-hub-bg px-3 py-1.5 text-xs text-slate-100 focus:border-hub-accent focus:outline-none"
                    />
                  </div>

                  <div className="space-y-3">
                    {draftPlan.tasks.map((taskSpec) => (
                      <div
                        key={taskSpec.task_key}
                        className="space-y-2 rounded-xl border border-hub-border bg-hub-surface p-3"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono text-xs font-semibold text-hub-accent">
                            {taskSpec.task_key}
                          </span>
                          <select
                            value={taskSpec.assigned_provider_id}
                            onChange={(e) =>
                              updateDraftTask(taskSpec.task_key, {
                                assigned_provider_id: e.target.value,
                              })
                            }
                            aria-label={`Провайдер для ${taskSpec.task_key}`}
                            className="rounded-md border border-hub-border bg-hub-bg px-2 py-1 text-[11px] text-slate-200"
                          >
                            {cliProviderOptions.map((p) => (
                              <option key={p.id} value={p.id}>
                                {p.display_name} ({p.id})
                              </option>
                            ))}
                            {!cliProviderOptions.some(
                              (p) => p.id === taskSpec.assigned_provider_id,
                            ) && (
                              <option value={taskSpec.assigned_provider_id}>
                                {taskSpec.assigned_provider_id}
                              </option>
                            )}
                          </select>
                        </div>

                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          <div>
                            <label className="mb-1 block text-[10px] text-slate-400">
                              Заголовок
                            </label>
                            <input
                              type="text"
                              value={taskSpec.title}
                              onChange={(e) =>
                                updateDraftTask(taskSpec.task_key, {
                                  title: e.target.value,
                                })
                              }
                              className="w-full rounded-md border border-hub-border bg-hub-bg px-2 py-1 text-xs text-slate-100"
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-[10px] text-slate-400">
                              Зависимости (depends_on, через запятую)
                            </label>
                            <input
                              type="text"
                              value={taskSpec.depends_on.join(", ")}
                              onChange={(e) =>
                                updateDraftTask(taskSpec.task_key, {
                                  depends_on: splitListInput(e.target.value),
                                })
                              }
                              placeholder="например: task_a"
                              className="w-full rounded-md border border-hub-border bg-hub-bg px-2 py-1 font-mono text-xs text-slate-100"
                            />
                          </div>
                        </div>

                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          <div>
                            <label className="mb-1 block text-[10px] text-slate-400">
                              Разрешённые пути (allowed_paths)
                            </label>
                            <textarea
                              rows={2}
                              value={taskSpec.allowed_paths.join("\n")}
                              onChange={(e) =>
                                updateDraftTask(taskSpec.task_key, {
                                  allowed_paths: splitListInput(e.target.value),
                                })
                              }
                              className="w-full rounded-md border border-hub-border bg-hub-bg px-2 py-1 font-mono text-[11px] text-emerald-200"
                            />
                          </div>
                          <div>
                            <label className="mb-1 block text-[10px] text-slate-400">
                              Запрещённые пути (forbidden_paths)
                            </label>
                            <textarea
                              rows={2}
                              value={taskSpec.forbidden_paths.join("\n")}
                              onChange={(e) =>
                                updateDraftTask(taskSpec.task_key, {
                                  forbidden_paths: splitListInput(
                                    e.target.value,
                                  ),
                                })
                              }
                              className="w-full rounded-md border border-hub-border bg-hub-bg px-2 py-1 font-mono text-[11px] text-rose-200"
                            />
                          </div>
                        </div>

                        <div>
                          <label className="mb-1 block text-[10px] text-slate-400">
                            Команды верификации (verification_commands)
                          </label>
                          <input
                            type="text"
                            value={taskSpec.verification_commands.join(", ")}
                            onChange={(e) =>
                              updateDraftTask(taskSpec.task_key, {
                                verification_commands: splitListInput(
                                  e.target.value,
                                ),
                              })
                            }
                            className="w-full rounded-md border border-hub-border bg-hub-bg px-2 py-1 font-mono text-[11px] text-slate-200"
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Run Summary Card once executed / finished */}
              {effectiveRunStatus &&
                TERMINAL_RUN_STATUSES.has(effectiveRunStatus) &&
                run.summary_report_md && (
                  <div className="p-4">
                    <div className="rounded-xl border border-hub-border bg-hub-surface p-3">
                      <div className="mb-2 text-xs font-semibold text-slate-200">
                        Сводка прогона
                      </div>
                      <MarkdownRenderer content={run.summary_report_md} />
                    </div>
                  </div>
                )}
            </div>

            {/* Right column: 3-Tab Task Inspector */}
            <div className="flex min-h-0 flex-col overflow-hidden bg-hub-surface/40 lg:col-span-6">
              {selectedTask && selectedTaskLive ? (
                <>
                  {/* Selected Task Header */}
                  <div className="border-b border-hub-border bg-hub-surface px-4 py-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs font-semibold text-hub-accent">
                            {selectedTask.task_key}
                          </span>
                          <span className="truncate text-xs font-semibold text-white">
                            {selectedTask.title}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[10px] text-slate-400">
                          {selectedTaskLive.branchName && (
                            <span>ветка: {selectedTaskLive.branchName}</span>
                          )}
                          {selectedTaskLive.exitCode !== null &&
                            selectedTaskLive.exitCode !== undefined && (
                              <span
                                className={
                                  selectedTaskLive.exitCode === 0
                                    ? "text-emerald-300"
                                    : "text-rose-300"
                                }
                              >
                                exit: {selectedTaskLive.exitCode}
                              </span>
                            )}
                          <span>
                            allowed: {selectedTask.allowed_paths.join(", ")}
                          </span>
                        </div>
                      </div>

                      {/* Inspector Tabs */}
                      <div className="flex items-center gap-1 rounded-lg border border-hub-border bg-hub-bg p-0.5">
                        <button
                          type="button"
                          onClick={() => setInspectorTab("terminal")}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                            inspectorTab === "terminal"
                              ? "bg-hub-accent text-white"
                              : "text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          <Terminal className="h-3.5 w-3.5" />
                          <span>Терминал</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setInspectorTab("diff")}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                            inspectorTab === "diff"
                              ? "bg-hub-accent text-white"
                              : "text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          <Code2 className="h-3.5 w-3.5" />
                          <span>Diff & Границы</span>
                          {!selectedTaskLive.boundaryOk && (
                            <span className="h-2 w-2 rounded-full bg-rose-400" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => setInspectorTab("report")}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                            inspectorTab === "report"
                              ? "bg-hub-accent text-white"
                              : "text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          <FileText className="h-3.5 w-3.5" />
                          <span>Отчёт</span>
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* Inspector Body */}
                  {inspectorTab === "terminal" && (
                    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                      <div className="flex items-center justify-between border-b border-hub-border/60 bg-slate-950/70 px-4 py-1.5 text-[11px] text-slate-400">
                        <span>
                          CLI / ConPTY поток ({terminalEntries.length} строк)
                        </span>
                        <label className="inline-flex cursor-pointer items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={autoScrollTerminal}
                            onChange={(e) =>
                              setAutoScrollTerminal(e.target.checked)
                            }
                            className="accent-hub-accent"
                          />
                          <span>Автопрокрутка</span>
                        </label>
                      </div>

                      <div className="min-h-0 flex-1 overflow-y-auto bg-slate-950 p-3 font-mono text-xs leading-relaxed">
                        {terminalEntries.length === 0 ? (
                          <div className="text-slate-500">
                            Вывод CLI/PTY пока отсутствует. После запуска DAG
                            строки stdout/stderr появятся здесь в реальном
                            времени.
                          </div>
                        ) : (
                          terminalEntries.map((entry, idx) => (
                            <div
                              key={`${entry.line_no}-${idx}`}
                              className={`whitespace-pre-wrap break-words ${
                                entry.stream === "stderr"
                                  ? "text-rose-300"
                                  : entry.stream === "system"
                                    ? "text-amber-300"
                                    : "text-emerald-100"
                              }`}
                            >
                              <span className="mr-2 select-none text-[10px] text-slate-600">
                                {String(entry.line_no).padStart(3, "0")}
                              </span>
                              <span>{entry.chunk_utf8}</span>
                              {entry.redacted && (
                                <span className="ml-2 rounded bg-amber-500/20 px-1 text-[10px] text-amber-300">
                                  REDACTED
                                </span>
                              )}
                            </div>
                          ))
                        )}
                        <div ref={terminalBottomRef} />
                      </div>

                      {/* Stdin Form */}
                      <form
                        onSubmit={handleSendStdin}
                        className="flex items-center gap-2 border-t border-hub-border bg-hub-surface px-3 py-2"
                      >
                        <input
                          type="text"
                          value={stdinValue}
                          onChange={(e) => setStdinValue(e.target.value)}
                          placeholder={
                            selectedTaskLive.status === "RUNNING" ||
                            selectedTaskLive.status === "SELF_HEALING"
                              ? "Отправить ввод в stdin (Enter)..."
                              : `stdin (задача в статусе ${selectedTaskLive.status})`
                          }
                          className="min-w-0 flex-1 rounded-lg border border-hub-border bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-hub-accent focus:outline-none"
                        />
                        <button
                          type="submit"
                          disabled={!stdinValue}
                          className="inline-flex items-center gap-1 rounded-lg bg-hub-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-hub-accentHover disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <Send className="h-3.5 w-3.5" />
                          <span>Отправить</span>
                        </button>
                      </form>
                      {stdinFeedback && (
                        <div className="bg-rose-500/10 px-3 py-1 text-[11px] text-rose-300">
                          {stdinFeedback}
                        </div>
                      )}
                    </div>
                  )}

                  {inspectorTab === "diff" && (
                    <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
                      {(!selectedTaskLive.boundaryOk ||
                        selectedTaskLive.boundaryViolations.length > 0) && (
                        <div className="rounded-xl border border-rose-500/50 bg-rose-500/15 p-3 text-xs text-rose-200">
                          <div className="flex items-center gap-1.5 font-semibold">
                            <ShieldAlert className="h-4 w-4 text-rose-400" />
                            <span>
                              Нарушение границ allowed_paths (
                              PATH_BOUNDARY_VIOLATION)
                            </span>
                          </div>
                          <ul className="mt-1.5 list-disc space-y-0.5 pl-5 font-mono text-[11px]">
                            {selectedTaskLive.boundaryViolations.map(
                              (v, idx) => (
                                <li key={idx}>{v}</li>
                              ),
                            )}
                          </ul>
                        </div>
                      )}

                      <div>
                        <div className="mb-2 text-xs font-semibold text-slate-300">
                          Изменённые файлы ({effectiveChangedFiles.length})
                        </div>
                        {effectiveChangedFiles.length === 0 ? (
                          <div className="rounded-lg border border-dashed border-hub-border p-3 text-xs text-slate-500">
                            Пока нет зафиксированных изменений в worktree.
                          </div>
                        ) : (
                          <div className="space-y-1.5">
                            {effectiveChangedFiles.map((f, idx) => (
                              <div
                                key={`${f.path}-${idx}`}
                                className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-1.5 text-xs ${
                                  f.within_allowed_paths
                                    ? "border-hub-border bg-hub-bg"
                                    : "border-rose-500/50 bg-rose-500/10"
                                }`}
                              >
                                <div className="flex min-w-0 items-center gap-2 font-mono">
                                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-bold text-slate-200">
                                    {f.change_type}
                                  </span>
                                  <span className="truncate text-slate-100">
                                    {f.path}
                                  </span>
                                </div>

                                <div className="flex items-center gap-2 text-[11px]">
                                  <span className="font-mono text-emerald-300">
                                    +{f.insertions}
                                  </span>
                                  <span className="font-mono text-rose-300">
                                    -{f.deletions}
                                  </span>
                                  {f.within_allowed_paths ? (
                                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                                      OK
                                    </span>
                                  ) : (
                                    <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-rose-200">
                                      {f.violation_reason ?? "OUT_OF_BOUNDS"}
                                    </span>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div>
                        <div className="mb-2 text-xs font-semibold text-slate-300">
                          Patch Diff
                        </div>
                        {!effectiveDiffPatch ? (
                          <div className="rounded-lg border border-dashed border-hub-border p-3 text-xs text-slate-500">
                            Diff-патч пуст.
                          </div>
                        ) : (
                          <pre className="overflow-x-auto rounded-xl border border-hub-border bg-slate-950 p-3 font-mono text-[11px] leading-5">
                            {effectiveDiffPatch.split("\n").map((line, i) => (
                              <div
                                key={i}
                                className={`px-1.5 ${renderDiffLineClass(line)}`}
                              >
                                {line || " "}
                              </div>
                            ))}
                          </pre>
                        )}
                      </div>
                    </div>
                  )}

                  {inspectorTab === "report" && (
                    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
                      <div className="rounded-xl border border-hub-border bg-hub-bg p-4">
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-hub-border pb-2">
                          <span className="text-xs font-semibold text-slate-200">
                            Отчёт воркера ({selectedTask.task_key})
                          </span>
                          {selectedTask.report_path && (
                            <span className="font-mono text-[11px] text-slate-400">
                              {selectedTask.report_path}
                            </span>
                          )}
                        </div>
                        {selectedTask.report_content ? (
                          <MarkdownRenderer
                            content={selectedTask.report_content}
                          />
                        ) : (
                          <div className="text-xs text-slate-500">
                            Отчёт <code>.hub/reports/task-{selectedTask.task_key}.md</code> ещё не сформирован.
                          </div>
                        )}
                      </div>

                      {run.summary_report_md && (
                        <div className="rounded-xl border border-hub-border bg-hub-bg p-4">
                          <div className="mb-2 border-b border-hub-border pb-2 text-xs font-semibold text-slate-200">
                            Итоговый отчёт оркестратора
                          </div>
                          <MarkdownRenderer content={run.summary_report_md} />
                        </div>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <div className="flex flex-1 items-center justify-center p-6 text-xs text-slate-500">
                  Выберите узел DAG слева для просмотра терминала, diff и
                  отчёта.
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
