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
import { GlassCheckbox } from "./GlassCheckbox";
import { GlassSelect } from "./GlassSelect";
import { MarkdownRenderer } from "./MarkdownRenderer";
import { ThinkingSphere } from "./ThinkingSphere";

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
    badgeClass: "border-[#B56840]/35 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]",
  },
  AWAITING_PLAN_APPROVAL: {
    label: "Ожидает утверждения плана",
    badgeClass: "border-amber-700/30 bg-amber-100/80 text-amber-900",
  },
  CONTRACT_FREEZING: {
    label: "Фиксация контрактов",
    badgeClass: "border-[#B56840]/35 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]",
  },
  EXECUTING: {
    label: "Исполнение DAG",
    badgeClass: "border-[#B56840]/45 bg-[rgba(181,104,64,0.16)] text-[#8C4A28]",
  },
  VERIFYING: {
    label: "Верификация",
    badgeClass: "border-[#B56840]/35 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]",
  },
  AWAITING_MERGE_APPROVAL: {
    label: "Ожидает подтверждения Merge",
    badgeClass: "border-amber-700/30 bg-amber-100/80 text-amber-900",
  },
  MERGING: {
    label: "Слияние веток",
    badgeClass: "border-emerald-700/25 bg-emerald-50/85 text-emerald-800",
  },
  COMPLETED: {
    label: "Завершён",
    badgeClass: "border-emerald-700/25 bg-emerald-50/85 text-emerald-800",
  },
  FAILED: {
    label: "Ошибка",
    badgeClass: "border-rose-700/25 bg-rose-50/85 text-rose-800",
  },
  ROLLED_BACK: {
    label: "Откачен",
    badgeClass: "border-rose-700/25 bg-rose-50/85 text-rose-800",
  },
  CANCELLED: {
    label: "Отменён",
    badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/75 text-hub-textMuted",
  },
};

const TASK_STATUS_META: Record<
  DagTaskStatus,
  { label: string; cardClass: string; badgeClass: string }
