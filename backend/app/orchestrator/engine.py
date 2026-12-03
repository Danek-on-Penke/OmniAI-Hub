# ruff: noqa: RUF001
"""4-phase Multi-Agent Orchestrator Engine: Plan -> Contract Freeze -> Execute/Self-Heal -> Merge Gate."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from app.core.approvals import ApprovalService, ApprovalStateError
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import (
    ApprovalStatus,
    ApprovalType,
    AuditSeverity,
    CliConfig,
    Contour,
    CostTier,
    DagPlan,
    DagTaskSpec,
    DagTaskStatus,
    DagTaskStatusItem,
    OrchestratorApproveRequest,
    OrchestratorDiffFile,
    OrchestratorMergeRequest,
    OrchestratorPlanUpdateRequest,
    OrchestratorRollbackRequest,
    OrchestratorRun,
    OrchestratorRunCreateRequest,
    OrchestratorRunStatus,
    OrchestratorTaskLogEntry,
    ReviewerFeedbackEntry,
    WorktreeInfo,
    WorktreeStatus,
    WsDirection,
    WsEventType,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SelfEditGuard
from app.orchestrator.cli_runner import CliRunnerService
from app.orchestrator.dag_planner import DagPlannerService, DagValidationError
from app.orchestrator.path_guards import expected_task_report_path, is_path_within_boundaries
from app.orchestrator.worktree_manager import (
    BoundaryViolationError,
    WorktreeDiffInspection,
    WorktreeError,
    WorktreeManager,
)
from app.projects.project_service import ProjectService
from app.providers.registry import ProviderRegistryService

logger = logging.getLogger("omniai.orchestrator.engine")

WsEmitCallback = Callable[[WsDirection, WsEventType, dict[str, Any]], Awaitable[Any]]
ReviewerVerdictTuple = tuple[
    Literal["APPROVED", "CHANGES_REQUESTED"],
    str,
    list[str],
    float,
]
ReviewerCallable = Callable[
    [DagTaskSpec, str, str, int],
    Awaitable[ReviewerVerdictTuple],
]

_DIFF_ADDED_REVIEWER_FAIL_RE = re.compile(r"^\+.*REVIEWER_FAIL", re.MULTILINE)


class OrchestratorError(RuntimeError):
    """Base error raised by OrchestratorEngine."""


class OrchestratorNotFoundError(OrchestratorError):
    """Raised when an orchestrator run or task does not exist."""


class OrchestratorConflictError(OrchestratorError):
    """Raised on invalid state transition or blocked Merge Gate."""


class OrchestratorEngine:
    """Coordinates Zero-Collision DAG planning, isolated Git worktrees, CLI workers, and HITL Merge Gate."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        audit: AuditLogger,
        redactor: SecretRedactor,
        project_service: ProjectService,
        registry: ProviderRegistryService,
        approval_service: ApprovalService,
        dag_planner: DagPlannerService,
        worktree_manager: WorktreeManager,
        cli_runner: CliRunnerService,
        ws_emit: WsEmitCallback | None = None,
        max_concurrency: int = 4,
        running_repo_root: Path | None = None,
        obsidian_search: Any = None,
        reviewer_caller: ReviewerCallable | None = None,
    ) -> None:
        self._db = db
        self._audit = audit
        self._redactor = redactor
        self._project_service = project_service
        self._registry = registry
        self._approvals = approval_service
        self._planner = dag_planner
        self._worktrees = worktree_manager
        self._cli_runner = cli_runner
        self._ws_emit = ws_emit
        self._max_concurrency = max(1, max_concurrency)
        self._obsidian_search = obsidian_search
        self._reviewer_caller = reviewer_caller
        self._self_guard = SelfEditGuard(
            running_repo_root=running_repo_root or self._planner._repo_root
        )

        self._active_tasks: dict[str, asyncio.Task[None]] = {}
        self._task_inspections: dict[str, WorktreeDiffInspection] = {}

    async def _emit_run_status(
        self,
        run_id: str,
        status_val: OrchestratorRunStatus,
        message: str | None = None,
    ) -> None:
        if self._ws_emit is None:
            return
        payload: dict[str, Any] = {
            "run_id": run_id,
            "status": status_val.value,
        }
        if message:
            payload["message"] = self._redactor.redact(message)
        await self._ws_emit(WsDirection.SERVER_TO_CLIENT, WsEventType.DAG_STATUS, payload)

    async def _emit_task_update(
        self,
        *,
        run_id: str,
        dag_task_id: str,
        task_key: str,
        status_val: DagTaskStatus,
        attempt_count: int,
        verification_summary: str | None = None,
        worktree_path: str | None = None,
        branch_name: str | None = None,
        boundary_ok: bool | None = None,
        boundary_violations: list[str] | None = None,
        error_summary: str | None = None,
        tier_role: Literal["architect", "coder", "tester"] | None = None,
        tier_label: str | None = None,
        review_cycle: int | None = None,
        max_review_cycles: int | None = None,
        reviewer_verdict: str | None = None,
    ) -> None:
        if self._ws_emit is None:
            return
        payload: dict[str, Any] = {
            "run_id": run_id,
            "dag_task_id": dag_task_id,
            "task_key": task_key,
            "status": status_val.value,
            "attempt_count": attempt_count,
        }
        if verification_summary is not None:
            payload["verification_summary"] = self._redactor.redact(verification_summary)
        if worktree_path is not None:
            payload["worktree_path"] = worktree_path
        if branch_name is not None:
            payload["branch_name"] = branch_name
        if boundary_ok is not None:
            payload["boundary_ok"] = boundary_ok
        if boundary_violations is not None:
            payload["boundary_violations"] = list(boundary_violations)
        if error_summary is not None:
            payload["error_summary"] = self._redactor.redact(error_summary)
        if tier_role is not None:
            payload["tier_role"] = tier_role
        if tier_label is not None:
            payload["tier_label"] = tier_label
        if review_cycle is not None:
            payload["review_cycle"] = review_cycle
        if max_review_cycles is not None:
            payload["max_review_cycles"] = max_review_cycles
        if reviewer_verdict is not None:
            payload["reviewer_verdict"] = reviewer_verdict
        await self._ws_emit(WsDirection.SERVER_TO_CLIENT, WsEventType.DAG_TASK_UPDATE, payload)

    async def _resolve_planner_model_id(self, requested: str | None) -> str:
        providers = await self._registry.list_providers()
        all_models = [m.id for p in providers if p.enabled for m in p.models if m.enabled]
        if requested:
            if requested in all_models:
                return requested
            raise OrchestratorError(f"Requested planner_model_id {requested!r} is unavailable.")
        for p in providers:
            if not p.enabled or p.id == "mock" or not p.has_secret:
                continue
            for m in p.models:
                if m.enabled and m.cost_tier == CostTier.FLAGSHIP_API:
                    return m.id
        if "mock/mock-reasoning" in all_models:
            return "mock/mock-reasoning"
        for p in providers:
            if not p.enabled:
                continue
            for m in p.models:
                if m.enabled and ("code_planner" in m.role_tags or m.cost_tier == CostTier.FLAGSHIP_API):
                    return m.id
        if all_models:
            return all_models[0]
        raise OrchestratorError("No enabled models found for planner_model_id.")

    async def _available_cli_providers(self) -> list[str]:
        providers = await self._registry.list_providers()
        cli_ids = [
            p.id
            for p in providers
            if p.enabled and p.contour == Contour.CLI_AGENT_BRIDGE
        ]
        # Prefer mock_cli first in offline environments when present
        cli_ids.sort(key=lambda pid: (0 if pid == "mock_cli" else 1, pid))
        return cli_ids

    async def _load_provider_cli_metadata(
        self,
        provider_id: str,
    ) -> tuple[CliConfig | None, str | None, list[str]]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT secret_ref, cli_config_json FROM providers WHERE id = ?;",
                (provider_id,),
            )
            row = await cur.fetchone()
            await cur.close()

            q_cur = await conn.execute(
                "SELECT id FROM quota_buckets WHERE provider_id = ?;",
                (provider_id,),
            )
            _q = await q_cur.fetchall()
            await q_cur.close()
        finally:
            await conn.close()

        if row is None:
            return None, None, []
        raw_cli = json.loads(str(row["cli_config_json"] or "{}"))
        cli_cfg = CliConfig.model_validate(raw_cli) if raw_cli and "binary" in raw_cli else None
        secret_ref = str(row["secret_ref"]) if row["secret_ref"] else None
        return cli_cfg, secret_ref, []

    async def _find_run_approvals(self, run_id: str) -> tuple[str | None, str | None]:
        """Find latest DAG_PLAN and MERGE_WORKTREE approval IDs associated with run_id."""
        items = await self._approvals.list_approvals()
        plan_id: str | None = None
        merge_id: str | None = None
        for item in items:
            if item.payload.get("run_id") != run_id:
                continue
            if item.approval_type == ApprovalType.DAG_PLAN and plan_id is None:
                plan_id = item.id
            elif item.approval_type == ApprovalType.MERGE_WORKTREE and merge_id is None:
                merge_id = item.id
        return plan_id, merge_id

    async def _insert_dag_tasks(
        self,
        run_id: str,
        tasks: Sequence[DagTaskSpec],
        *,
        max_review_cycles: int = 4,
    ) -> None:
        conn = await self._db.open_connection()
        try:
            for spec in tasks:
                task_id = uuid4().hex
                init_status = (
                    DagTaskStatus.BLOCKED.value
                    if spec.depends_on
                    else DagTaskStatus.PENDING.value
                )
                await conn.execute(
                    """
                    INSERT INTO dag_tasks (
                        id, run_id, task_key, title, description, depends_on_json,
                        assigned_provider_id, assigned_model_id, allowed_paths_json,
                        forbidden_paths_json, verification_commands_json, status,
                        attempt_count, max_attempts, tier_role, tier_label,
                        review_cycle, max_review_cycles, review_history_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'coder', 'Кодер · Eco', 0, ?, '[]');
                    """,
                    (
                        task_id,
                        run_id,
                        spec.task_key,
                        spec.title,
                        spec.description,
                        json.dumps(spec.depends_on, ensure_ascii=False),
                        spec.assigned_provider_id,
                        spec.assigned_model_id,
                        json.dumps(spec.allowed_paths, ensure_ascii=False),
                        json.dumps(spec.forbidden_paths, ensure_ascii=False),
                        json.dumps(spec.verification_commands, ensure_ascii=False),
                        init_status,
                        spec.max_attempts,
                        max_review_cycles,
                    ),
                )
            await conn.commit()
        finally:
            await conn.close()

    async def _hydrate_run(self, run_id: str) -> OrchestratorRun | None:
        conn = await self._db.open_connection()
        try:
            r_cur = await conn.execute("SELECT * FROM orchestrator_runs WHERE id = ?;", (run_id,))
            run_row = await r_cur.fetchone()
            await r_cur.close()
            if run_row is None:
                return None

            t_cur = await conn.execute(
                "SELECT * FROM dag_tasks WHERE run_id = ? ORDER BY rowid ASC;",
                (run_id,),
            )
            task_rows = list(await t_cur.fetchall())
            await t_cur.close()

            w_cur = await conn.execute(
                "SELECT * FROM worktrees WHERE run_id = ? ORDER BY created_at ASC;",
                (run_id,),
            )
            wt_rows = list(await w_cur.fetchall())
            await w_cur.close()
        finally:
            await conn.close()

        raw_plan = json.loads(str(run_row["dag_plan_json"] or "{}"))
        dag_plan: DagPlan | None = None
        levels: list[list[str]] = []
        if raw_plan and "tasks" in raw_plan:
            with contextlib.suppress(Exception):
                dag_plan = DagPlan.model_validate(raw_plan)
                _, levels = self._planner.validate_plan(dag_plan)

        wt_by_task: dict[str, dict[str, Any]] = {}
        worktrees: list[WorktreeInfo] = []
        for wr in wt_rows:
            tid = str(wr["dag_task_id"])
            wt_dict = dict(wr)
            wt_by_task[tid] = wt_dict
            insp = self._task_inspections.get(tid)
            worktrees.append(
                WorktreeInfo(
                    id=str(wr["id"]),
                    run_id=str(wr["run_id"]),
                    dag_task_id=tid,
                    branch_name=str(wr["branch_name"]),
                    worktree_path=str(wr["worktree_path"]),
                    base_commit=str(wr["base_commit"]),
                    head_commit=str(wr["head_commit"]) if wr["head_commit"] else None,
                    status=WorktreeStatus(str(wr["status"])),
                    pending_cleanup=bool(wr["pending_cleanup"]),
                    boundary_ok=insp.boundary_ok if insp is not None else True,
                    boundary_violations=list(insp.violations) if insp is not None else [],
                    changed_files=list(insp.changed_files) if insp is not None else [],
                    diff_patch=insp.diff_patch if insp is not None else "",
                    created_at=str(wr["created_at"]),
                    removed_at=str(wr["removed_at"]) if wr["removed_at"] else None,
                )
            )

        spec_by_key = {t.task_key: t for t in dag_plan.tasks} if dag_plan else {}
        tasks: list[DagTaskStatusItem] = []
        all_violations: list[str] = []
        overall_boundary_ok = True

        for tr in task_rows:
            tid = str(tr["id"])
            tkey = str(tr["task_key"])
            wt_meta = wt_by_key = wt_by_task.get(tid)
            insp = self._task_inspections.get(tid)

            # Live refresh diff if worktree exists cleanly and no cached inspection yet
            if insp is None and wt_by_key is not None:
                wt_path = Path(str(wt_by_key["worktree_path"]))
                if wt_path.is_dir():
                    with contextlib.suppress(Exception):
                        insp = await self._worktrees.inspect_worktree(
                            worktree_path=wt_path,
                            base_commit=str(wt_by_key["base_commit"]),
                            task_key=tkey,
                            allowed_paths=json.loads(str(tr["allowed_paths_json"])),
                            forbidden_paths=json.loads(str(tr["forbidden_paths_json"])),
                        )
                        self._task_inspections[tid] = insp

            if insp is not None and not insp.boundary_ok:
                overall_boundary_ok = False
                all_violations.extend(insp.violations)

            tr_d = dict(tr)
            acceptance = spec_by_key[tkey].acceptance_criteria if tkey in spec_by_key else []
            raw_hist = json.loads(str(tr_d.get("review_history_json") or "[]"))
            rev_history = [
                ReviewerFeedbackEntry.model_validate(item)
                for item in raw_hist
                if isinstance(item, dict)
            ]
            raw_verdict = tr_d.get("reviewer_verdict")
            raw_tier_role = str(tr_d.get("tier_role") or "coder")
            if raw_tier_role not in {"architect", "coder", "tester"}:
                raw_tier_role = "coder"
            tasks.append(
                DagTaskStatusItem(
                    id=tid,
                    run_id=run_id,
                    task_key=tkey,
                    title=str(tr["title"]),
                    description=str(tr["description"]),
                    depends_on=json.loads(str(tr["depends_on_json"])),
                    assigned_provider_id=str(tr["assigned_provider_id"]),
                    assigned_model_id=str(tr["assigned_model_id"]) if tr["assigned_model_id"] else None,
                    allowed_paths=json.loads(str(tr["allowed_paths_json"])),
                    forbidden_paths=json.loads(str(tr["forbidden_paths_json"])),
                    verification_commands=json.loads(str(tr["verification_commands_json"])),
                    acceptance_criteria=acceptance,
                    status=DagTaskStatus(str(tr["status"])),
                    attempt_count=int(tr["attempt_count"]),
                    max_attempts=int(tr["max_attempts"]),
                    tier_role=raw_tier_role,  # type: ignore[arg-type]
                    tier_label=str(tr_d.get("tier_label") or "Кодер · Eco"),
                    review_cycle=int(tr_d.get("review_cycle") or 0),
                    max_review_cycles=int(tr_d.get("max_review_cycles") or 4),
                    reviewer_verdict=str(raw_verdict) if raw_verdict else None,  # type: ignore[arg-type]
                    review_history=rev_history,
                    last_stderr=str(tr["last_stderr"]) if tr["last_stderr"] else None,
                    report_path=str(tr["report_path"]) if tr["report_path"] else None,
                    report_content=insp.report_content if insp is not None else None,
                    exit_code=int(tr["exit_code"]) if tr["exit_code"] is not None else None,
                    worktree_path=str(wt_meta["worktree_path"]) if wt_meta else None,
                    branch_name=str(wt_meta["branch_name"]) if wt_meta else None,
                    boundary_ok=insp.boundary_ok if insp is not None else True,
                    boundary_violations=list(insp.violations) if insp is not None else [],
                    changed_files=list(insp.changed_files) if insp is not None else [],
                    diff_patch=insp.diff_patch if insp is not None else "",
                    started_at=str(tr["started_at"]) if tr["started_at"] else None,
                    completed_at=str(tr["completed_at"]) if tr["completed_at"] else None,
                )
            )

        plan_approval_id, merge_approval_id = await self._find_run_approvals(run_id)
        run_d = dict(run_row)
        run_mode_raw = str(run_d.get("orchestration_mode") or "strict_three_tier")
        run_mode: Literal["standard", "strict_three_tier"] = (
            "standard" if run_mode_raw == "standard" else "strict_three_tier"
        )
        run_risk_raw = str(run_d.get("risk_level") or "NORMAL")
        run_risk: Literal["NORMAL", "HIGH_RISK"] = (
            "HIGH_RISK" if run_risk_raw == "HIGH_RISK" else "NORMAL"
        )
        raw_hits = json.loads(str(run_d.get("immutable_core_hits_json") or "[]"))

        return OrchestratorRun(
            id=str(run_row["id"]),
            project_id=str(run_row["project_id"]),
            conversation_id=str(run_row["conversation_id"]) if run_row["conversation_id"] else None,
            goal_summary=dag_plan.goal_summary if dag_plan else "",
            planner_model_id=str(run_row["planner_model_id"]),
            status=OrchestratorRunStatus(str(run_row["status"])),
            base_branch=str(run_row["base_branch"]),
            base_commit=str(run_row["base_commit"]),
            rollback_tag=str(run_row["rollback_tag"]),
            dag_plan=dag_plan,
            execution_levels=levels,
            approval_id=plan_approval_id,
            merge_approval_id=merge_approval_id,
            summary_report_md=str(run_row["summary_report_md"]) if run_row["summary_report_md"] else None,
            boundary_ok=overall_boundary_ok,
            boundary_violations=all_violations,
            total_cost_usd=float(run_row["total_cost_usd"] or 0.0),
            orchestration_mode=run_mode,
            max_review_cycles=int(run_d.get("max_review_cycles") or 4),
            budget_limit_usd=float(run_d.get("budget_limit_usd") or 5.0),
            is_self_repo=bool(run_d.get("is_self_repo")),
            risk_level=run_risk,
            immutable_core_hits=[str(h) for h in raw_hits],
            architect_tier_label="Архитектор · Flagship",
            created_at=str(run_row["created_at"]),
            updated_at=str(run_row["updated_at"]),
            completed_at=str(run_row["completed_at"]) if run_row["completed_at"] else None,
            tasks=tasks,
            worktrees=worktrees,
        )

    async def list_runs(self, *, project_id: str | None = None) -> list[OrchestratorRun]:
        conn = await self._db.open_connection()
        try:
            if project_id:
                cur = await conn.execute(
                    "SELECT id FROM orchestrator_runs WHERE project_id = ? ORDER BY created_at DESC;",
                    (project_id,),
                )
            else:
                cur = await conn.execute(
                    "SELECT id FROM orchestrator_runs ORDER BY created_at DESC;"
                )
            ids = [str(r["id"]) for r in await cur.fetchall()]
            await cur.close()
        finally:
            await conn.close()

        runs: list[OrchestratorRun] = []
        for rid in ids:
            hydrated = await self._hydrate_run(rid)
            if hydrated is not None:
                runs.append(hydrated)
        return runs

    async def get_run(self, run_id: str) -> OrchestratorRun | None:
        return await self._hydrate_run(run_id)

    async def create_run(self, req: OrchestratorRunCreateRequest) -> OrchestratorRun:
        """Preflight project repo, build Zero-Collision DAG plan, and create HITL DAG_PLAN approval."""
        project = await self._project_service.get_project(req.project_id)
        if project is None:
            raise OrchestratorNotFoundError(f"Project {req.project_id!r} not found.")

        run_id = uuid4().hex
        preflight = await self._worktrees.preflight_repo(
            project_root=Path(project.root_path),
            run_id=run_id,
            create_rollback_tag=True,
            allow_dirty=False,
        )
        planner_model_id = await self._resolve_planner_model_id(req.planner_model_id)
        cli_providers = await self._available_cli_providers()

        agents_md_excerpt = ""
        agents_file = preflight.repo_root / "AGENTS.md"
        if agents_file.is_file():
            with contextlib.suppress(OSError):
                agents_md_excerpt = agents_file.read_text(encoding="utf-8", errors="replace")[:2500]

        obsidian_snippets: list[str] = []
        if self._obsidian_search is not None:
            with contextlib.suppress(Exception):
                search_res = await self._obsidian_search.search(query=req.prompt[:180], top_k=4)
                chunks = getattr(search_res, "chunks", []) or []
                for ch in chunks:
                    title = getattr(ch, "note_title", "")
                    snippet = getattr(ch, "content", "")[:240]
                    if title or snippet:
                        obsidian_snippets.append(f"[{title}] {snippet}")

        effective_hint: str | None = req.execution_mode_hint
        if effective_hint is None and req.orchestration_mode == "strict_three_tier":
            effective_hint = "strict_three_tier"

        plan, levels = await self._planner.build_plan(
            run_id=run_id,
            project_id=project.id,
            project_root=preflight.repo_root,
            prompt=req.prompt,
            base_branch=preflight.base_branch,
            planner_model_id=planner_model_id,
            available_cli_providers=cli_providers,
            execution_mode_hint=effective_hint,
            agents_md_excerpt=agents_md_excerpt,
            obsidian_snippets=obsidian_snippets,
        )

        # Ensure every task provider exists in providers table
        all_providers = {p.id for p in await self._registry.list_providers()}
        for t in plan.tasks:
            if t.assigned_provider_id not in all_providers:
                raise OrchestratorError(
                    f"Assigned provider {t.assigned_provider_id!r} is not registered."
                )

        # SelfEditGuard initial evaluation on planned paths and target repo root
        planned_paths: list[str] = [p for t in plan.tasks for p in t.allowed_paths]
        planned_paths.extend(p for step in plan.contract_freeze_steps for p in step.target_files)
        self_assess = self._self_guard.assess_paths(
            planned_paths,
            target_repo_root=preflight.repo_root,
        )
        if self_assess.is_self_repo:
            await self._audit.log_event(
                event_type="SELF_EDIT_GUARD_ACTIVE",
                actor="self_edit_guard",
                severity=AuditSeverity.INFO,
                target_type="orchestrator_run",
                target_id=run_id,
                payload={"repo_root": str(preflight.repo_root), "reason": self_assess.reason},
            )
        if self_assess.risk_level == "HIGH_RISK":
            await self._audit.log_event(
                event_type="IMMUTABLE_CORE_RISK_DETECTED",
                actor="self_edit_guard",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="orchestrator_run",
                target_id=run_id,
                payload={"hits": self_assess.immutable_core_hits},
            )

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO orchestrator_runs (
                    id, project_id, conversation_id, planner_model_id,
                    base_branch, base_commit, rollback_tag, status,
                    dag_plan_json, orchestration_mode, max_review_cycles,
                    budget_limit_usd, is_self_repo, risk_level,
                    immutable_core_hits_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    run_id,
                    project.id,
                    req.conversation_id,
                    planner_model_id,
                    preflight.base_branch,
                    preflight.base_commit,
                    preflight.rollback_tag,
                    OrchestratorRunStatus.AWAITING_PLAN_APPROVAL.value,
                    plan.model_dump_json(),
                    req.orchestration_mode,
                    req.max_review_cycles,
                    req.budget_limit_usd,
                    1 if self_assess.is_self_repo else 0,
                    self_assess.risk_level,
                    json.dumps(self_assess.immutable_core_hits, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._insert_dag_tasks(run_id, plan.tasks, max_review_cycles=req.max_review_cycles)

        await self._approvals.create_approval(
            approval_type=ApprovalType.DAG_PLAN,
            title=f"Утвердить DAG-план ({len(plan.tasks)} узл.) · {project.name}",
            description=plan.goal_summary,
            payload={
                "run_id": run_id,
                "project_id": project.id,
                "tasks": [t.task_key for t in plan.tasks],
                "execution_levels": levels,
                "rollback_tag": preflight.rollback_tag,
            },
        )
        await self._emit_run_status(
            run_id,
            OrchestratorRunStatus.AWAITING_PLAN_APPROVAL,
            f"DAG-план готов ({len(plan.tasks)} задач), ожидает утверждения.",
        )

        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def update_plan(
        self,
        run_id: str,
        body: OrchestratorPlanUpdateRequest,
    ) -> OrchestratorRun:
        """Allow editing DAG tasks/allowed_paths before plan approval, enforcing Zero-Collision rules."""
        run = await self._hydrate_run(run_id)
        if run is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")
        if run.status != OrchestratorRunStatus.AWAITING_PLAN_APPROVAL:
            raise OrchestratorConflictError(
                f"Cannot edit DAG plan in state {run.status.value}; expected AWAITING_PLAN_APPROVAL."
            )
        if run.dag_plan is None:
            raise OrchestratorError("Existing DAG plan payload is missing.")

        updated_plan = DagPlan(
            schema_version=run.dag_plan.schema_version,
            run_id=run_id,
            project_id=run.project_id,
            goal_summary=body.goal_summary if body.goal_summary is not None else run.dag_plan.goal_summary,
            planner_model_id=run.planner_model_id,
            base_branch=run.base_branch,
            contract_freeze_steps=(
                body.contract_freeze_steps
                if body.contract_freeze_steps is not None
                else run.dag_plan.contract_freeze_steps
            ),
            tasks=body.tasks,
            post_merge_verification_commands=(
                body.post_merge_verification_commands
                if body.post_merge_verification_commands is not None
                else run.dag_plan.post_merge_verification_commands
            ),
            agents_md_update_policy="orchestrator_only_after_merge",
        )
        validated_plan, _levels = self._planner.validate_plan(updated_plan)

        all_providers = {p.id for p in await self._registry.list_providers()}
        for t in validated_plan.tasks:
            if t.assigned_provider_id not in all_providers:
                raise DagValidationError([f"Unknown assigned_provider_id {t.assigned_provider_id!r}."])

        planned_paths = [p for t in validated_plan.tasks for p in t.allowed_paths]
        planned_paths.extend(p for step in validated_plan.contract_freeze_steps for p in step.target_files)
        self_assess = self._self_guard.assess_paths(planned_paths)

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                UPDATE orchestrator_runs
                SET dag_plan_json = ?,
                    risk_level = CASE WHEN ? = 'HIGH_RISK' THEN 'HIGH_RISK' ELSE risk_level END,
                    immutable_core_hits_json = CASE WHEN ? != '[]' THEN ? ELSE immutable_core_hits_json END,
                    updated_at = ?
                WHERE id = ?;
                """,
                (
                    validated_plan.model_dump_json(),
                    self_assess.risk_level,
                    json.dumps(self_assess.immutable_core_hits, ensure_ascii=False),
                    json.dumps(self_assess.immutable_core_hits, ensure_ascii=False),
                    now,
                    run_id,
                ),
            )
            await conn.execute("DELETE FROM dag_tasks WHERE run_id = ?;", (run_id,))
            await conn.commit()
        finally:
            await conn.close()

        await self._insert_dag_tasks(
            run_id,
            validated_plan.tasks,
            max_review_cycles=run.max_review_cycles,
        )
        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def approve_and_start(
        self,
        run_id: str,
        body: OrchestratorApproveRequest | None = None,
    ) -> OrchestratorRun:
        """Approve DAG_PLAN HITL request and start asynchronous Contract Freeze + Worktree Execution."""
        run = await self._hydrate_run(run_id)
        if run is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")
        if run.status != OrchestratorRunStatus.AWAITING_PLAN_APPROVAL:
            raise OrchestratorConflictError(
                f"Cannot approve run {run_id!r} in state {run.status.value}."
            )

        if run.approval_id:
            approval = await self._approvals.get_approval(run.approval_id)
            if approval is not None and approval.status == ApprovalStatus.REJECTED:
                raise OrchestratorConflictError("DAG plan approval was rejected by user.")
            if approval is not None and approval.status == ApprovalStatus.PENDING:
                with contextlib.suppress(ApprovalStateError):
                    await self._approvals.resolve_approval(
                        approval_id=approval.id,
                        decision="APPROVED",
                        decision_note=body.decision_note if body else None,
                    )

        await self._update_run_status(run_id, OrchestratorRunStatus.CONTRACT_FREEZING)
        await self._audit.log_event(
            event_type="ORCHESTRATOR_PLAN_APPROVED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="orchestrator_run",
            target_id=run_id,
            payload={"project_id": run.project_id, "tasks_count": len(run.tasks)},
        )
        await self._emit_run_status(
            run_id,
            OrchestratorRunStatus.CONTRACT_FREEZING,
            "План утверждён. Применяется Contract Freeze...",
        )

        bg_task = asyncio.create_task(self._execute_run_pipeline(run_id))
        self._active_tasks[run_id] = bg_task

        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def _update_run_status(
        self,
        run_id: str,
        status_val: OrchestratorRunStatus,
        *,
        base_commit: str | None = None,
        summary_report_md: str | None = None,
        completed: bool = False,
    ) -> None:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            fields = ["status = ?", "updated_at = ?"]
            params: list[Any] = [status_val.value, now]
            if base_commit is not None:
                fields.append("base_commit = ?")
                params.append(base_commit)
            if summary_report_md is not None:
                fields.append("summary_report_md = ?")
                params.append(summary_report_md)
            if completed:
                fields.append("completed_at = ?")
                params.append(now)
            params.append(run_id)
            await conn.execute(
                f"UPDATE orchestrator_runs SET {', '.join(fields)} WHERE id = ?;",
                params,
            )
            await conn.commit()
        finally:
            await conn.close()

    async def _update_task_row(
        self,
        dag_task_id: str,
        *,
        status_val: DagTaskStatus,
        attempt_count: int | None = None,
        last_stderr: str | None = None,
        report_path: str | None = None,
        exit_code: int | None = None,
        started_at: str | None = None,
        completed_at: str | None = None,
        tier_role: Literal["architect", "coder", "tester"] | None = None,
        tier_label: str | None = None,
        review_cycle: int | None = None,
        reviewer_verdict: str | None = None,
        review_history: Sequence[ReviewerFeedbackEntry] | None = None,
    ) -> None:
        conn = await self._db.open_connection()
        try:
            fields = ["status = ?"]
            params: list[Any] = [status_val.value]
            if attempt_count is not None:
                fields.append("attempt_count = ?")
                params.append(attempt_count)
            if last_stderr is not None:
                fields.append("last_stderr = ?")
                params.append(self._redactor.redact(last_stderr)[-4000:])
            if report_path is not None:
                fields.append("report_path = ?")
                params.append(report_path)
            if exit_code is not None:
                fields.append("exit_code = ?")
                params.append(exit_code)
            if started_at is not None:
                fields.append("started_at = ?")
                params.append(started_at)
            if completed_at is not None:
                fields.append("completed_at = ?")
                params.append(completed_at)
            if tier_role is not None:
                fields.append("tier_role = ?")
                params.append(tier_role)
            if tier_label is not None:
                fields.append("tier_label = ?")
                params.append(tier_label)
            if review_cycle is not None:
                fields.append("review_cycle = ?")
                params.append(review_cycle)
            if reviewer_verdict is not None:
                fields.append("reviewer_verdict = ?")
                params.append(reviewer_verdict)
            if review_history is not None:
                fields.append("review_history_json = ?")
                params.append(
                    json.dumps(
                        [item.model_dump(mode="json") for item in review_history],
                        ensure_ascii=False,
                    )
                )
            params.append(dag_task_id)
            await conn.execute(
                f"UPDATE dag_tasks SET {', '.join(fields)} WHERE id = ?;",
                params,
            )
            await conn.commit()
        finally:
            await conn.close()

    async def _record_run_cost_and_risk(
        self,
        run_id: str,
        *,
        add_cost_usd: float = 0.0,
        new_hits: Sequence[str] = (),
    ) -> float:
        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT total_cost_usd, risk_level, immutable_core_hits_json FROM orchestrator_runs WHERE id = ?;",
                (run_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                return 0.0
            updated_cost = round(float(row["total_cost_usd"] or 0.0) + max(0.0, add_cost_usd), 6)
            existing_hits = json.loads(str(row["immutable_core_hits_json"] or "[]"))
            merged_hits = sorted({*(str(x) for x in existing_hits), *(str(x) for x in new_hits)})
            risk = "HIGH_RISK" if (merged_hits or str(row["risk_level"]) == "HIGH_RISK") else "NORMAL"
            await conn.execute(
                """
                UPDATE orchestrator_runs
                SET total_cost_usd = ?,
                    risk_level = ?,
                    immutable_core_hits_json = ?,
                    updated_at = ?
                WHERE id = ?;
                """,
                (updated_cost, risk, json.dumps(merged_hits, ensure_ascii=False), now, run_id),
            )
            await conn.commit()
            return updated_cost
        finally:
            await conn.close()

    async def _resolve_role_model_label(
        self,
        *,
        provider_id: str,
        requested_model_id: str | None,
        prefer_tiers: tuple[CostTier, ...],
        fallback_label: str,
    ) -> str:
        if requested_model_id:
            return requested_model_id
        providers = await self._registry.list_providers()
        for p in providers:
            if p.id == provider_id and p.models:
                return p.models[0].id
        for p in providers:
            if not p.enabled:
                continue
            for m in p.models:
                if m.enabled and m.cost_tier in prefer_tiers:
                    return m.id
        return fallback_label

    async def _evaluate_tester_review(
        self,
        *,
        spec: DagTaskSpec,
        worker_exit_code: int,
        inspection: WorktreeDiffInspection,
        verify_logs: str,
        failure_reasons: list[str],
        cycle: int,
    ) -> ReviewerVerdictTuple:
        """Level 3 (Balanced) Tester/Reviewer evaluation of verify_commands logs + git diff."""
        if failure_reasons:
            fixes: list[str] = []
            for reason in failure_reasons:
                if "PATH_BOUNDARY_VIOLATION" in reason:
                    fixes.append("Откатить изменения вне allowed_paths и работать только в разрешённых файлах.")
                elif "Verification command" in reason:
                    fixes.append("Исправить ошибки тестов/линтера в коде и добиться exit code 0 для verify_commands.")
                else:
                    fixes.append(f"Устранить ошибку выполнения: {reason[:180]}")
            return ("CHANGES_REQUESTED", "\n".join(failure_reasons), fixes, 0.0004)

        if self._reviewer_caller is not None:
            return await self._reviewer_caller(spec, inspection.diff_patch, verify_logs, cycle)

        # Deterministic diff review against Architect criteria & defect markers
        if _DIFF_ADDED_REVIEWER_FAIL_RE.search(inspection.diff_patch):
            return (
                "CHANGES_REQUESTED",
                (
                    f"Ревью Тестировщика (Круг {cycle}): в git diff обнаружен дефект (# REVIEWER_FAIL). "
                    "Код не соответствует acceptance criteria Архитектора и требует доработки."
                ),
                [
                    "Удалить дефектный фрагмент / исправить логику обработки граничных случаев.",
                    "Убедиться, что все команды проверки (verify_commands) зелёные.",
                ],
                0.0006,
            )

        return ("APPROVED", "", [], 0.0005)

    async def _sanitize_worktree_violations(
        self,
        *,
        worktree_path: Path,
        task_key: str,
        allowed_paths: Sequence[str],
        forbidden_paths: Sequence[str],
        changed_files: Sequence[OrchestratorDiffFile],
    ) -> None:
        """Reset/remove illegal file modifications before starting a SELF_HEALING attempt."""
        report_rel = expected_task_report_path(task_key)
        for df in changed_files:
            if df.within_allowed_paths or df.path.lower() == report_rel.lower():
                continue
            ok, _ = is_path_within_boundaries(
                df.path,
                allowed_paths=allowed_paths,
                forbidden_paths=forbidden_paths,
                shared_forbidden_paths=self._planner.shared_forbidden_paths,
            )
            if ok:
                continue
            # Try restoring tracked file cleanly, or unlink untracked file outside boundaries.
            proc = await asyncio.create_subprocess_exec(
                "git",
                "-C",
                str(worktree_path),
                "ls-files",
                "--error-unmatch",
                df.path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            is_tracked = (await proc.wait()) == 0
            if is_tracked:
                restore_proc = await asyncio.create_subprocess_exec(
                    "git",
                    "-C",
                    str(worktree_path),
                    "checkout",
                    "HEAD",
                    "--",
                    df.path,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await restore_proc.wait()
            else:
                target = worktree_path / df.path
                if target.is_file():
                    with contextlib.suppress(OSError):
                        target.unlink()

    async def _execute_single_task(
        self,
        *,
        run_id: str,
        project_root: Path,
        base_commit: str,
        task: DagTaskStatusItem,
        spec: DagTaskSpec,
        sem: asyncio.Semaphore,
        orchestration_mode: Literal["standard", "strict_three_tier"] = "strict_three_tier",
        max_review_cycles: int = 4,
        budget_limit_usd: float = 5.0,
    ) -> DagTaskStatus:
        async with sem:
            wt_info = await self._worktrees.create_worktree(
                run_id=run_id,
                dag_task_id=task.id,
                task_key=task.task_key,
                project_root=project_root,
                base_commit=base_commit,
            )
            wt_path = Path(wt_info.worktree_path)
            started_ts = utc_now_iso()
            strict_mode = orchestration_mode == "strict_three_tier"
            effective_cycles = (
                (1 if spec.max_attempts == 1 else max(1, max_review_cycles))
                if strict_mode
                else spec.max_attempts
            )
            coder_model = await self._resolve_role_model_label(
                provider_id=spec.assigned_provider_id,
                requested_model_id=spec.assigned_model_id,
                prefer_tiers=(CostTier.LOCAL_FREE, CostTier.CHEAP_API),
                fallback_label="eco-coder",
            )
            tester_model = await self._resolve_role_model_label(
                provider_id="",
                requested_model_id=None,
                prefer_tiers=(CostTier.CHEAP_API, CostTier.SUBSCRIPTION),
                fallback_label="balanced-reviewer",
            )

            await self._update_task_row(
                task.id,
                status_val=DagTaskStatus.WORKTREE_READY,
                started_at=started_ts,
                tier_role="coder",
                tier_label="Кодер · Eco",
                review_cycle=0,
            )
            await self._emit_task_update(
                run_id=run_id,
                dag_task_id=task.id,
                task_key=task.task_key,
                status_val=DagTaskStatus.WORKTREE_READY,
                attempt_count=0,
                worktree_path=wt_info.worktree_path,
                branch_name=wt_info.branch_name,
                tier_role="coder",
                tier_label="Кодер · Eco",
                review_cycle=0,
                max_review_cycles=effective_cycles,
            )

            cli_cfg, secret_ref, quota_pats = await self._load_provider_cli_metadata(
                spec.assigned_provider_id
            )
            last_feedback = ""
            last_fixes: list[str] = []
            last_inspection: WorktreeDiffInspection | None = None
            review_history: list[ReviewerFeedbackEntry] = []

            for cycle in range(1, effective_cycles + 1):
                phase_status = (
                    DagTaskStatus.RUNNING if cycle == 1 else DagTaskStatus.SELF_HEALING
                )
                await self._update_task_row(
                    task.id,
                    status_val=phase_status,
                    attempt_count=cycle,
                    tier_role="coder",
                    tier_label="Кодер · Eco",
                    review_cycle=cycle,
                )
                await self._emit_task_update(
                    run_id=run_id,
                    dag_task_id=task.id,
                    task_key=task.task_key,
                    status_val=phase_status,
                    attempt_count=cycle,
                    worktree_path=wt_info.worktree_path,
                    branch_name=wt_info.branch_name,
                    tier_role="coder",
                    tier_label="Кодер · Eco",
                    review_cycle=cycle,
                    max_review_cycles=effective_cycles,
                )

                # Reset out-of-bounds files from prior failed attempt before re-running.
                if cycle > 1 and last_inspection is not None and not last_inspection.boundary_ok:
                    await self._sanitize_worktree_violations(
                        worktree_path=wt_path,
                        task_key=task.task_key,
                        allowed_paths=spec.allowed_paths,
                        forbidden_paths=spec.forbidden_paths,
                        changed_files=last_inspection.changed_files,
                    )

                worker_prompt = spec.description
                if last_feedback:
                    fixes_block = "\n".join(f"- {fx}" for fx in last_fixes)
                    worker_prompt = (
                        f"{spec.description}\n\n"
                        f"[TESTER REVIEW BUG REPORT cycle={cycle}/{effective_cycles}]:\n"
                        f"{last_feedback}\n"
                        + (f"\nТребуемые правки:\n{fixes_block}\n" if fixes_block else "")
                    )

                result = await self._cli_runner.run_worker_task(
                    run_id=run_id,
                    dag_task_id=task.id,
                    task_key=task.task_key,
                    provider_id=spec.assigned_provider_id,
                    cli_config=cli_cfg,
                    secret_ref=secret_ref,
                    quota_patterns=quota_pats,
                    worktree_path=wt_path,
                    prompt=worker_prompt,
                    allowed_paths=spec.allowed_paths,
                    attempt=cycle,
                    timeout_sec=float(spec.timeout_sec),
                )

                if result.aborted:
                    await self._update_task_row(
                        task.id,
                        status_val=DagTaskStatus.FAILED,
                        attempt_count=cycle,
                        last_stderr="Aborted by user or shutdown.",
                        exit_code=result.exit_code,
                        completed_at=utc_now_iso(),
                    )
                    await self._emit_task_update(
                        run_id=run_id,
                        dag_task_id=task.id,
                        task_key=task.task_key,
                        status_val=DagTaskStatus.FAILED,
                        attempt_count=cycle,
                        error_summary="Aborted",
                        tier_role="coder",
                        tier_label="Кодер · Eco",
                        review_cycle=cycle,
                        max_review_cycles=effective_cycles,
                    )
                    return DagTaskStatus.FAILED

                # Level 3 — Balanced Tester / Reviewer phase
                await self._update_task_row(
                    task.id,
                    status_val=DagTaskStatus.VERIFYING,
                    tier_role="tester",
                    tier_label="Тестировщик · Balanced",
                    review_cycle=cycle,
                )
                await self._emit_task_update(
                    run_id=run_id,
                    dag_task_id=task.id,
                    task_key=task.task_key,
                    status_val=DagTaskStatus.VERIFYING,
                    attempt_count=cycle,
                    tier_role="tester",
                    tier_label="Тестировщик · Balanced",
                    review_cycle=cycle,
                    max_review_cycles=effective_cycles,
                )

                inspection = await self._worktrees.inspect_worktree(
                    worktree_path=wt_path,
                    base_commit=base_commit,
                    task_key=task.task_key,
                    allowed_paths=spec.allowed_paths,
                    forbidden_paths=spec.forbidden_paths,
                )
                self._task_inspections[task.id] = inspection
                last_inspection = inspection

                # Check Immutable Guardrail Lock hits immediately on touched files
                changed_paths = [df.path for df in inspection.changed_files]
                core_assess = self._self_guard.assess_paths(
                    changed_paths,
                    target_repo_root=project_root,
                )
                if core_assess.immutable_core_hits:
                    await self._record_run_cost_and_risk(
                        run_id,
                        new_hits=core_assess.immutable_core_hits,
                    )
                    await self._audit.log_event(
                        event_type="IMMUTABLE_CORE_HIGH_RISK",
                        actor=spec.assigned_provider_id,
                        severity=AuditSeverity.SECURITY_BLOCK,
                        target_type="dag_task",
                        target_id=task.id,
                        payload={
                            "run_id": run_id,
                            "task_key": task.task_key,
                            "hits": core_assess.immutable_core_hits,
                        },
                    )

                failure_reasons: list[str] = []
                if result.exit_code != 0:
                    failure_reasons.append(
                        f"Worker exited with code {result.exit_code}: {result.stderr_text.strip() or result.stdout_text[-400:]}"
                    )
                if not inspection.boundary_ok:
                    failure_reasons.append(
                        f"PATH_BOUNDARY_VIOLATION: {'; '.join(inspection.violations)}"
                    )
                    await self._audit.log_event(
                        event_type="ORCHESTRATOR_BOUNDARY_VIOLATION",
                        actor=spec.assigned_provider_id,
                        severity=AuditSeverity.SECURITY_BLOCK,
                        target_type="dag_task",
                        target_id=task.id,
                        payload={
                            "run_id": run_id,
                            "task_key": task.task_key,
                            "attempt": cycle,
                            "violations": inspection.violations,
                        },
                    )
                if not inspection.report_exists:
                    failure_reasons.append(
                        f"Missing or empty worker report at {inspection.report_rel_path}"
                    )

                verify_logs_parts: list[str] = []
                verify_ok = True
                if not failure_reasons:
                    for cmd in spec.verification_commands:
                        v_res = await self._cli_runner.run_verification_command(
                            run_id=run_id,
                            dag_task_id=task.id,
                            command=cmd,
                            cwd=wt_path,
                        )
                        verify_logs_parts.append(
                            f"$ {cmd} (exit {v_res.exit_code})\n{v_res.stdout_text[-600:]}\n{v_res.stderr_text[-400:]}"
                        )
                        if v_res.exit_code != 0:
                            verify_ok = False
                            failure_reasons.append(
                                f"Verification command `{cmd}` failed (exit {v_res.exit_code}): {v_res.stderr_text.strip()}"
                            )
                            break

                verify_logs = "\n---\n".join(verify_logs_parts)

                if strict_mode:
                    verdict, bug_report, suggested_fixes, review_cost = await self._evaluate_tester_review(
                        spec=spec,
                        worker_exit_code=result.exit_code,
                        inspection=inspection,
                        verify_logs=verify_logs,
                        failure_reasons=failure_reasons,
                        cycle=cycle,
                    )
                else:
                    verdict = "APPROVED" if not failure_reasons else "CHANGES_REQUESTED"
                    bug_report = "\n".join(failure_reasons)
                    suggested_fixes = []
                    review_cost = 0.0

                total_run_cost = await self._record_run_cost_and_risk(
                    run_id,
                    add_cost_usd=0.0003 + review_cost,
                )

                budget_exceeded = budget_limit_usd > 0 and total_run_cost >= budget_limit_usd
                will_escalate = (
                    verdict != "APPROVED"
                    and (cycle >= effective_cycles or budget_exceeded)
                )
                entry_verdict: Literal["APPROVED", "CHANGES_REQUESTED", "ESCALATED"] = (
                    "ESCALATED" if will_escalate else verdict
                )
                review_history.append(
                    ReviewerFeedbackEntry(
                        cycle=cycle,
                        coder_model=coder_model,
                        tester_model=tester_model,
                        verify_passed=verify_ok and not failure_reasons,
                        verdict=entry_verdict,
                        bug_report=bug_report,
                        suggested_fixes=suggested_fixes,
                        test_logs_excerpt=verify_logs[:600],
                        cost_usd=review_cost,
                        created_at=utc_now_iso(),
                    )
                )

                if verdict == "APPROVED" and not failure_reasons:
                    try:
                        final_insp = await self._worktrees.commit_worktree_if_dirty(
                            worktree_id=wt_info.id,
                            worktree_path=wt_path,
                            base_commit=base_commit,
                            run_id=run_id,
                            task_key=task.task_key,
                            allowed_paths=spec.allowed_paths,
                            forbidden_paths=spec.forbidden_paths,
                        )
                        self._task_inspections[task.id] = final_insp
                    except BoundaryViolationError as exc:
                        failure_reasons.append(str(exc))
                        verdict = "CHANGES_REQUESTED"
                        bug_report = str(exc)

                if verdict == "APPROVED" and not failure_reasons:
                    await self._update_task_row(
                        task.id,
                        status_val=DagTaskStatus.COMPLETED,
                        attempt_count=cycle,
                        last_stderr="",
                        report_path=inspection.report_rel_path if inspection.report_exists else None,
                        exit_code=0,
                        completed_at=utc_now_iso(),
                        tier_role="tester",
                        tier_label="Тестировщик · Balanced",
                        review_cycle=cycle,
                        reviewer_verdict="APPROVED",
                        review_history=review_history,
                    )
                    await self._emit_task_update(
                        run_id=run_id,
                        dag_task_id=task.id,
                        task_key=task.task_key,
                        status_val=DagTaskStatus.COMPLETED,
                        attempt_count=cycle,
                        verification_summary=(
                            f"APPROVED на круге {cycle}/{effective_cycles} "
                            f"({len(inspection.changed_files)} файлов, verify_commands OK)"
                        ),
                        worktree_path=wt_info.worktree_path,
                        branch_name=wt_info.branch_name,
                        boundary_ok=True,
                        boundary_violations=[],
                        tier_role="tester",
                        tier_label="Тестировщик · Balanced",
                        review_cycle=cycle,
                        max_review_cycles=effective_cycles,
                        reviewer_verdict="APPROVED",
                    )
                    return DagTaskStatus.COMPLETED

                last_feedback = bug_report or "\n".join(failure_reasons)
                last_fixes = suggested_fixes
                if will_escalate:
                    reason_tag = (
                        f"Превышен бюджет (${total_run_cost:.4f} >= ${budget_limit_usd:.2f})"
                        if budget_exceeded
                        else f"Исчерпан лимит кругов ревью ({cycle}/{effective_cycles})"
                    )
                    await self._update_task_row(
                        task.id,
                        status_val=DagTaskStatus.ESCALATED,
                        attempt_count=cycle,
                        last_stderr=f"{reason_tag}\n{last_feedback}",
                        report_path=inspection.report_rel_path if inspection.report_exists else None,
                        exit_code=result.exit_code,
                        completed_at=utc_now_iso(),
                        tier_role="tester",
                        tier_label="Тестировщик · Balanced",
                        review_cycle=cycle,
                        reviewer_verdict="ESCALATED",
                        review_history=review_history,
                    )
                    await self._approvals.create_approval(
                        approval_type=ApprovalType.ESCALATION_OVERRIDE,
                        title=f"Эскалация {task.task_key} ({reason_tag})",
                        description=last_feedback[:500] or "Требуется вмешательство пользователя или Flagship.",
                        payload={
                            "run_id": run_id,
                            "dag_task_id": task.id,
                            "task_key": task.task_key,
                            "review_cycle": cycle,
                            "max_review_cycles": effective_cycles,
                            "budget_exceeded": budget_exceeded,
                            "bug_report": last_feedback[:1500],
                        },
                    )
                    await self._audit.log_event(
                        event_type="ORCHESTRATOR_BUDGET_EXCEEDED"
                        if budget_exceeded
                        else "ORCHESTRATOR_REVIEW_CYCLE_LIMIT",
                        actor="orchestrator_reviewer",
                        severity=AuditSeverity.WARN,
                        target_type="dag_task",
                        target_id=task.id,
                        payload={
                            "run_id": run_id,
                            "task_key": task.task_key,
                            "cycle": cycle,
                            "max_review_cycles": effective_cycles,
                            "total_cost_usd": total_run_cost,
                        },
                    )
                    await self._emit_task_update(
                        run_id=run_id,
                        dag_task_id=task.id,
                        task_key=task.task_key,
                        status_val=DagTaskStatus.ESCALATED,
                        attempt_count=cycle,
                        verification_summary=f"{reason_tag}; эскалация в HITL.",
                        worktree_path=wt_info.worktree_path,
                        branch_name=wt_info.branch_name,
                        boundary_ok=inspection.boundary_ok,
                        boundary_violations=list(inspection.violations),
                        error_summary=last_feedback,
                        tier_role="tester",
                        tier_label="Тестировщик · Balanced",
                        review_cycle=cycle,
                        max_review_cycles=effective_cycles,
                        reviewer_verdict="ESCALATED",
                    )
                    return DagTaskStatus.ESCALATED

                await self._update_task_row(
                    task.id,
                    status_val=DagTaskStatus.SELF_HEALING,
                    attempt_count=cycle,
                    last_stderr=last_feedback,
                    report_path=inspection.report_rel_path if inspection.report_exists else None,
                    exit_code=result.exit_code,
                    tier_role="tester",
                    tier_label="Тестировщик · Balanced",
                    review_cycle=cycle,
                    reviewer_verdict="CHANGES_REQUESTED",
                    review_history=review_history,
                )
                await self._emit_task_update(
                    run_id=run_id,
                    dag_task_id=task.id,
                    task_key=task.task_key,
                    status_val=DagTaskStatus.SELF_HEALING,
                    attempt_count=cycle,
                    verification_summary=f"Круг {cycle}/{effective_cycles}: замечания Тестировщика -> возврат Кодеру.",
                    worktree_path=wt_info.worktree_path,
                    branch_name=wt_info.branch_name,
                    boundary_ok=inspection.boundary_ok,
                    boundary_violations=list(inspection.violations),
                    error_summary=last_feedback,
                    tier_role="tester",
                    tier_label="Тестировщик · Balanced",
                    review_cycle=cycle,
                    max_review_cycles=effective_cycles,
                    reviewer_verdict="CHANGES_REQUESTED",
                )

            return DagTaskStatus.ESCALATED

    async def _execute_run_pipeline(self, run_id: str) -> None:
        """Background task running Contract Freeze, parallel DAG tasks, and Merge Gate prep."""
        try:
            run = await self._hydrate_run(run_id)
            if run is None or run.dag_plan is None:
                return
            project = await self._project_service.get_project(run.project_id)
            if project is None:
                await self._update_run_status(run_id, OrchestratorRunStatus.FAILED, completed=True)
                return

            project_root = Path(project.root_path)
            plan = run.dag_plan

            # Phase 1b: Contract Freeze on base branch before creating worktrees
            frozen_commit = await self._worktrees.apply_contract_freeze(
                project_root=project_root,
                run_id=run_id,
                freeze_steps=plan.contract_freeze_steps,
            )
            await self._update_run_status(
                run_id,
                OrchestratorRunStatus.EXECUTING,
                base_commit=frozen_commit,
            )
            await self._emit_run_status(
                run_id,
                OrchestratorRunStatus.EXECUTING,
                f"Исполнение DAG ({len(run.tasks)} задач в изолированных worktree)...",
            )

            spec_map = {t.task_key: t for t in plan.tasks}
            task_by_key = {t.task_key: t for t in run.tasks}
            statuses: dict[str, DagTaskStatus] = {t.task_key: t.status for t in run.tasks}
            pending_keys = set(task_by_key.keys())
            running_futures: dict[asyncio.Task[DagTaskStatus], str] = {}
            sem = asyncio.Semaphore(self._max_concurrency)

            while pending_keys or running_futures:
                # 1. Mark tasks with failed/escalated/skipped dependencies as SKIPPED
                newly_skipped: list[str] = []
                for key in list(pending_keys):
                    deps = spec_map[key].depends_on
                    if any(
                        statuses[d] in {DagTaskStatus.FAILED, DagTaskStatus.ESCALATED, DagTaskStatus.SKIPPED}
                        for d in deps
                    ):
                        newly_skipped.append(key)
                for key in newly_skipped:
                    pending_keys.remove(key)
                    statuses[key] = DagTaskStatus.SKIPPED
                    t_item = task_by_key[key]
                    await self._update_task_row(
                        t_item.id,
                        status_val=DagTaskStatus.SKIPPED,
                        last_stderr="Skipped because upstream dependency did not complete.",
                        completed_at=utc_now_iso(),
                    )
                    await self._emit_task_update(
                        run_id=run_id,
                        dag_task_id=t_item.id,
                        task_key=key,
                        status_val=DagTaskStatus.SKIPPED,
                        attempt_count=0,
                    )

                # 2. Dispatch all ready tasks whose dependencies are COMPLETED
                ready = [
                    key
                    for key in sorted(pending_keys)
                    if all(statuses[d] == DagTaskStatus.COMPLETED for d in spec_map[key].depends_on)
                ]
                for key in ready:
                    pending_keys.remove(key)
                    t_item = task_by_key[key]
                    fut = asyncio.create_task(
                        self._execute_single_task(
                            run_id=run_id,
                            project_root=project_root,
                            base_commit=frozen_commit,
                            task=t_item,
                            spec=spec_map[key],
                            sem=sem,
                            orchestration_mode=run.orchestration_mode,
                            max_review_cycles=run.max_review_cycles,
                            budget_limit_usd=run.budget_limit_usd,
                        )
                    )
                    running_futures[fut] = key

                if not running_futures:
                    break

                done_set, _ = await asyncio.wait(
                    running_futures.keys(),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for done_fut in done_set:
                    finished_key = running_futures.pop(done_fut)
                    statuses[finished_key] = await done_fut

            all_ok = all(st == DagTaskStatus.COMPLETED for st in statuses.values())
            if not all_ok:
                failed_keys = [k for k, st in statuses.items() if st != DagTaskStatus.COMPLETED]
                summary = (
                    f"# Orchestrator Run {run_id[:8]} Failed\n\n"
                    f"Задачи не прошли Verification Gate: `{', '.join(failed_keys)}`. "
                    "Проверьте diff / логи и выполните rollback для очистки worktrees.\n"
                )
                await self._update_run_status(
                    run_id,
                    OrchestratorRunStatus.FAILED,
                    summary_report_md=summary,
                    completed=True,
                )
                await self._emit_run_status(
                    run_id,
                    OrchestratorRunStatus.FAILED,
                    f"Остановлено на Verification Gate: {', '.join(failed_keys)}",
                )
                return

            # Phase 4: VERIFYING -> AWAITING_MERGE_APPROVAL
            await self._update_run_status(run_id, OrchestratorRunStatus.VERIFYING)
            await self._emit_run_status(
                run_id,
                OrchestratorRunStatus.VERIFYING,
                "Финальная проверка границ allowed_paths и подготовка Merge Review...",
            )

            final_hydrated = await self._hydrate_run(run_id)
            assert final_hydrated is not None
            if not final_hydrated.boundary_ok:
                await self._update_run_status(
                    run_id,
                    OrchestratorRunStatus.FAILED,
                    summary_report_md=f"Blocked by PATH_BOUNDARY_VIOLATION: {final_hydrated.boundary_violations}",
                    completed=True,
                )
                await self._emit_run_status(
                    run_id,
                    OrchestratorRunStatus.FAILED,
                    "Merge заблокирован: нарушение границ allowed_paths.",
                )
                return

            summary_lines = [
                f"# Merge Summary — Run `{run_id[:8]}`",
                "",
                f"**Цель:** {plan.goal_summary}",
                f"**Базовая ветка:** `{plan.base_branch}` (`{frozen_commit[:8]}`)",
                "",
                "## Задачи и изменённые файлы",
            ]
            for t_item in final_hydrated.tasks:
                summary_lines.append(
                    f"- **{t_item.task_key}** (`{t_item.branch_name}`): {len(t_item.changed_files)} файлов, boundary_ok={t_item.boundary_ok}"
                )
            summary_md = "\n".join(summary_lines)

            await self._update_run_status(
                run_id,
                OrchestratorRunStatus.AWAITING_MERGE_APPROVAL,
                summary_report_md=summary_md,
            )
            await self._approvals.create_approval(
                approval_type=ApprovalType.MERGE_WORKTREE,
                title=f"Разрешить Merge ({len(final_hydrated.tasks)} веток) → {plan.base_branch}",
                description="Все узлы прошли Verification Gate без нарушений allowed_paths.",
                payload={
                    "run_id": run_id,
                    "project_id": project.id,
                    "base_branch": plan.base_branch,
                    "branches": [t.branch_name for t in final_hydrated.tasks if t.branch_name],
                },
            )
            await self._emit_run_status(
                run_id,
                OrchestratorRunStatus.AWAITING_MERGE_APPROVAL,
                "Готово к слиянию. Требуется HITL-подтверждение Merge Gate.",
            )
        except asyncio.CancelledError:
            logger.info("Orchestrator run %s pipeline cancelled.", run_id)
            raise
        except Exception as exc:
            logger.exception("Orchestrator run %s crashed unexpectedly", run_id)
            await self._update_run_status(
                run_id,
                OrchestratorRunStatus.FAILED,
                summary_report_md=f"Orchestrator internal failure: {exc}",
                completed=True,
            )
            await self._emit_run_status(
                run_id,
                OrchestratorRunStatus.FAILED,
                f"Ошибка оркестратора: {exc}",
            )
        finally:
            self._active_tasks.pop(run_id, None)

    async def merge_run(
        self,
        run_id: str,
        body: OrchestratorMergeRequest | None = None,
    ) -> OrchestratorRun:
        """Execute Merge Gate checks, sequentially merge DAG branches, verify post-merge, and cleanup."""
        run = await self._hydrate_run(run_id)
        if run is None or run.dag_plan is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")
        if run.status != OrchestratorRunStatus.AWAITING_MERGE_APPROVAL:
            raise OrchestratorConflictError(
                f"Merge Gate blocked: run {run_id!r} is in state {run.status.value}, expected AWAITING_MERGE_APPROVAL."
            )

        project = await self._project_service.get_project(run.project_id)
        if project is None:
            raise OrchestratorNotFoundError(f"Project {run.project_id!r} not found.")
        project_root = Path(project.root_path)

        # Re-audit boundaries and SelfEditGuard across all active worktrees before merging
        all_changed_paths: list[str] = []
        for t in run.tasks:
            if not t.worktree_path:
                raise OrchestratorConflictError(f"Task {t.task_key!r} is missing a worktree.")
            wt_dir = Path(t.worktree_path)
            if wt_dir.is_dir():
                insp = await self._worktrees.inspect_worktree(
                    worktree_path=wt_dir,
                    base_commit=run.base_commit,
                    task_key=t.task_key,
                    allowed_paths=t.allowed_paths,
                    forbidden_paths=t.forbidden_paths,
                )
                self._task_inspections[t.id] = insp
                all_changed_paths.extend(df.path for df in insp.changed_files)
                if not insp.boundary_ok:
                    await self._audit.log_event(
                        event_type="ORCHESTRATOR_BOUNDARY_VIOLATION",
                        actor="orchestrator",
                        severity=AuditSeverity.SECURITY_BLOCK,
                        target_type="orchestrator_run",
                        target_id=run_id,
                        payload={"task_key": t.task_key, "violations": insp.violations},
                    )
                    raise OrchestratorConflictError(
                        f"Merge Gate blocked by PATH_BOUNDARY_VIOLATION in {t.task_key}: {insp.violations}"
                    )

        guard_check = self._self_guard.assess_paths(
            all_changed_paths,
            target_repo_root=project_root,
        )
        effective_hits = sorted({*run.immutable_core_hits, *guard_check.immutable_core_hits})
        effective_high_risk = (
            run.risk_level == "HIGH_RISK"
            or guard_check.risk_level == "HIGH_RISK"
            or bool(effective_hits)
        )
        effective_self_repo = run.is_self_repo or guard_check.is_self_repo

        # HITL Approval verification / resolution
        approval_id = (body.approval_id if body and body.approval_id else None) or run.merge_approval_id
        app_item = await self._approvals.get_approval(approval_id) if approval_id else None

        if effective_high_risk or effective_self_repo:
            if app_item is None or app_item.status != ApprovalStatus.APPROVED:
                event_name = (
                    "IMMUTABLE_CORE_MERGE_BLOCKED"
                    if effective_high_risk
                    else "SELF_REPO_HITL_REQUIRED"
                )
                await self._audit.log_event(
                    event_type=event_name,
                    actor="self_edit_guard",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    target_type="orchestrator_run",
                    target_id=run_id,
                    payload={
                        "is_self_repo": effective_self_repo,
                        "risk_level": "HIGH_RISK" if effective_high_risk else "NORMAL",
                        "immutable_core_hits": effective_hits,
                        "approval_status": app_item.status.value if app_item else "NONE",
                    },
                )
                if effective_high_risk:
                    raise OrchestratorConflictError(
                        "Merge Gate blocked by Immutable Guardrail Lock (HIGH_RISK): "
                        f"explicit HITL approval is required for protected paths ({', '.join(effective_hits[:5])})."
                    )
                raise OrchestratorConflictError(
                    "Merge Gate blocked by SelfEditGuard (is_self_repo=True): "
                    "explicit HITL approval is required before merging into running OmniAI Hub repository."
                )
        elif app_item is not None:
            if app_item.status == ApprovalStatus.REJECTED:
                raise OrchestratorConflictError("Merge approval was rejected by user.")
            if app_item.status == ApprovalStatus.PENDING:
                with contextlib.suppress(ApprovalStateError):
                    await self._approvals.resolve_approval(
                        approval_id=app_item.id,
                        decision="APPROVED",
                        decision_note=body.decision_note if body else None,
                    )

        await self._update_run_status(run_id, OrchestratorRunStatus.MERGING)
        await self._emit_run_status(
            run_id,
            OrchestratorRunStatus.MERGING,
            f"Слияние веток в {run.base_branch}...",
        )

        # Topological branch order based on DAG execution_levels
        task_by_key = {t.task_key: t for t in run.tasks}
        ordered_keys = [k for wave in run.execution_levels for k in wave] or [t.task_key for t in run.tasks]
        branches: list[str] = []
        for k in ordered_keys:
            task_item = task_by_key.get(k)
            if task_item is not None and task_item.branch_name:
                branches.append(task_item.branch_name)
        wt_ids = [w.id for w in run.worktrees]

        try:
            merged_sha = await self._worktrees.merge_branches_in_order(
                project_root=project_root,
                run_id=run_id,
                base_branch=run.base_branch,
                rollback_tag=run.rollback_tag,
                branches_in_topo_order=branches,
                worktree_ids=wt_ids,
            )
        except WorktreeError as exc:
            await self._update_run_status(
                run_id,
                OrchestratorRunStatus.ROLLED_BACK,
                summary_report_md=f"Merge failed and rolled back to {run.rollback_tag}: {exc}",
                completed=True,
            )
            await self._worktrees.cleanup_run_worktrees(run_id=run_id, project_root=project_root)
            await self._emit_run_status(run_id, OrchestratorRunStatus.ROLLED_BACK, str(exc))
            raise OrchestratorConflictError(str(exc)) from exc

        # Optional AGENTS.md update strictly by Orchestrator after successful merge
        if body and body.update_agents_md:
            agents_file = project_root / "AGENTS.md"
            if agents_file.is_file():
                existing = agents_file.read_text(encoding="utf-8", errors="replace")
                addition = (
                    f"\n\n<!-- Orchestrator Run {run_id[:8]} ({merged_sha[:8]}) -->\n"
                    f"- Verified merge: {', '.join(ordered_keys)}\n"
                )
                agents_file.write_text(existing.rstrip() + addition, encoding="utf-8")
                await self._commit_orchestrator_agents_md(project_root, run_id)

        # Post-merge verification commands
        if run.tasks:
            anchor_task_id = run.tasks[0].id
            for cmd in run.dag_plan.post_merge_verification_commands:
                v_res = await self._cli_runner.run_verification_command(
                    run_id=run_id,
                    dag_task_id=anchor_task_id,
                    command=cmd,
                    cwd=project_root,
                )
                if v_res.exit_code != 0:
                    await self._worktrees.rollback_to_snapshot(
                        project_root=project_root,
                        run_id=run_id,
                        base_branch=run.base_branch,
                        rollback_tag=run.rollback_tag,
                        reason=f"Post-merge check `{cmd}` failed (exit {v_res.exit_code})",
                    )
                    await self._worktrees.cleanup_run_worktrees(run_id=run_id, project_root=project_root)
                    await self._update_run_status(
                        run_id,
                        OrchestratorRunStatus.ROLLED_BACK,
                        summary_report_md=f"Post-merge check failed (`{cmd}`); rolled back.",
                        completed=True,
                    )
                    await self._emit_run_status(
                        run_id,
                        OrchestratorRunStatus.ROLLED_BACK,
                        f"Откат: провалилась post-merge проверка `{cmd}`.",
                    )
                    hydrated_rb = await self._hydrate_run(run_id)
                    assert hydrated_rb is not None
                    return hydrated_rb

        await self._worktrees.cleanup_run_worktrees(
            run_id=run_id,
            project_root=project_root,
            delete_branches=True,
        )
        await self._update_run_status(run_id, OrchestratorRunStatus.COMPLETED, completed=True)
        await self._emit_run_status(
            run_id,
            OrchestratorRunStatus.COMPLETED,
            f"Merge завершён ({merged_sha[:8]}), worktrees очищены.",
        )
        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def _commit_orchestrator_agents_md(self, project_root: Path, run_id: str) -> None:
        for cmd in (
            ["git", "-C", str(project_root), "add", "AGENTS.md"],
            [
                "git",
                "-C",
                str(project_root),
                "-c",
                "user.name=OmniAI Hub Orchestrator",
                "-c",
                "user.email=orchestrator@omniai.local",
                "commit",
                "-m",
                f"docs(hub): orchestrator update AGENTS.md after run {run_id[:8]}",
            ],
        ):
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()

    async def rollback_or_abort_run(
        self,
        run_id: str,
        body: OrchestratorRollbackRequest | None = None,
    ) -> OrchestratorRun:
        """Abort running processes via Win32 Job Objects, rollback snapshot tag, and remove worktrees."""
        run = await self._hydrate_run(run_id)
        if run is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")

        was_pre_merge = run.status in {
            OrchestratorRunStatus.PLANNING,
            OrchestratorRunStatus.AWAITING_PLAN_APPROVAL,
            OrchestratorRunStatus.CONTRACT_FREEZING,
            OrchestratorRunStatus.EXECUTING,
            OrchestratorRunStatus.VERIFYING,
            OrchestratorRunStatus.AWAITING_MERGE_APPROVAL,
        }

        await self._cli_runner.abort_run(run_id)
        bg = self._active_tasks.pop(run_id, None)
        if bg is not None and not bg.done():
            bg.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await bg

        # Reject pending approvals belonging to this run
        for appr_id in (run.approval_id, run.merge_approval_id):
            if appr_id:
                app_item = await self._approvals.get_approval(appr_id)
                if app_item is not None and app_item.status == ApprovalStatus.PENDING:
                    with contextlib.suppress(ApprovalStateError):
                        await self._approvals.resolve_approval(
                            approval_id=appr_id,
                            decision="REJECTED",
                            decision_note=body.reason if body else "Run aborted/rolled back",
                        )

        project = await self._project_service.get_project(run.project_id)
        reason_text = (body.reason if body and body.reason else None) or "User requested abort/rollback"

        if project is not None:
            project_root = Path(project.root_path)
            with contextlib.suppress(Exception):
                await self._worktrees.rollback_to_snapshot(
                    project_root=project_root,
                    run_id=run_id,
                    base_branch=run.base_branch,
                    rollback_tag=run.rollback_tag,
                    reason=reason_text,
                )
            if body is None or body.cleanup_worktrees:
                await self._worktrees.cleanup_run_worktrees(
                    run_id=run_id,
                    project_root=project_root,
                    delete_branches=True,
                )

        # Mark remaining non-terminal tasks as SKIPPED/FAILED cleanly
        now = utc_now_iso()
        for t in run.tasks:
            if t.status in {
                DagTaskStatus.PENDING,
                DagTaskStatus.BLOCKED,
                DagTaskStatus.WORKTREE_READY,
                DagTaskStatus.RUNNING,
                DagTaskStatus.VERIFYING,
                DagTaskStatus.SELF_HEALING,
            }:
                await self._update_task_row(
                    t.id,
                    status_val=DagTaskStatus.FAILED,
                    last_stderr=reason_text,
                    completed_at=now,
                )

        target_status = (
            OrchestratorRunStatus.CANCELLED
            if was_pre_merge
            else OrchestratorRunStatus.ROLLED_BACK
        )
        await self._update_run_status(
            run_id,
            target_status,
            summary_report_md=f"Stopped ({target_status.value}): {reason_text}",
            completed=True,
        )
        await self._emit_run_status(run_id, target_status, reason_text)

        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def cleanup_run(self, run_id: str) -> OrchestratorRun:
        run = await self._hydrate_run(run_id)
        if run is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")
        if run.status in {OrchestratorRunStatus.EXECUTING, OrchestratorRunStatus.MERGING}:
            raise OrchestratorConflictError(
                f"Cannot cleanup worktrees while run {run_id!r} is in state {run.status.value}; call rollback first."
            )
        project = await self._project_service.get_project(run.project_id)
        if project is not None:
            await self._worktrees.cleanup_run_worktrees(
                run_id=run_id,
                project_root=Path(project.root_path),
                delete_branches=True,
            )
        hydrated = await self._hydrate_run(run_id)
        assert hydrated is not None
        return hydrated

    async def get_task_logs(
        self,
        *,
        run_id: str,
        task_id: str,
        offset: int = 0,
        limit: int = 500,
    ) -> tuple[int, list[OrchestratorTaskLogEntry]]:
        run = await self._hydrate_run(run_id)
        if run is None:
            raise OrchestratorNotFoundError(f"Orchestrator run {run_id!r} not found.")
        if all(t.id != task_id for t in run.tasks):
            raise OrchestratorNotFoundError(f"Task {task_id!r} not found in run {run_id!r}.")
        return self._cli_runner.get_task_logs(
            run_id=run_id,
            dag_task_id=task_id,
            offset=offset,
            limit=limit,
        )

    async def shutdown(self) -> None:
        await self._cli_runner.abort_all()
        for task in list(self._active_tasks.values()):
            if not task.done():
                task.cancel()
        if self._active_tasks:
            await asyncio.gather(*self._active_tasks.values(), return_exceptions=True)
        self._active_tasks.clear()
