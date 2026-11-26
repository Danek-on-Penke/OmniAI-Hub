"""Integration tests for WorktreeManager on a real temporary Git repository (Windows 11 safe)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.core.database import AuditLogger, DatabaseManager
from app.core.security import SecretRedactor
from app.orchestrator.path_guards import expected_task_report_path
from app.orchestrator.worktree_manager import (
    BoundaryViolationError,
    DirtyRepositoryError,
    MergeConflictError,
    WorktreeManager,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return res.stdout.strip()


def _init_temp_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test User")
    _git(repo_dir, "config", "user.email", "test@example.com")
    (repo_dir / "backend").mkdir()
    (repo_dir / "frontend").mkdir()
    (repo_dir / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (repo_dir / "backend" / "service.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo_dir / "frontend" / "view.tsx").write_text("export const LABEL = 'v1';\n", encoding="utf-8")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "initial commit")


async def _setup_manager(tmp_path: Path, repo_dir: Path) -> tuple[DatabaseManager, WorktreeManager]:
    db_path = tmp_path / "data" / "hub.db"
    wt_base = tmp_path / "wt"
    db = DatabaseManager(db_path=db_path, schema_sql_path=_repo_root() / "schemas" / "database.sql")
    await db.initialize(force_disable_vec=True)

    # Seed minimal FK rows (project, provider, model, orchestrator_run, dag_tasks)
    conn = await db.open_connection()
    try:
        await conn.execute(
            "INSERT INTO projects (id, name, root_path, default_branch, is_active) VALUES ('proj-1', 'demo', ?, 'main', 1);",
            (str(repo_dir),),
        )
        await conn.execute(
            "INSERT INTO providers (id, display_name, contour, enabled, proxy_policy) VALUES ('mock_cli', 'Mock CLI', 'cli_agent_bridge', 1, 'DIRECT');"
        )
        await conn.execute(
            "INSERT INTO models (id, provider_id, model_slug, display_name, cost_tier) VALUES ('mock_cli/mock-cli-worker', 'mock_cli', 'mock-cli-worker', 'Mock Worker', 'local_free');"
        )
        await conn.execute(
            """
            INSERT INTO orchestrator_runs (
                id, project_id, planner_model_id, base_branch, base_commit, rollback_tag, status, dag_plan_json
            ) VALUES ('run-11112222', 'proj-1', 'mock_cli/mock-cli-worker', 'main', 'abc', 'hub-rollback-run-1111', 'EXECUTING', '{}');
            """
        )
        await conn.execute(
            """
            INSERT INTO dag_tasks (
                id, run_id, task_key, title, description, depends_on_json, assigned_provider_id, allowed_paths_json
            ) VALUES
                ('task-aaaa1111', 'run-11112222', 'alpha', 'Alpha', 'Backend edit', '[]', 'mock_cli', '["backend/**"]'),
                ('task-bbbb2222', 'run-11112222', 'beta', 'Beta', 'Frontend edit', '[]', 'mock_cli', '["frontend/**"]');
            """
        )
        await conn.commit()
    finally:
        await conn.close()

    redactor = SecretRedactor()
    audit = AuditLogger(db=db, redactor=redactor)
    mgr = WorktreeManager(
        db=db,
        audit=audit,
        redactor=redactor,
        worktree_base_dir=wt_base,
    )
    return db, mgr


@pytest.mark.asyncio
async def test_worktree_parallel_execution_merge_and_cleanup_on_real_git(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _init_temp_git_repo(repo_dir)
    db, mgr = await _setup_manager(tmp_path, repo_dir)

    # Dirty repo rejected by preflight
    (repo_dir / "temp_dirty.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(DirtyRepositoryError):
        await mgr.preflight_repo(project_root=repo_dir, run_id="run-11112222")
    (repo_dir / "temp_dirty.txt").unlink()

    preflight = await mgr.preflight_repo(project_root=repo_dir, run_id="run-11112222")
    assert preflight.base_branch == "main"
    assert preflight.rollback_tag == "hub-rollback-run-1111"

    wt_a = await mgr.create_worktree(
        run_id="run-11112222",
        dag_task_id="task-aaaa1111",
        task_key="alpha",
        project_root=repo_dir,
        base_commit=preflight.base_commit,
    )
    wt_b = await mgr.create_worktree(
        run_id="run-11112222",
        dag_task_id="task-bbbb2222",
        task_key="beta",
        project_root=repo_dir,
        base_commit=preflight.base_commit,
    )
    path_a = Path(wt_a.worktree_path)
    path_b = Path(wt_b.worktree_path)
    assert path_a.is_dir() and path_b.is_dir() and path_a != path_b

    # Simulate parallel file edits + worker reports
    (path_a / "backend" / "service.py").write_text("VALUE = 42\n", encoding="utf-8")
    (path_a / "backend" / "новый_модуль.py").write_text("# Кириллица UTF-8\n", encoding="utf-8")
    rep_a = path_a / expected_task_report_path("alpha")
    rep_a.parent.mkdir(parents=True, exist_ok=True)
    rep_a.write_text("# Summary\nDone alpha.\n", encoding="utf-8")

    (path_b / "frontend" / "view.tsx").write_text("export const LABEL = 'v2';\n", encoding="utf-8")
    rep_b = path_b / expected_task_report_path("beta")
    rep_b.parent.mkdir(parents=True, exist_ok=True)
    rep_b.write_text("# Summary\nDone beta.\n", encoding="utf-8")

    ins_a = await mgr.commit_worktree_if_dirty(
        worktree_id=wt_a.id,
        worktree_path=path_a,
        base_commit=preflight.base_commit,
        run_id="run-11112222",
        task_key="alpha",
        allowed_paths=["backend/**"],
        forbidden_paths=[],
    )
    ins_b = await mgr.commit_worktree_if_dirty(
        worktree_id=wt_b.id,
        worktree_path=path_b,
        base_commit=preflight.base_commit,
        run_id="run-11112222",
        task_key="beta",
        allowed_paths=["frontend/**"],
        forbidden_paths=[],
    )
    assert ins_a.boundary_ok and ins_a.report_exists
    assert ins_b.boundary_ok and ins_b.report_exists
    assert any(f.path == "backend/новый_модуль.py" for f in ins_a.changed_files)

    merged_sha = await mgr.merge_branches_in_order(
        project_root=repo_dir,
        run_id="run-11112222",
        base_branch="main",
        rollback_tag=preflight.rollback_tag,
        branches_in_topo_order=[wt_a.branch_name, wt_b.branch_name],
        worktree_ids=[wt_a.id, wt_b.id],
    )
    assert merged_sha != preflight.base_commit
    assert (repo_dir / "backend" / "service.py").read_text(encoding="utf-8") == "VALUE = 42\n"
    assert (repo_dir / "frontend" / "view.tsx").read_text(encoding="utf-8") == "export const LABEL = 'v2';\n"

    cleaned = await mgr.cleanup_run_worktrees(run_id="run-11112222", project_root=repo_dir)
    assert all(w.status.value == "MERGED" and not w.pending_cleanup for w in cleaned)
    assert not path_a.exists() and not path_b.exists()

    wt_list_out = _git(repo_dir, "worktree", "list", "--porcelain")
    assert str(path_a) not in wt_list_out and str(path_b) not in wt_list_out

    # Verify audit hash chain includes WORKTREE_CREATED and WORKTREE_MERGED
    ok_chain, _cnt, _broken, _reason = await AuditLogger(db=db, redactor=SecretRedactor()).verify_chain()
    assert ok_chain


@pytest.mark.asyncio
async def test_worktree_blocks_boundary_violation_and_rolls_back_conflict(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    _init_temp_git_repo(repo_dir)
    _db, mgr = await _setup_manager(tmp_path, repo_dir)

    preflight = await mgr.preflight_repo(project_root=repo_dir, run_id="run-11112222")
    wt_a = await mgr.create_worktree(
        run_id="run-11112222",
        dag_task_id="task-aaaa1111",
        task_key="alpha",
        project_root=repo_dir,
        base_commit=preflight.base_commit,
    )
    path_a = Path(wt_a.worktree_path)

    # Worker illegally edits frontend file and AGENTS.md!
    (path_a / "frontend" / "view.tsx").write_text("export const LABEL = 'hacked';\n", encoding="utf-8")
    (path_a / "AGENTS.md").write_text("# Overwritten by worker\n", encoding="utf-8")

    with pytest.raises(BoundaryViolationError) as exc_info:
        await mgr.commit_worktree_if_dirty(
            worktree_id=wt_a.id,
            worktree_path=path_a,
            base_commit=preflight.base_commit,
            run_id="run-11112222",
            task_key="alpha",
            allowed_paths=["backend/**"],
            forbidden_paths=[],
        )
    assert len(exc_info.value.violations) == 2

    # Clean up the illegal edits so only backend conflict remains for rollback test
    _git(path_a, "checkout", "--", "frontend/view.tsx", "AGENTS.md")
    (path_a / "backend" / "service.py").write_text("VALUE = 999\n", encoding="utf-8")
    await mgr.commit_worktree_if_dirty(
        worktree_id=wt_a.id,
        worktree_path=path_a,
        base_commit=preflight.base_commit,
        run_id="run-11112222",
        task_key="alpha",
        allowed_paths=["backend/**"],
        forbidden_paths=[],
    )

    # Conflicting commit directly on main -> merge must abort & rollback to snapshot tag
    (repo_dir / "backend" / "service.py").write_text("VALUE = 777\n", encoding="utf-8")
    _git(repo_dir, "add", "backend/service.py")
    _git(repo_dir, "commit", "-m", "conflicting main commit")
    main_before_merge = _git(repo_dir, "rev-parse", "HEAD")
    assert main_before_merge != preflight.base_commit

    with pytest.raises(MergeConflictError):
        await mgr.merge_branches_in_order(
            project_root=repo_dir,
            run_id="run-11112222",
            base_branch="main",
            rollback_tag=preflight.rollback_tag,
            branches_in_topo_order=[wt_a.branch_name],
            worktree_ids=[wt_a.id],
        )

    assert _git(repo_dir, "rev-parse", "HEAD") == preflight.base_commit
    assert (repo_dir / "backend" / "service.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    pruned = await mgr.cleanup_run_worktrees(run_id="run-11112222", project_root=repo_dir)
    assert all(w.status.value == "PRUNED" for w in pruned)
    assert not path_a.exists()