> = {
  PENDING: {
    label: "PENDING",
    cardClass: "border-[#B8A898]/45 bg-white/50",
    badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/80 text-hub-textMuted",
  },
  BLOCKED: {
    label: "BLOCKED",
    cardClass: "border-[#B8A898]/40 bg-[#EAE3DA]/55 opacity-85",
    badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/80 text-hub-textMuted",
  },
  WORKTREE_READY: {
    label: "WORKTREE",
    cardClass: "border-[#B56840]/40 bg-[rgba(181,104,64,0.06)]",
    badgeClass: "border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] text-[#8C4A28]",
  },
  RUNNING: {
    label: "RUNNING",
    cardClass: "border-[#B56840]/60 bg-[rgba(181,104,64,0.1)] shadow-sm",
    badgeClass: "border-[#B56840]/40 bg-[rgba(181,104,64,0.18)] text-[#8C4A28]",
  },
  VERIFYING: {
    label: "VERIFYING",
    cardClass: "border-[#B56840]/50 bg-[rgba(181,104,64,0.08)]",
    badgeClass: "border-[#B56840]/35 bg-[rgba(181,104,64,0.15)] text-[#8C4A28]",
  },
  SELF_HEALING: {
    label: "HEALING",
    cardClass: "border-amber-700/40 bg-amber-50/75",
    badgeClass: "border-amber-700/30 bg-amber-100/85 text-amber-900",
  },
  COMPLETED: {
    label: "COMPLETED",
    cardClass: "border-emerald-700/35 bg-emerald-50/70",
    badgeClass: "border-emerald-700/25 bg-emerald-100/80 text-emerald-800",
  },
  FAILED: {
    label: "FAILED",
    cardClass: "border-rose-700/40 bg-rose-50/75",
    badgeClass: "border-rose-700/25 bg-rose-100/80 text-rose-800",
  },
  ESCALATED: {
    label: "ESCALATED",
    cardClass: "border-amber-700/45 bg-amber-50/80",
    badgeClass: "border-amber-700/30 bg-amber-100/85 text-amber-900",
  },
  SKIPPED: {
    label: "SKIPPED",
    cardClass: "border-[#B8A898]/40 bg-[#EAE3DA]/55",
    badgeClass: "border-[#B8A898]/45 bg-[#EAE3DA]/80 text-hub-textMuted",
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
    return "font-semibold text-hub-text bg-[#EAE3DA]/85";
  }
  if (line.startsWith("@@")) {
    return "font-medium text-[#8C4A28] bg-[rgba(181,104,64,0.12)]";
  }
  if (line.startsWith("+")) {
    return "text-emerald-900 bg-emerald-500/15";
  }
  if (line.startsWith("-")) {
    return "text-rose-900 bg-rose-500/15";
  }
  return "text-hub-textSecondary";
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
  const [orchestrationMode, setOrchestrationMode] = useState<
    "strict_three_tier" | "standard"
  >("strict_three_tier");
  const [maxReviewCycles, setMaxReviewCycles] = useState<number>(4);
  const [budgetLimitUsd, setBudgetLimitUsd] = useState<number>(5.0);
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
        tierRole: wsUpd?.tier_role ?? task.tier_role ?? "coder",
        tierLabel: wsUpd?.tier_label ?? task.tier_label ?? "Кодер · Eco",
        reviewCycle: wsUpd?.review_cycle ?? task.review_cycle ?? 0,
        maxReviewCycles:
          wsUpd?.max_review_cycles ?? task.max_review_cycles ?? 4,
        reviewerVerdict:
          wsUpd?.reviewer_verdict !== undefined
            ? wsUpd.reviewer_verdict
            : (task.reviewer_verdict ?? null),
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
        orchestration_mode: orchestrationMode,
        max_review_cycles: Math.min(10, Math.max(1, maxReviewCycles)),
        budget_limit_usd: Math.min(100, Math.max(0.5, budgetLimitUsd)),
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

  const pendingApprovalsQuery = useQuery({
    queryKey: ["approvals", "PENDING", run?.id],
    queryFn: () => apiClient.listApprovals("PENDING"),
    enabled: Boolean(
      run?.merge_approval_id &&
        (run.risk_level === "HIGH_RISK" || run.is_self_repo),
    ),
    refetchInterval: 4000,
  });

  const isMergeGuardPending = Boolean(
    run?.merge_approval_id &&
      pendingApprovalsQuery.data?.some((a) => a.id === run.merge_approval_id),
  );

  const resolveGuardrailMutation = useMutation({
    mutationFn: () => {
      if (!run?.merge_approval_id) {
        throw new Error("Отсутствует ID подтверждения HITL.");
      }
      return apiClient.resolveApproval(run.merge_approval_id, {
        decision: "APPROVED",
        decision_note:
          "Явное HITL-подтверждение SelfEditGuard / Guardrail Lock из UI",
      });
    },
    onSuccess: async () => {
      setActionErrors([]);
      await queryClient.invalidateQueries({ queryKey: ["approvals"] });
      if (run?.id) {
        await invalidateRunQueries(run.id);
      }
    },
    onError: (err) => {
      setActionErrors(extractApiErrorMessages(err));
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
    resolveGuardrailMutation.isPending ||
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
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-transparent">
      {/* Top Toolbar: Runs selector + New Run toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-[#B8A898]/25 px-5 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-sm font-semibold text-hub-text">
            <Workflow className="h-4 w-4 text-[#8C4A28]" />
            <span>Оркестратор кода</span>
          </div>

          <GlassSelect
            ariaLabel="Выбор DAG-прогона"
            size="sm"
            value={activeOrchestratorRunId ?? ""}
            onChange={(nextId) => {
              setActiveOrchestratorRunId(nextId || null);
              setActionErrors([]);
            }}
            placeholder="Нет запусков DAG"
            options={runs.map((r) => {
              const st = orchestratorRunEvents[r.id]?.status ?? r.status;
              return {
                value: r.id,
                label: r.goal_summary.slice(0, 48),
                description: RUN_STATUS_META[st]?.label ?? st,
              };
            })}
            className="max-w-[340px]"
          />

          <button
            type="button"
            onClick={() => void invalidateRunQueries(run?.id)}
            title="Обновить список и состояние DAG"
            className="topbar-glass-pill tactile-btn inline-flex items-center gap-1 rounded-xl px-2.5 py-1.5 text-xs text-hub-textSecondary hover:text-hub-text"
          >
            <RefreshCw className="h-3.5 w-3.5 text-[#8C4A28]" />
          </button>
        </div>

        <button
          type="button"
          onClick={() => setShowNewRunForm((v) => !v)}
          className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>{showNewRunForm ? "Скрыть форму" : "Новый DAG-прогон"}</span>
        </button>
      </div>

      {/* Collapsible New Run Panel */}
      {showNewRunForm && (
        <div className="border-b border-[#B8A898]/25 bg-white/25 px-5 py-3.5">
          {projects.length === 0 ? (
            <div className="glass-inner-card flex flex-wrap items-center justify-between gap-3 rounded-[18px] px-4 py-3 text-xs text-hub-textSecondary">
              <span>
                Для запуска оркестратора нужен хотя бы один Git-проект с
                локальным путём.
              </span>
              <button
                type="button"
                onClick={onNavigateToProjects}
                className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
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
              className="glass-inner-card space-y-3 rounded-[20px] p-4"
            >
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Проект
                  </label>
                  <GlassSelect
                    ariaLabel="Проект для оркестрации"
                    size="sm"
                    value={selectedProjectId}
                    onChange={setSelectedProjectId}
                    options={projects.map((p) => ({
                      value: p.id,
                      label: `${p.name} (${p.default_branch})`,
                    }))}
                    className="w-full"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Модель планировщика
                  </label>
                  <GlassSelect
                    ariaLabel="Модель планировщика DAG"
                    size="sm"
                    value={plannerModelId}
                    onChange={setPlannerModelId}
                    options={plannerModelOptions.map((m) => ({
                      value: m.id,
                      label: m.label,
                    }))}
                    className="w-full"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Режим исполнения
                  </label>
                  <GlassSelect
                    ariaLabel="Режим исполнения"
                    size="sm"
                    value={executionModeHint}
                    onChange={setExecutionModeHint}
                    options={[
                      { value: "auto", label: "Авто (DAG по сложности)" },
                      {
                        value: "multi_agent_orchestrator",
                        label: "Мультиагентный DAG (worktrees)",
                      },
                      {
                        value: "single_cli_agent",
                        label: "Один CLI-воркер (1 worktree)",
                      },
                    ]}
                    className="w-full"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    3-уровневый цикл (Role Tiers)
                  </label>
                  <GlassSelect
                    ariaLabel="Цикл оркестрации"
                    size="sm"
                    value={orchestrationMode}
                    onChange={setOrchestrationMode}
                    options={[
                      {
                        value: "strict_three_tier",
                        label: "Strict 3-Tier (Архитектор → Кодер ↔ Тестер)",
                      },
                      {
                        value: "standard",
                        label: "Стандартный DAG (без цикла ревью)",
                      },
                    ]}
                    className="w-full"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Макс. кругов ревью (Тестер ↔ Кодер)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    step={1}
                    disabled={orchestrationMode !== "strict_three_tier"}
                    value={maxReviewCycles}
                    onChange={(e) =>
                      setMaxReviewCycles(
                        Math.min(10, Math.max(1, Number(e.target.value) || 4)),
                      )
                    }
                    className="glass-input w-full rounded-xl px-3 py-1.5 text-xs tabular-nums disabled:opacity-50"
                  />
                </div>

                <div>
                  <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                    Лимит бюджета прогона (USD)
                  </label>
                  <input
                    type="number"
                    min={0.5}
                    max={100}
                    step={0.5}
                    value={budgetLimitUsd}
                    onChange={(e) =>
                      setBudgetLimitUsd(
                        Math.min(100, Math.max(0.5, Number(e.target.value) || 5)),
                      )
                    }
                    className="glass-input w-full rounded-xl px-3 py-1.5 text-xs tabular-nums"
                  />
                </div>
              </div>

              <div className="flex flex-col gap-2 md:flex-row">
                <textarea
                  rows={2}
                  value={newPrompt}
                  onChange={(e) => setNewPrompt(e.target.value)}
                  placeholder="Опишите задачу разработки (например: «Реализовать два независимых модуля A и B с тестами в проекте»)..."
                  className="glass-input min-w-0 flex-1 rounded-xl px-3 py-2 text-xs placeholder:text-hub-textMuted"
                />
                <button
                  type="submit"
                  disabled={
                    createRunMutation.isPending ||
                    !selectedProjectId ||
                    !newPrompt.trim()
                  }
                  className="btn-amber-glass tactile-btn inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-xs disabled:cursor-not-allowed disabled:opacity-45"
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
                <div className="rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-2 text-xs text-hub-err">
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
          <Workflow className="mb-3 h-10 w-10 text-[#8C4A28]/70" />
          <h2 className="text-base font-semibold text-hub-text">
            Нет активного DAG-прогона
          </h2>
          <p className="mt-1 max-w-md text-xs leading-relaxed text-hub-textSecondary">
            Создайте новый DAG-прогон выше или выберите проект в разделе «Память →
            Проекты», чтобы разбить задачу на изолированные git-ветки с проверкой
            границ и HITL Merge Gate.
          </p>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {/* Run Status & HITL Control Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#B8A898]/25 bg-white/25 px-5 py-3">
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
                  <span className="inline-flex items-center gap-1 rounded-full border border-hub-ok/25 bg-hub-okBg px-2.5 py-0.5 text-[11px] font-medium text-hub-ok">
                    <ShieldCheck className="h-3 w-3" />
                    <span>Границы OK</span>
                  </span>
                ) : (
                  <span
                    title="PATH_BOUNDARY_VIOLATION"
                    className="inline-flex items-center gap-1 rounded-full border border-hub-err/30 bg-hub-errBg px-2.5 py-0.5 text-[11px] font-semibold text-hub-err"
                  >
                    <ShieldAlert className="h-3 w-3" />
                    <span>Нарушение границ</span>
                  </span>
                )}

                <span
                  title={`Тег отката: ${run.rollback_tag}`}
                  className="inline-flex items-center gap-1 font-mono text-[11px] text-hub-textMuted"
                >
                  <GitBranch className="h-3 w-3 text-[#8C4A28]" />
                  <span>{run.base_branch}</span>
                </span>

                {(run.orchestration_mode ?? "strict_three_tier") ===
                  "strict_three_tier" && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-[#B56840]/35 bg-[rgba(181,104,64,0.12)] px-2.5 py-0.5 text-[10px] font-semibold text-[#8C4A28]">
                    <span>{run.architect_tier_label ?? "Архитектор · Flagship"}</span>
                  </span>
                )}

                {run.is_self_repo && (
                  <span
                    title="Самоизменение текущего репозитория OmniAI Hub защищено контуром SelfEditGuard"
                    className="inline-flex items-center gap-1 rounded-full border border-amber-700/35 bg-amber-100/85 px-2.5 py-0.5 text-[10px] font-semibold text-amber-900"
                  >
                    <ShieldAlert className="h-3 w-3" />
                    <span>SELF-REPO</span>
                  </span>
                )}

                {run.risk_level === "HIGH_RISK" && (
                  <span
                    title={`Immutable Guardrail Lock: ${(run.immutable_core_hits ?? []).join(", ")}`}
                    className="inline-flex items-center gap-1 rounded-full border border-hub-err/35 bg-hub-errBg px-2.5 py-0.5 text-[10px] font-semibold text-hub-err"
                  >
                    <ShieldAlert className="h-3 w-3" />
                    <span>HIGH_RISK · Guardrail Lock</span>
                  </span>
                )}
              </div>

              <div className="truncate text-xs font-medium text-hub-text">
                {run.goal_summary}
              </div>
              {liveRunMessage && (
                <div className="truncate text-[11px] font-medium text-[#8C4A28]">
                  {liveRunMessage}
                </div>
              )}
            </div>

            {/* Action Buttons */}
            <div className="flex flex-wrap items-center gap-2">
              {effectiveRunStatus === "AWAITING_MERGE_APPROVAL" &&
                isMergeGuardPending && (
                  <button
                    type="button"
                    disabled={isMutatingRun}
                    onClick={() => resolveGuardrailMutation.mutate()}
                    title="Самозащита требует отдельного HITL-одобрения перед слиянием"
                    className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-hub-err/35 bg-hub-errBg px-3 py-1.5 text-xs font-semibold text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {resolveGuardrailMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <ShieldAlert className="h-3.5 w-3.5" />
                    )}
                    <span>Одобрить Guardrail Lock (HITL)</span>
                  </button>
                )}

              {effectiveRunStatus === "AWAITING_MERGE_APPROVAL" && (
                <div className="glass-code-surface rounded-xl px-2.5 py-1.5">
                  <GlassCheckbox
                    checked={updateAgentsMd}
                    onChange={setUpdateAgentsMd}
                    label="Обновить AGENTS.md"
                  />
                </div>
              )}

              <button
                type="button"
                disabled={!canMerge || isMergeGuardPending || isMutatingRun}
                onClick={() => mergeRunMutation.mutate()}
                title={
                  isMergeGuardPending
                    ? "Сначала подтвердите HITL Guardrail Lock (HIGH_RISK / Self-Repo)"
                    : effectiveRunStatus !== "AWAITING_MERGE_APPROVAL"
                      ? "Слияние доступно после завершения верификации всех задач"
                      : !effectiveRunBoundaryOk
                        ? "Слияние заблокировано из-за нарушения границ allowed_paths"
                        : "Утвердить слияние worktree-веток в целевую ветку"
                }
                className="tactile-btn inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-[#DDD4CA] disabled:text-hub-textMuted disabled:shadow-none"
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
                  className="tactile-btn inline-flex items-center gap-1.5 rounded-xl border border-hub-err/25 bg-hub-errBg px-3 py-1.5 text-xs font-medium text-hub-err hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {rollbackRunMutation.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RotateCcw className="h-3.5 w-3.5" />
                  )}
                  <span>Отменить и откатить</span>
                </button>
              )}

              {hasCleanupableWorktrees &&
                !ACTIVE_RUN_STATUSES.has(effectiveRunStatus ?? "FAILED") && (
                  <button
                    type="button"
                    disabled={isMutatingRun}
                    onClick={() => cleanupRunMutation.mutate()}
                    className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:opacity-50"
                  >
                    {cleanupRunMutation.isPending ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="h-3.5 w-3.5 text-[#8C4A28]" />
                    )}
                    <span>Очистить worktrees</span>
                  </button>
                )}
            </div>
          </div>

          {!effectiveRunBoundaryOk && (
            <div className="flex items-start gap-2 border-b border-hub-err/25 bg-hub-errBg px-5 py-2.5 text-xs text-hub-err">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <div className="font-semibold">
                  Слияние заблокировано: обнаружено нарушение границ{" "}
                  <code>allowed_paths</code>.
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
            <div className="border-b border-hub-err/25 bg-hub-errBg px-5 py-2 text-xs text-hub-err">
              {actionErrors.map((e, i) => (
                <div key={i}>{e}</div>
              ))}
            </div>
          )}

          {/* Split Workspace: Left DAG + Plan Editor | Right Inspector */}
          <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12">
            {/* Left column: DAG Graph & Pre-approval Editor */}
            <div className="flex min-h-0 flex-col overflow-y-auto border-b border-[#B8A898]/25 lg:col-span-6 lg:border-b-0 lg:border-r">
              {/* Interactive DAG Graph Canvas */}
              <div className="border-b border-[#B8A898]/25 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div className="text-xs font-semibold uppercase tracking-wider text-hub-textMuted">
                    Граф исполнения · уровней {dagColumns.length}
                  </div>
                  <div className="tabular-nums text-[11px] text-hub-textMuted">
                    Узлов: {run.tasks.length} · Worktrees:{" "}
                    {run.worktrees.length}
                  </div>
                </div>

                <div className="glass-inner-card overflow-x-auto rounded-[20px] p-4">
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
                          <path d="M 0 1 L 10 5 L 0 9 z" fill="#9E8E7E" />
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
                          <path d="M 0 1 L 10 5 L 0 9 z" fill="#B56840" />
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
                                ? "#B56840"
                                : edge.completedUpstream
                                  ? "#15803D"
                                  : "#A89989"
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
                          <div className="text-[10px] font-semibold uppercase tracking-wider text-hub-textMuted">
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
                                className={`w-60 rounded-2xl border p-3 text-left transition ${meta.cardClass} ${
                                  isSelected
                                    ? "ring-2 ring-[#B56840] ring-offset-2 ring-offset-[#F4EFE9]"
                                    : "hover:border-[#B56840]/50 hover:shadow-sm"
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="truncate font-mono text-[11px] font-semibold text-[#8C4A28]">
                                    {task.task_key}
                                  </span>
                                  <span
                                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${meta.badgeClass}`}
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

                                <div className="mt-1.5 line-clamp-2 text-xs font-semibold text-hub-text">
                                  {task.title}
                                </div>

                                {(run.orchestration_mode ?? "strict_three_tier") ===
                                  "strict_three_tier" && (
                                  <div className="mt-2 flex flex-wrap items-center gap-1 text-[10px]">
                                    <span
                                      className={`rounded-full border px-2 py-0.5 font-semibold ${
                                        live.tierRole === "tester"
                                          ? "border-amber-700/30 bg-amber-100/75 text-amber-900"
                                          : live.tierRole === "architect"
                                            ? "border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] text-[#8C4A28]"
                                            : "border-emerald-700/25 bg-emerald-50/80 text-emerald-800"
                                      }`}
                                    >
                                      {live.tierLabel}
                                    </span>
                                    <span className="rounded-full border border-[#B8A898]/40 bg-white/60 px-2 py-0.5 font-mono tabular-nums text-hub-textSecondary">
                                      Круг{" "}
                                      {Math.max(
                                        1,
                                        live.reviewCycle || live.attemptCount,
                                      )}{" "}
                                      / {live.maxReviewCycles}
                                    </span>
                                    {live.reviewerVerdict && (
                                      <span
                                        className={`rounded-full px-1.5 py-0.5 font-mono text-[9px] font-semibold ${
                                          live.reviewerVerdict === "APPROVED"
                                            ? "bg-hub-okBg text-hub-ok"
                                            : "bg-hub-errBg text-hub-err"
                                        }`}
                                      >
                                        {live.reviewerVerdict}
                                      </span>
                                    )}
                                  </div>
                                )}

                                <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-hub-textMuted">
                                  <span className="rounded-full border border-[#B8A898]/40 bg-[#EAE3DA]/75 px-2 py-0.5 font-mono text-hub-textSecondary">
                                    {task.assigned_provider_id}
                                  </span>
                                  <span className="tabular-nums">
                                    Попытка {live.attemptCount}/
                                    {task.max_attempts}
                                  </span>
                                  {!live.boundaryOk && (
                                    <span className="inline-flex items-center gap-0.5 rounded-full bg-hub-errBg px-2 py-0.5 font-semibold text-hub-err">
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
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-[18px] border border-[#B56840]/40 bg-[rgba(181,104,64,0.1)] p-3.5">
                    <div>
                      <div className="text-xs font-semibold text-hub-text">
                        Редактор плана перед запуском (HITL)
                      </div>
                      <div className="text-[11px] text-hub-textSecondary">
                        Проверьте или скорректируйте{" "}
                        <code className="font-mono text-[#8C4A28]">
                          allowed_paths
                        </code>
                        , провайдеров и зависимости{" "}
                        <code className="font-mono text-[#8C4A28]">
                          depends_on
                        </code>
                        , затем утвердите план.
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
                        className="topbar-glass-pill tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium text-hub-text disabled:cursor-not-allowed disabled:opacity-45"
                      >
                        {savePlanMutation.isPending ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Save className="h-3.5 w-3.5 text-[#8C4A28]" />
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
                        className="btn-amber-glass tactile-btn inline-flex items-center gap-1.5 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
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
                    <div className="rounded-xl border border-hub-err/30 bg-hub-errBg p-3 text-xs text-hub-err">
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
                    <label className="mb-1 block text-[11px] font-medium text-hub-textSecondary">
                      Общая цель прогона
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
                      className="glass-input w-full rounded-xl px-3 py-1.5 text-xs"
                    />
                  </div>

                  <div className="space-y-3">
                    {draftPlan.tasks.map((taskSpec) => {
                      const providerSelectOptions = cliProviderOptions.map(
                        (p) => ({
                          value: p.id,
                          label: `${p.display_name} (${p.id})`,
                        }),
                      );
                      if (
                        !providerSelectOptions.some(
                          (o) => o.value === taskSpec.assigned_provider_id,
                        )
                      ) {
                        providerSelectOptions.push({
                          value: taskSpec.assigned_provider_id,
                          label: taskSpec.assigned_provider_id,
                        });
                      }
                      return (
                        <div
                          key={taskSpec.task_key}
                          className="glass-inner-card space-y-2.5 rounded-[18px] p-3.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono text-xs font-semibold text-[#8C4A28]">
                              {taskSpec.task_key}
                            </span>
                            <GlassSelect
                              ariaLabel={`Провайдер для ${taskSpec.task_key}`}
                              size="xs"
                              align="right"
                              value={taskSpec.assigned_provider_id}
                              onChange={(val) =>
                                updateDraftTask(taskSpec.task_key, {
                                  assigned_provider_id: val,
                                })
                              }
                              options={providerSelectOptions}
                            />
                          </div>

                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                            <div>
                              <label className="mb-1 block text-[10px] font-medium text-hub-textSecondary">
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
                                className="glass-input w-full rounded-xl px-2.5 py-1.5 text-xs"
                              />
                            </div>
                            <div>
                              <label className="mb-1 block text-[10px] font-medium text-hub-textSecondary">
                                Зависимости (через запятую)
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
                                className="glass-input w-full rounded-xl px-2.5 py-1.5 font-mono text-xs"
                              />
                            </div>
                          </div>

                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                            <div>
                              <label className="mb-1 block text-[10px] font-medium text-hub-textSecondary">
                                Разрешённые пути (allowed_paths)
                              </label>
                              <textarea
                                rows={2}
                                value={taskSpec.allowed_paths.join("\n")}
                                onChange={(e) =>
                                  updateDraftTask(taskSpec.task_key, {
                                    allowed_paths: splitListInput(
                                      e.target.value,
                                    ),
                                  })
                                }
                                className="glass-input w-full rounded-xl px-2.5 py-1.5 font-mono text-[11px] text-emerald-900"
                              />
                            </div>
                            <div>
                              <label className="mb-1 block text-[10px] font-medium text-hub-textSecondary">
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
                                className="glass-input w-full rounded-xl px-2.5 py-1.5 font-mono text-[11px] text-rose-900"
                              />
                            </div>
                          </div>

                          <div>
                            <label className="mb-1 block text-[10px] font-medium text-hub-textSecondary">
                              Команды верификации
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
                              className="glass-input w-full rounded-xl px-2.5 py-1.5 font-mono text-[11px]"
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Run Summary Card once executed / finished */}
              {effectiveRunStatus &&
                TERMINAL_RUN_STATUSES.has(effectiveRunStatus) &&
                run.summary_report_md && (
                  <div className="p-4">
                    <div className="glass-inner-card rounded-[20px] p-4">
                      <div className="mb-2 text-xs font-semibold text-hub-text">
                        Сводка прогона
                      </div>
                      <MarkdownRenderer content={run.summary_report_md} />
                    </div>
                  </div>
                )}
            </div>

            {/* Right column: 3-Tab Task Inspector */}
            <div className="flex min-h-0 flex-col overflow-hidden bg-transparent lg:col-span-6">
              {selectedTask && selectedTaskLive ? (
                <>
                  {/* Selected Task Header */}
                  <div className="border-b border-[#B8A898]/25 bg-white/25 px-4 py-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs font-semibold text-[#8C4A28]">
                            {selectedTask.task_key}
                          </span>
                          <span className="truncate text-xs font-semibold text-hub-text">
                            {selectedTask.title}
                          </span>
                          <span className="rounded-full border border-[#B56840]/30 bg-[rgba(181,104,64,0.12)] px-2 py-0.5 text-[10px] font-semibold text-[#8C4A28]">
                            {selectedTaskLive.tierLabel}
                          </span>
                          {(run.orchestration_mode ?? "strict_three_tier") ===
                            "strict_three_tier" && (
                            <span className="rounded-full border border-[#B8A898]/40 bg-white/60 px-2 py-0.5 font-mono text-[10px] tabular-nums text-hub-textSecondary">
                              Круг{" "}
                              {Math.max(
                                1,
                                selectedTaskLive.reviewCycle ||
                                  selectedTaskLive.attemptCount,
                              )}
                              /{selectedTaskLive.maxReviewCycles}
                            </span>
                          )}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[10px] text-hub-textMuted">
                          {selectedTaskLive.branchName && (
                            <span>ветка: {selectedTaskLive.branchName}</span>
                          )}
                          {selectedTaskLive.exitCode !== null &&
                            selectedTaskLive.exitCode !== undefined && (
                              <span
                                className={
                                  selectedTaskLive.exitCode === 0
                                    ? "font-semibold text-hub-ok"
                                    : "font-semibold text-hub-err"
                                }
                              >
                                exit: {selectedTaskLive.exitCode}
                              </span>
                            )}
                          <span
                            title={`Разрешённые пути: ${selectedTask.allowed_paths.join(", ")}`}
                            className="truncate max-w-[260px]"
                          >
                            allowed: {selectedTask.allowed_paths.join(", ")}
                          </span>
                        </div>
                      </div>

                      {/* Inspector Segmented Tabs */}
                      <div className="glass-segmented flex items-center gap-1 rounded-xl p-1">
                        <button
                          type="button"
                          onClick={() => setInspectorTab("terminal")}
                          className={`tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                            inspectorTab === "terminal"
                              ? "glass-segmented-tab-active"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          <Terminal className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Терминал</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setInspectorTab("diff")}
                          className={`tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                            inspectorTab === "diff"
                              ? "glass-segmented-tab-active"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          <Code2 className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Diff & Границы</span>
                          {!selectedTaskLive.boundaryOk && (
                            <span className="h-2 w-2 rounded-full bg-hub-err" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => setInspectorTab("report")}
                          className={`tactile-btn inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[11px] font-medium ${
                            inspectorTab === "report"
                              ? "glass-segmented-tab-active"
                              : "text-hub-textSecondary hover:text-hub-text"
                          }`}
                        >
                          <FileText className="h-3.5 w-3.5 text-[#8C4A28]" />
                          <span>Отчёт</span>
                        </button>
                      </div>
                    </div>
                  </div>

                  {(selectedTaskLive.status === "RUNNING" ||
                    selectedTaskLive.status === "VERIFYING" ||
                    selectedTaskLive.status === "SELF_HEALING") && (
                    <div className="view-enter flex items-center gap-3 border-b border-[#B8A898]/25 bg-[rgba(248,243,238,0.45)] px-4 py-2">
                      <ThinkingSphere
                        state="thinking"
                        interactive={false}
                        particleCount={900}
                        color="#7C3B1A"
                        className="h-12 w-24 shrink-0"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-semibold text-hub-text">
                          {selectedTaskLive.status === "VERIFYING"
                            ? "Проверка границ и тестов…"
                            : selectedTaskLive.status === "SELF_HEALING"
                              ? "Автоисправление замечаний…"
                              : "Агент выполняет задачу…"}
                        </div>
                        <div className="truncate text-[11px] text-hub-textSecondary">
                          Поток ConPTY и проверка boundary gate для{" "}
                          {selectedTask.task_key}
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Inspector Body */}
                  {inspectorTab === "terminal" && (
                    <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-4">
                      <div className="glass-terminal flex min-h-0 flex-1 flex-col overflow-hidden rounded-[20px]">
                        <div className="flex items-center justify-between border-b border-white/10 bg-black/20 px-4 py-2 text-[11px] text-[#DFD2C5]">
                          <span className="tabular-nums">
                            CLI / ConPTY поток · {terminalEntries.length} строк
                          </span>
                          <label className="inline-flex cursor-pointer items-center gap-2 select-none text-[11px] text-[#DFD2C5]">
                            <GlassCheckbox
                              checked={autoScrollTerminal}
                              onChange={setAutoScrollTerminal}
                              ariaLabel="Автопрокрутка терминала"
                            />
                            <span>Автопрокрутка</span>
                          </label>
                        </div>

                        <div className="min-h-0 flex-1 overflow-y-auto p-3.5 font-mono text-xs leading-relaxed">
                          {terminalEntries.length === 0 ? (
                            <div className="text-[#B8AAA0]">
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
                                      ? "text-[#F3C391]"
                                      : "text-[#F5EFE8]"
                                }`}
                              >
                                <span className="mr-2 select-none text-[10px] text-[#8E7F74]">
                                  {String(entry.line_no).padStart(3, "0")}
                                </span>
                                <span>{entry.chunk_utf8}</span>
                                {entry.redacted && (
                                  <span className="ml-2 rounded border border-[#D9956E]/35 bg-[#B56840]/25 px-1.5 py-0.5 text-[10px] text-[#EDC2A8]">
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
                          className="flex items-center gap-2 border-t border-white/10 bg-black/25 px-3 py-2.5"
                        >
                          <input
                            type="text"
                            value={stdinValue}
                            onChange={(e) => setStdinValue(e.target.value)}
                            placeholder={
                              selectedTaskLive.status === "RUNNING" ||
                              selectedTaskLive.status === "SELF_HEALING"
                                ? "Отправить ввод в stdin (Enter)..."
                                : `stdin (статус: ${selectedTaskLive.status})`
                            }
                            className="min-w-0 flex-1 rounded-xl border border-[#C4764E]/35 bg-black/35 px-3 py-1.5 font-mono text-xs text-[#FFFAF4] placeholder:text-[#B8AAA0] focus:border-[#D9956E] focus:outline-none"
                          />
                          <button
                            type="submit"
                            disabled={!stdinValue}
                            className="btn-amber-glass tactile-btn inline-flex items-center gap-1 rounded-xl px-3.5 py-1.5 text-xs disabled:cursor-not-allowed disabled:opacity-45"
                          >
                            <Send className="h-3.5 w-3.5" />
                            <span>Отправить</span>
                          </button>
                        </form>
                        {stdinFeedback && (
                          <div className="bg-rose-950/60 px-3 py-1.5 text-[11px] text-rose-200">
                            {stdinFeedback}
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {inspectorTab === "diff" && (
                    <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
                      {(!selectedTaskLive.boundaryOk ||
                        selectedTaskLive.boundaryViolations.length > 0) && (
                        <div className="rounded-xl border border-hub-err/30 bg-hub-errBg p-3.5 text-xs text-hub-err">
                          <div className="flex items-center gap-1.5 font-semibold">
                            <ShieldAlert className="h-4 w-4 shrink-0" />
                            <span>Нарушение границ allowed_paths</span>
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

                      <div className="glass-inner-card rounded-[20px] p-4">
                        <div className="mb-2.5 text-xs font-semibold text-hub-text">
                          Изменённые файлы ({effectiveChangedFiles.length})
                        </div>
                        {effectiveChangedFiles.length === 0 ? (
                          <div className="glass-code-surface rounded-xl p-3 text-xs text-hub-textMuted">
                            Пока нет зафиксированных изменений в worktree.
                          </div>
                        ) : (
                          <div className="space-y-1.5">
                            {effectiveChangedFiles.map((f, idx) => (
                              <div
                                key={`${f.path}-${idx}`}
                                className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs ${
                                  f.within_allowed_paths
                                    ? "border-[#B8A898]/35 bg-white/45"
                                    : "border-hub-err/35 bg-hub-errBg"
                                }`}
                              >
                                <div className="flex min-w-0 items-center gap-2 font-mono">
                                  <span className="rounded-md border border-[#B8A898]/40 bg-[#EAE3DA]/80 px-1.5 py-0.5 text-[10px] font-bold text-hub-textSecondary">
                                    {f.change_type}
                                  </span>
                                  <span className="truncate text-hub-text">
                                    {f.path}
                                  </span>
                                </div>

                                <div className="tabular-nums flex items-center gap-2 text-[11px]">
                                  <span className="font-mono font-medium text-hub-ok">
                                    +{f.insertions}
                                  </span>
                                  <span className="font-mono font-medium text-hub-err">
                                    -{f.deletions}
                                  </span>
                                  {f.within_allowed_paths ? (
                                    <span className="rounded-full bg-hub-okBg px-2 py-0.5 text-[10px] font-medium text-hub-ok">
                                      OK
                                    </span>
                                  ) : (
                                    <span className="rounded-full bg-hub-errBg px-2 py-0.5 text-[10px] font-semibold text-hub-err">
                                      {f.violation_reason ?? "Вне границ"}
                                    </span>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>

                      <div className="glass-inner-card rounded-[20px] p-4">
                        <div className="mb-2.5 text-xs font-semibold text-hub-text">
                          Patch Diff
                        </div>
                        {!effectiveDiffPatch ? (
                          <div className="glass-code-surface rounded-xl p-3 text-xs text-hub-textMuted">
                            Diff-патч пуст.
                          </div>
                        ) : (
                          <pre className="glass-code-surface overflow-x-auto rounded-xl p-3 font-mono text-[11px] leading-5">
                            {effectiveDiffPatch.split("\n").map((line, i) => (
                              <div
                                key={i}
                                className={`rounded px-1.5 ${renderDiffLineClass(line)}`}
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
                      {selectedTask.review_history &&
                        selectedTask.review_history.length > 0 && (
                          <div className="glass-inner-card rounded-[20px] p-5">
                            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[#B8A898]/25 pb-2.5">
                              <span className="text-xs font-semibold text-hub-text">
                                История ревью (Тестировщик · Balanced ↔ Кодер ·
                                Eco)
                              </span>
                              <span className="font-mono text-[11px] text-hub-textMuted tabular-nums">
                                {selectedTask.review_history.length} кругов
                              </span>
                            </div>
                            <div className="space-y-2.5">
                              {selectedTask.review_history.map((rev, idx) => (
                                <div
                                  key={`${rev.cycle}-${idx}`}
                                  className="rounded-xl border border-[#B8A898]/35 bg-white/55 p-3 text-xs"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="font-semibold text-hub-text">
                                      Круг #{rev.cycle}
                                      {rev.reviewer_model_id && (
                                        <span className="ml-2 font-mono text-[10px] font-normal text-hub-textMuted">
                                          {rev.reviewer_model_id}
                                        </span>
                                      )}
                                    </span>
                                    <span
                                      className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                                        rev.verdict === "APPROVED"
                                          ? "bg-hub-okBg text-hub-ok"
                                          : "bg-hub-errBg text-hub-err"
                                      }`}
                                    >
                                      {rev.verdict}
                                    </span>
                                  </div>
                                  {rev.summary && (
                                    <div className="mt-1.5 text-hub-textSecondary">
                                      {rev.summary}
                                    </div>
                                  )}
                                  {rev.bug_report && (
                                    <pre className="mt-2 whitespace-pre-wrap rounded-lg border border-hub-err/25 bg-hub-errBg/70 p-2 font-mono text-[11px] text-hub-err">
                                      {rev.bug_report}
                                    </pre>
                                  )}
                                  {rev.suggested_fixes &&
                                    rev.suggested_fixes.length > 0 && (
                                      <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[11px] text-hub-textSecondary">
                                        {rev.suggested_fixes.map((fix, fIdx) => (
                                          <li key={fIdx}>{fix}</li>
                                        ))}
                                      </ul>
                                    )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                      <div className="glass-inner-card rounded-[20px] p-5">
                        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-[#B8A898]/25 pb-2.5">
                          <span className="text-xs font-semibold text-hub-text">
                            Отчёт воркера ({selectedTask.task_key})
                          </span>
                          {selectedTask.report_path && (
                            <span className="font-mono text-[11px] text-hub-textMuted">
                              {selectedTask.report_path}
                            </span>
                          )}
                        </div>
                        {selectedTask.report_content ? (
                          <MarkdownRenderer
                            content={selectedTask.report_content}
                          />
                        ) : (
                          <div className="text-xs text-hub-textMuted">
                            Отчёт <code>.hub/reports/task-{selectedTask.task_key}.md</code> ещё не сформирован.
                          </div>
                        )}
                      </div>

                      {run.summary_report_md && (
                        <div className="glass-inner-card rounded-[20px] p-5">
                          <div className="mb-2.5 border-b border-[#B8A898]/25 pb-2 text-xs font-semibold text-hub-text">
                            Итоговый отчёт оркестратора
                          </div>
                          <MarkdownRenderer content={run.summary_report_md} />
                        </div>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <div className="flex flex-1 items-center justify-center p-6 text-xs text-hub-textMuted">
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
