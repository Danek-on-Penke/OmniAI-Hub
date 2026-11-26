# ruff: noqa: RUF001
"""Unit tests for Stage 4A path boundary guards and Zero-Collision DAG Planner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.models import DagPlan, DagTaskSpec
from app.orchestrator.dag_planner import DagPlannerService, DagValidationError
from app.orchestrator.path_guards import (
    PathBoundarySyntaxError,
    is_path_within_boundaries,
    normalize_repo_pattern,
    path_matches_pattern,
    patterns_overlap,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_path_guards_normalization_overlap_and_win32_safety() -> None:
    assert normalize_repo_pattern("./backend\\app/") == "backend/app/**"
    assert path_matches_pattern("Backend/App/Router.py", "backend/app/**")
    assert not path_matches_pattern("backend/app2/router.py", "backend/app")
    assert path_matches_pattern("tests/unit/test_a.py", "tests/**/test_*.py")

    assert patterns_overlap("backend/app/**", "backend/app/router.py")
    assert patterns_overlap("backend/app/*.py", "backend/**/test_*.py")
    assert not patterns_overlap("backend/app/**", "frontend/src/**")
    assert not patterns_overlap("backend/app/*.py", "backend/app/*.ts")

    for bad in ("../secret.txt", "C:\\Windows\\System32\\cmd.exe", "/etc/passwd", "notes.md:ads", "CON.txt"):
        with pytest.raises(PathBoundarySyntaxError):
            normalize_repo_pattern(bad)

    ok, reason = is_path_within_boundaries(
        "backend/app/mod.py",
        allowed_paths=["backend/app/**"],
        forbidden_paths=["backend/app/forbidden.py"],
    )
    assert ok and reason is None

    bad_shared, reason_shared = is_path_within_boundaries(
        "AGENTS.md",
        allowed_paths=["**"],
        forbidden_paths=[],
    )
    assert not bad_shared and reason_shared is not None


def _make_sample_plan(tasks: list[DagTaskSpec]) -> DagPlan:
    return DagPlan(
        schema_version="1.0",
        run_id="run-12345678",
        project_id="proj-1",
        goal_summary="Implement backend API and frontend component cleanly",
        planner_model_id="mock/mock-reasoning",
        base_branch="main",
        contract_freeze_steps=[],
        tasks=tasks,
        post_merge_verification_commands=["git status --short"],
    )


def test_dag_planner_rejects_cycles_and_parallel_path_collisions() -> None:
    planner = DagPlannerService(repo_root=_repo_root())

    # 1. Parallel overlap rejected
    overlapping = _make_sample_plan(
        [
            DagTaskSpec(
                task_key="t_alpha",
                title="Worker Alpha",
                description="Edit router files",
                depends_on=[],
                assigned_provider_id="mock_cli",
                allowed_paths=["backend/app/**"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
            DagTaskSpec(
                task_key="t_beta",
                title="Worker Beta",
                description="Also edit file in backend/app",
                depends_on=[],
                assigned_provider_id="mock_cli",
                allowed_paths=["backend/app/router/stage1.py"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
        ]
    )
    with pytest.raises(DagValidationError) as exc_info:
        planner.validate_plan(overlapping)
    assert any("Zero-Collision" in msg for msg in exc_info.value.errors)

    # 2. Same paths in SEQUENTIAL tasks (depends_on) ARE allowed
    sequential = _make_sample_plan(
        [
            DagTaskSpec(
                task_key="t_alpha",
                title="Worker Alpha",
                description="Write router",
                depends_on=[],
                assigned_provider_id="mock_cli",
                allowed_paths=["backend/app/**"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
            DagTaskSpec(
                task_key="t_beta",
                title="Worker Beta",
                description="Polish router after alpha",
                depends_on=["t_alpha"],
                assigned_provider_id="mock_cli",
                allowed_paths=["backend/app/router/stage1.py"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
        ]
    )
    validated, levels = planner.validate_plan(sequential)
    assert validated.tasks[1].depends_on == ["t_alpha"]
    assert levels == [["t_alpha"], ["t_beta"]]

    # 3. Dependency cycle rejected by Kahn's algorithm
    cyclic = _make_sample_plan(
        [
            DagTaskSpec(
                task_key="t_a",
                title="A",
                description="A",
                depends_on=["t_b"],
                assigned_provider_id="mock_cli",
                allowed_paths=["backend/**"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
            DagTaskSpec(
                task_key="t_b",
                title="B",
                description="B",
                depends_on=["t_a"],
                assigned_provider_id="mock_cli",
                allowed_paths=["frontend/**"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
        ]
    )
    with pytest.raises(DagValidationError) as exc_cycle:
        planner.validate_plan(cyclic)
    assert any("cycle" in msg.lower() for msg in exc_cycle.value.errors)

    # 4. Forbidden shared path (AGENTS.md / schemas/**) rejected for workers
    shared_touch = _make_sample_plan(
        [
            DagTaskSpec(
                task_key="t_shared",
                title="Touch shared",
                description="Try modifying schema",
                depends_on=[],
                assigned_provider_id="mock_cli",
                allowed_paths=["schemas/**"],
                forbidden_paths=[],
                verification_commands=["git status --short"],
                acceptance_criteria=["ok"],
            ),
        ]
    )
    with pytest.raises(DagValidationError) as exc_shared:
        planner.validate_plan(shared_touch)
    assert any("protected shared path" in msg for msg in exc_shared.value.errors)


@pytest.mark.asyncio
async def test_dag_planner_offline_generation_and_llm_fallback(tmp_path: Path) -> None:
    (tmp_path / "backend" / "app").mkdir(parents=True)
    (tmp_path / "frontend" / "src").mkdir(parents=True)
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "AGENTS.md").write_text("# Contract\n", encoding="utf-8")

    async def broken_llm_caller(model_ref: str, sys_prompt: str, user_prompt: str) -> str:
        _ = (model_ref, sys_prompt, user_prompt)
        return json.dumps({"invalid": "dag"})

    planner = DagPlannerService(repo_root=_repo_root(), llm_caller=broken_llm_caller)
    plan, levels = await planner.build_plan(
        run_id="run-abcd1234",
        project_id="proj-demo",
        project_root=tmp_path,
        prompt="Реализуй новую функцию в backend и UI на frontend с тестами",
        base_branch="main",
        planner_model_id="deepseek/deepseek-r1",
        available_cli_providers=["mock_cli"],
    )

    assert len(plan.tasks) >= 2
    assert len(levels) >= 1
    assert all(t.assigned_provider_id == "mock_cli" for t in plan.tasks)
    # Must never include AGENTS.md in worker allowed_paths
    for t in plan.tasks:
        assert not any(patterns_overlap(p, "AGENTS.md") for p in t.allowed_paths)
