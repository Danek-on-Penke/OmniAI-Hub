"""DAG Planner with JSON Schema validation, Kahn cycle check, and Zero-Collision allowed_paths."""

from __future__ import annotations

import json
import logging
import os
import re
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from app.core.models import (
    ContractFreezeStep,
    DagPlan,
    DagTaskSpec,
)
from app.orchestrator.path_guards import (
    DEFAULT_FORBIDDEN_SHARED_PATHS,
    PathBoundarySyntaxError,
    normalize_repo_pattern,
    patterns_overlap,
)
from app.projects.project_service import IGNORED_PROJECT_DIRS

logger = logging.getLogger("omniai.orchestrator.planner")

LlmPlannerCallable = Callable[[str, str, str], Awaitable[str]]


class DagValidationError(ValueError):
    """Raised when a DAG plan violates schema, acyclicity, or Zero-Collision path rules."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _load_dag_plan_validator(repo_root: Path) -> Draft202012Validator:
    schema_path = repo_root / "schemas" / "dag-plan.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _extract_json_object(raw: str) -> str:
    stripped = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", stripped, re.DOTALL)
    if fence_match:
        return fence_match.group(1)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


class DagPlannerService:
    """Builds, edits, and mathematically validates Zero-Collision multi-agent DAG plans."""

    def __init__(
        self,
        *,
        repo_root: Path,
        shared_forbidden_paths: Sequence[str] | None = None,
        llm_caller: LlmPlannerCallable | None = None,
    ) -> None:
        self._repo_root = repo_root
        self._validator = _load_dag_plan_validator(repo_root)
        self._shared_forbidden = list(shared_forbidden_paths or DEFAULT_FORBIDDEN_SHARED_PATHS)
        self._llm_caller = llm_caller

    @property
    def shared_forbidden_paths(self) -> list[str]:
        return list(self._shared_forbidden)

    def validate_plan(self, plan_or_dict: DagPlan | dict[str, Any]) -> tuple[DagPlan, list[list[str]]]:
        """Validate DAG plan against schema, Kahn topological acyclicity, and Zero-Collision paths."""
        raw_dict = (
            plan_or_dict.model_dump(mode="json")
            if isinstance(plan_or_dict, DagPlan)
            else dict(plan_or_dict)
        )

        errors: list[str] = []
        schema_errors = sorted(
            self._validator.iter_errors(raw_dict),
            key=lambda err: list(err.path),
        )
        for err in schema_errors:
            loc = ".".join(str(p) for p in err.path) or "<root>"
            errors.append(f"Schema violation at {loc}: {err.message}")
        if errors:
            raise DagValidationError(errors)

        plan = DagPlan.model_validate(raw_dict)

        # 1. Check contract freeze target paths for traversal safety
        for step in plan.contract_freeze_steps:
            for target_file in step.target_files:
                try:
                    normalize_repo_pattern(target_file, allow_glob=True)
                except PathBoundarySyntaxError as exc:
                    errors.append(f"Contract freeze step {step.step_id!r} invalid target_file: {exc}")

        # 2. Check unique task keys and dependency references
        task_by_key: dict[str, DagTaskSpec] = {}
        for task in plan.tasks:
            if task.task_key in task_by_key:
                errors.append(f"Duplicate task_key {task.task_key!r} in DAG plan.")
            task_by_key[task.task_key] = task

        for task in plan.tasks:
            for dep in task.depends_on:
                if dep == task.task_key:
                    errors.append(f"Task {task.task_key!r} cannot depend on itself.")
                elif dep not in task_by_key:
                    errors.append(f"Task {task.task_key!r} depends on unknown task {dep!r}.")

        if errors:
            raise DagValidationError(errors)

        # 3. Topological sort (Kahn's algorithm) grouped into parallel execution waves
        in_degree: dict[str, int] = {t.task_key: 0 for t in plan.tasks}
        children: dict[str, list[str]] = defaultdict(list)
        for task in plan.tasks:
            unique_deps = list(dict.fromkeys(task.depends_on))
            in_degree[task.task_key] = len(unique_deps)
            for dep in unique_deps:
                children[dep].append(task.task_key)

        queue: deque[str] = deque(
            sorted(key for key, deg in in_degree.items() if deg == 0)
        )
        levels: list[list[str]] = []
        visited_count = 0

        while queue:
            wave_size = len(queue)
            wave: list[str] = []
            next_ready: list[str] = []
            for _ in range(wave_size):
                current = queue.popleft()
                wave.append(current)
                visited_count += 1
                for child in children.get(current, []):
                    in_degree[child] -= 1
                    if in_degree[child] == 0:
                        next_ready.append(child)
            levels.append(wave)
            for nxt in sorted(next_ready):
                queue.append(nxt)

        if visited_count != len(plan.tasks):
            cycle_nodes = sorted(k for k, deg in in_degree.items() if deg > 0)
            errors.append(f"DAG contains a dependency cycle involving: {', '.join(cycle_nodes)}")
            raise DagValidationError(errors)

        # 4. Validate each task's allowed_paths & forbidden_paths against shared-file rules
        norm_allowed_map: dict[str, list[str]] = {}
        for task in plan.tasks:
            norm_allowed: list[str] = []
            for pat in task.allowed_paths:
                try:
                    norm_pat = normalize_repo_pattern(pat, allow_glob=True)
                    norm_allowed.append(norm_pat)
                except PathBoundarySyntaxError as exc:
                    errors.append(f"Task {task.task_key!r} invalid allowed_paths entry: {exc}")
                    continue

                for shared in self._shared_forbidden:
                    if patterns_overlap(norm_pat, shared):
                        errors.append(
                            f"Task {task.task_key!r} allowed_paths entry {pat!r} overlaps protected shared path {shared!r}."
                        )

                for forbid in task.forbidden_paths:
                    try:
                        norm_forbid = normalize_repo_pattern(forbid, allow_glob=True)
                    except PathBoundarySyntaxError as exc:
                        errors.append(f"Task {task.task_key!r} invalid forbidden_paths entry: {exc}")
                        continue
                    if patterns_overlap(norm_pat, norm_forbid):
                        errors.append(
                            f"Task {task.task_key!r} allowed_paths entry {pat!r} conflicts with forbidden_paths entry {forbid!r}."
                        )
            norm_allowed_map[task.task_key] = norm_allowed

        # Validate explicit forbidden_paths entries too
        for task in plan.tasks:
            for forbid in task.forbidden_paths:
                try:
                    normalize_repo_pattern(forbid, allow_glob=True)
                except PathBoundarySyntaxError as exc:
                    errors.append(f"Task {task.task_key!r} invalid forbidden_paths entry: {exc}")

        if errors:
            raise DagValidationError(errors)

        # 5. Zero-Collision check: compute transitive ancestors; parallel tasks cannot overlap
        ancestors: dict[str, set[str]] = {t.task_key: set() for t in plan.tasks}
        for wave in levels:
            for key in wave:
                anc = set(task_by_key[key].depends_on)
                for dep in task_by_key[key].depends_on:
                    anc.update(ancestors[dep])
                ancestors[key] = anc

        keys_sorted = [t.task_key for t in plan.tasks]
        for i in range(len(keys_sorted)):
            for j in range(i + 1, len(keys_sorted)):
                k1 = keys_sorted[i]
                k2 = keys_sorted[j]
                is_ordered = (k1 in ancestors[k2]) or (k2 in ancestors[k1])
                if is_ordered:
                    continue
                for p1 in norm_allowed_map[k1]:
                    for p2 in norm_allowed_map[k2]:
                        if patterns_overlap(p1, p2):
                            errors.append(
                                f"Zero-Collision violation: parallel tasks {k1!r} ({p1!r}) and "
                                f"{k2!r} ({p2!r}) have overlapping allowed_paths."
                            )

        if errors:
            raise DagValidationError(errors)

        return plan, levels

    def _scan_project_structure(self, project_root: Path) -> tuple[list[str], list[str]]:
        """Collect non-shared subdirectories (depth 1-2) and top-level files safely."""
        candidate_dirs: list[str] = []
        top_files: list[str] = []

        if not project_root.exists():
            return [], []

        for entry in sorted(project_root.iterdir(), key=lambda p: p.name.lower()):
            name = entry.name
            if name in IGNORED_PROJECT_DIRS or name.startswith(".hub"):
                continue
            if entry.is_file():
                top_files.append(name)
                continue
            if not entry.is_dir():
                continue
            pat_top = f"{name}/**"
            if any(patterns_overlap(pat_top, s) for s in self._shared_forbidden):
                continue

            sub_dirs: list[str] = []
            try:
                for sub in sorted(entry.iterdir(), key=lambda p: p.name.lower()):
                    if sub.is_dir() and sub.name not in IGNORED_PROJECT_DIRS and not sub.name.startswith(".hub"):
                        sub_pat = f"{name}/{sub.name}/**"
                        if not any(patterns_overlap(sub_pat, s) for s in self._shared_forbidden):
                            sub_dirs.append(sub_pat)
            except OSError:
                pass

            if len(sub_dirs) >= 2:
                candidate_dirs.extend(sub_dirs)
            else:
                candidate_dirs.append(pat_top)

        return candidate_dirs, top_files

    def _pick_default_worker_provider(
        self,
        available_cli_providers: Sequence[str],
    ) -> tuple[str, str | None]:
        if "mock_cli" in available_cli_providers:
            return "mock_cli", "mock_cli/mock-cli-worker"
        if available_cli_providers:
            first = available_cli_providers[0]
            return first, None
        return "mock_cli", "mock_cli/mock-cli-worker"

    def _build_offline_plan(
        self,
        *,
        run_id: str,
        project_id: str,
        project_root: Path,
        prompt: str,
        base_branch: str,
        planner_model_id: str,
        available_cli_providers: Sequence[str],
        execution_mode_hint: str | None = None,
    ) -> DagPlan:
        provider_id, model_id = self._pick_default_worker_provider(available_cli_providers)
        candidate_dirs, _top_files = self._scan_project_structure(project_root)

        # Detect explicit directory/file mentions inside prompt if they map cleanly to repo folders
        prompt_low = prompt.lower()
        prioritized: list[str] = []
        for pat in candidate_dirs:
            prefix = pat.removesuffix("/**").lower()
            base_token = prefix.rsplit("/", 1)[-1]
            if prefix in prompt_low or base_token in prompt_low:
                prioritized.append(pat)

        remaining = [p for p in candidate_dirs if p not in prioritized]
        ordered_dirs = prioritized + remaining

        if execution_mode_hint == "single_cli_agent":
            target_scope = ordered_dirs[0] if ordered_dirs else "src/**"
            if any(patterns_overlap(target_scope, s) for s in self._shared_forbidden):
                target_scope = "modules/**"
            goal = prompt.strip()
            if len(goal) < 10:
                goal = f"Execute isolated coding task: {goal}"
            return DagPlan(
                schema_version="1.0",
                run_id=run_id,
                project_id=project_id,
                goal_summary=goal[:240],
                planner_model_id=planner_model_id,
                base_branch=base_branch,
                contract_freeze_steps=[],
                tasks=[
                    DagTaskSpec(
                        task_key="task_worker",
                        title="Изолированная реализация в worktree",
                        description=prompt.strip(),
                        depends_on=[],
                        assigned_provider_id=provider_id,
                        assigned_model_id=model_id,
                        allowed_paths=[target_scope],
                        forbidden_paths=list(self._shared_forbidden),
                        required_skills=[],
                        verification_commands=["git status --short"],
                        acceptance_criteria=[
                            "Changes strictly stay inside allowed_paths",
                            "Worker report written to .hub/reports/task-task_worker.md",
                        ],
                    )
                ],
                post_merge_verification_commands=["git status --short"],
            )

        # Multi-agent mode: construct at least two strictly disjoint worktree branches + optional test/verify node
        disjoint_scopes: list[str] = []
        for pat in ordered_dirs:
            if all(not patterns_overlap(pat, existing) for existing in disjoint_scopes):
                disjoint_scopes.append(pat)
            if len(disjoint_scopes) >= 3:
                break

        if len(disjoint_scopes) == 0:
            disjoint_scopes = ["module_a/**", "module_b/**"]
        elif len(disjoint_scopes) == 1:
            sole = disjoint_scopes[0].removesuffix("/**")
            if "/" in sole:
                disjoint_scopes = [f"{sole}/part_a/**", f"{sole}/part_b/**"]
            else:
                disjoint_scopes = [f"{sole}/core/**", f"{sole}/extensions/**"]

        scope_a = disjoint_scopes[0]
        scope_b = disjoint_scopes[1]
        clean_goal = prompt.strip()
        if len(clean_goal) < 10:
            clean_goal = f"Multi-agent implementation plan for: {clean_goal}"

        tasks: list[DagTaskSpec] = [
            DagTaskSpec(
                task_key="task_alpha",
                title=f"Воркер A · {scope_a.removesuffix('/**')}",
                description=f"Часть A задачи ({scope_a}): {clean_goal}",
                depends_on=[],
                assigned_provider_id=provider_id,
                assigned_model_id=model_id,
                allowed_paths=[scope_a],
                forbidden_paths=list(self._shared_forbidden),
                required_skills=[],
                verification_commands=["git status --short"],
                acceptance_criteria=[
                    f"Implement changes under {scope_a}",
                    "No modifications outside allowed_paths",
                ],
            ),
            DagTaskSpec(
                task_key="task_beta",
                title=f"Воркер B · {scope_b.removesuffix('/**')}",
                description=f"Часть B задачи ({scope_b}): {clean_goal}",
                depends_on=[],
                assigned_provider_id=provider_id,
                assigned_model_id=model_id,
                allowed_paths=[scope_b],
                forbidden_paths=list(self._shared_forbidden),
                required_skills=[],
                verification_commands=["git status --short"],
                acceptance_criteria=[
                    f"Implement changes under {scope_b}",
                    "No modifications outside allowed_paths",
                ],
            ),
        ]

        if len(disjoint_scopes) >= 3:
            scope_c = disjoint_scopes[2]
            tasks.append(
                DagTaskSpec(
                    task_key="task_integrate",
                    title=f"Воркер C · {scope_c.removesuffix('/**')}",
                    description=f"Интеграция и проверки ({scope_c}) после task_alpha и task_beta: {clean_goal}",
                    depends_on=["task_alpha", "task_beta"],
                    assigned_provider_id=provider_id,
                    assigned_model_id=model_id,
                    allowed_paths=[scope_c],
                    forbidden_paths=list(self._shared_forbidden),
                    required_skills=[],
                    verification_commands=["git status --short"],
                    acceptance_criteria=[
                        f"Verify integrated behavior in {scope_c}",
                    ],
                )
            )

        return DagPlan(
            schema_version="1.0",
            run_id=run_id,
            project_id=project_id,
            goal_summary=clean_goal[:240],
            planner_model_id=planner_model_id,
            base_branch=base_branch,
            contract_freeze_steps=[
                ContractFreezeStep(
                    step_id="freeze-01",
                    description="Заморозка базового коммита и контрактов перед ветвлением worktrees",
                    target_files=[],
                    commands=[],
                )
            ],
            tasks=tasks,
            post_merge_verification_commands=["git status --short"],
        )

    async def build_plan(
        self,
        *,
        run_id: str,
        project_id: str,
        project_root: Path,
        prompt: str,
        base_branch: str,
        planner_model_id: str,
        available_cli_providers: Sequence[str],
        execution_mode_hint: str | None = None,
        agents_md_excerpt: str = "",
        obsidian_snippets: Sequence[str] = (),
    ) -> tuple[DagPlan, list[list[str]]]:
        """Generate and validate a Zero-Collision DAG plan (LLM-backed if wired, else deterministic)."""
        if self._llm_caller is not None and not planner_model_id.startswith("mock/"):
            sys_prompt = (
                "You are the Level-1 Flagship Architect of OmniAI Hub Code Orchestrator. "
                "Decompose the task into isolated subtasks with exact file/glob boundaries (allowed_paths), "
                "contracts, step-by-step instructions, and real verification_commands (typecheck, lint, pytest, build). "
                "Return ONLY valid JSON matching schemas/dag-plan.schema.json. "
                "Parallel tasks MUST have strictly disjoint allowed_paths and MUST NEVER "
                f"include shared files: {', '.join(self._shared_forbidden)}."
            )
            dirs, files = self._scan_project_structure(project_root)
            user_prompt = json.dumps(
                {
                    "run_id": run_id,
                    "project_id": project_id,
                    "base_branch": base_branch,
                    "planner_model_id": planner_model_id,
                    "available_cli_providers": list(available_cli_providers),
                    "candidate_dirs": dirs,
                    "top_files": files[:30],
                    "agents_md_excerpt": agents_md_excerpt[:2500],
                    "obsidian_context": list(obsidian_snippets)[:6],
                    "task_prompt": prompt,
                    "os": os.name,
                },
                ensure_ascii=False,
            )
            try:
                raw_reply = await self._llm_caller(planner_model_id, sys_prompt, user_prompt)
                parsed = json.loads(_extract_json_object(raw_reply))
                if isinstance(parsed, dict):
                    parsed["run_id"] = run_id
                    parsed["project_id"] = project_id
                    parsed["base_branch"] = base_branch
                    parsed["planner_model_id"] = planner_model_id
                    raw_tasks = parsed.get("tasks")
                    if isinstance(raw_tasks, list):
                        for item in raw_tasks:
                            if not isinstance(item, dict):
                                continue
                            if "allowed_files" in item and "allowed_paths" not in item:
                                item["allowed_paths"] = item.pop("allowed_files")
                            if "verify_commands" in item and "verification_commands" not in item:
                                item["verification_commands"] = item.pop("verify_commands")
                            item.setdefault("depends_on", [])
                            item.setdefault("forbidden_paths", list(self._shared_forbidden))
                            if not item.get("verification_commands"):
                                item["verification_commands"] = ["git status --short"]
                            if not item.get("acceptance_criteria"):
                                item["acceptance_criteria"] = ["Pass all verification commands and stay in allowed_paths"]
                    return self.validate_plan(parsed)
            except Exception as exc:
                logger.warning(
                    "LLM DAG planning failed or violated Zero-Collision rules (%s); falling back to offline planner.",
                    exc,
                    extra={"event": "dag_planner_llm_fallback"},
                )

        enriched_prompt = prompt
        if agents_md_excerpt.strip():
            enriched_prompt = f"{prompt}\n\n[Контракт AGENTS.md учтён Архитектором]"
        if obsidian_snippets:
            enriched_prompt = f"{enriched_prompt}\n[Контекст Obsidian RAG: {len(obsidian_snippets)} заметок]"

        offline_plan = self._build_offline_plan(
            run_id=run_id,
            project_id=project_id,
            project_root=project_root,
            prompt=enriched_prompt if execution_mode_hint == "strict_three_tier" else prompt,
            base_branch=base_branch,
            planner_model_id=planner_model_id,
            available_cli_providers=available_cli_providers,
            execution_mode_hint=execution_mode_hint,
        )
        return self.validate_plan(offline_plan)
