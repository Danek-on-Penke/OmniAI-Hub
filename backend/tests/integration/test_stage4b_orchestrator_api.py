"""Integration tests for Stage 4B Orchestrator API, mock_cli_worker, Self-Heal, WS PTY, and Merge Gate."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.main import create_app


class InMemoryKeyring:
    """In-memory keyring test double preventing Windows Credential Manager access."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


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


def _init_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    _git(repo_dir, "init", "-b", "main")
    _git(repo_dir, "config", "user.name", "Test Author")
    _git(repo_dir, "config", "user.email", "test@omniai.local")
    (repo_dir / "backend").mkdir()
    (repo_dir / "frontend").mkdir()
    (repo_dir / "AGENTS.md").write_text("# Project Contract\n", encoding="utf-8")
    (repo_dir / "backend" / "init.py").write_text("INIT = True\n", encoding="utf-8")
    (repo_dir / "frontend" / "index.ts").write_text("export const ROOT = true;\n", encoding="utf-8")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "initial commit")


def _drain_ws_until_run_status(
    ws: Any,
    run_id: str,
    target_statuses: set[str],
    max_events: int = 250,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for _ in range(max_events):
        evt = ws.receive_json()
        collected.append(evt)
        if evt.get("event_type") == "dag.status":
            payload = evt.get("payload", {})
            if payload.get("run_id") == run_id and payload.get("status") in target_statuses:
                return collected
    raise AssertionError(f"Timed out waiting for dag.status in {target_statuses} for run_id={run_id}")


def test_orchestrator_parallel_edit_approve_ws_stream_and_merge_gate(tmp_path: Path) -> None:
    """Full lifecycle: plan -> edit validation -> approve -> 2 parallel worktrees -> HITL merge -> cleanup."""
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    data_dir = tmp_path / "hub_data"

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Register & activate test git repository as active project
        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "stage4-repo", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            # 2. Create orchestrator run -> AWAITING_PLAN_APPROVAL + DAG_PLAN approval created
            r_create = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={
                    "project_id": project_id,
                    "prompt": "Реализуй новый функционал в backend и frontend параллельно",
                },
            )
            assert r_create.status_code == 201
            run = r_create.json()
            run_id = run["id"]
            assert run["status"] == "AWAITING_PLAN_APPROVAL"
            assert run["approval_id"] is not None
            assert len(run["tasks"]) >= 2

            # 3. Attempting to update DAG plan with overlapping allowed_paths must fail 422
            r_bad_plan = client.put(
                f"/api/v1/orchestrator/runs/{run_id}/plan",
                headers=headers,
                json={
                    "tasks": [
                        {
                            "task_key": "t_one",
                            "title": "One",
                            "description": "Edit backend",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["ok"],
                        },
                        {
                            "task_key": "t_two",
                            "title": "Two",
                            "description": "Collision edit",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/init.py"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["ok"],
                        },
                    ]
                },
            )
            assert r_bad_plan.status_code == 422
            assert r_bad_plan.json()["error_code"] == "DAG_VALIDATION_FAILED"

            # 4. Valid plan edit with strictly disjoint parallel tasks
            r_good_plan = client.put(
                f"/api/v1/orchestrator/runs/{run_id}/plan",
                headers=headers,
                json={
                    "goal_summary": "Parallel mock_cli_worker run in backend and frontend",
                    "tasks": [
                        {
                            "task_key": "worker_be",
                            "title": "Backend module",
                            "description": "Create isolated Python module",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Backend file created cleanly"],
                        },
                        {
                            "task_key": "worker_fe",
                            "title": "Frontend module",
                            "description": "Create isolated TS module",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["frontend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Frontend file created cleanly"],
                        },
                    ],
                },
            )
            assert r_good_plan.status_code == 200
            edited_run = r_good_plan.json()
            assert [t["task_key"] for t in edited_run["tasks"]] == ["worker_be", "worker_fe"]

            # 5. Approve plan -> starts Contract Freeze -> parallel Worktrees -> Verification -> AWAITING_MERGE_APPROVAL
            r_approve = client.post(
                f"/api/v1/orchestrator/runs/{run_id}/approve",
                headers=headers,
                json={"decision_note": "Approved for parallel execution"},
            )
            assert r_approve.status_code == 202

            ws_events = _drain_ws_until_run_status(ws, run_id, {"AWAITING_MERGE_APPROVAL", "FAILED"})
            assert any(e.get("event_type") == "pty.output" for e in ws_events)
            assert any(e.get("event_type") == "dag.task_update" for e in ws_events)
            assert any(
                e.get("event_type") == "dag.status" and e.get("payload", {}).get("status") == "AWAITING_MERGE_APPROVAL"
                for e in ws_events
            )

        # 6. Inspect hydrated run details, task logs, isolation on main before merge
        r_detail = client.get(f"/api/v1/orchestrator/runs/{run_id}", headers=headers)
        assert r_detail.status_code == 200
        detail = r_detail.json()
        assert detail["status"] == "AWAITING_MERGE_APPROVAL"
        assert detail["boundary_ok"] is True
        assert detail["merge_approval_id"] is not None
        assert len(detail["tasks"]) == 2
        for t in detail["tasks"]:
            assert t["status"] == "COMPLETED"
            assert t["boundary_ok"] is True
            assert t["report_content"] is not None
            assert len(t["changed_files"]) >= 1

        # Main branch must NOT contain worker files yet (strict worktree isolation)
        assert not (repo_dir / "backend" / "hub_worker_worker_be.py").exists()
        assert not (repo_dir / "frontend" / "hub_worker_worker_fe.ts").exists()

        # Verify task ring-buffer logs REST pagination
        first_task_id = detail["tasks"][0]["id"]
        r_logs = client.get(
            f"/api/v1/orchestrator/runs/{run_id}/tasks/{first_task_id}/logs?offset=0&limit=50",
            headers=headers,
        )
        assert r_logs.status_code == 200
        logs_body = r_logs.json()
        assert logs_body["total_lines"] >= 1
        assert any("mock_cli_worker" in item["chunk_utf8"] for item in logs_body["items"])

        # 7. Approve HITL Merge Gate -> merges both branches into main, updates AGENTS.md, cleans worktrees
        r_merge = client.post(
            f"/api/v1/orchestrator/runs/{run_id}/merge",
            headers=headers,
            json={"update_agents_md": True, "decision_note": "Looks clean"},
        )
        assert r_merge.status_code == 200
        merged_run = r_merge.json()
        assert merged_run["status"] == "COMPLETED"
        assert all(w["status"] == "MERGED" and not w["pending_cleanup"] for w in merged_run["worktrees"])

        assert (repo_dir / "backend" / "hub_worker_worker_be.py").is_file()
        assert (repo_dir / "frontend" / "hub_worker_worker_fe.ts").is_file()
        assert f"Orchestrator Run {run_id[:8]}" in (repo_dir / "AGENTS.md").read_text(encoding="utf-8")

        wt_list = _git(repo_dir, "worktree", "list", "--porcelain")
        for w in merged_run["worktrees"]:
            assert w["worktree_path"] not in wt_list
            assert not Path(w["worktree_path"]).exists()


def test_orchestrator_boundary_block_self_heal_abort_and_pty_input(tmp_path: Path) -> None:
    """Verify boundary blocking (409 on merge), 2-attempt Self-Heal, Rollback Abort, and WS pty.input."""
    repo_dir = tmp_path / "repo"
    _init_git_repo(repo_dir)
    data_dir = tmp_path / "hub_data"

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "stage4-edge", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            # --- Case A: Hard Boundary Violation blocks Merge Gate & logs SECURITY_BLOCK ---
            r_bad = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={"project_id": project_id, "prompt": "Test persistent boundary violation", "execution_mode_hint": "single_cli_agent"},
            )
            assert r_bad.status_code == 201
            bad_id = r_bad.json()["id"]
            client.put(
                f"/api/v1/orchestrator/runs/{bad_id}/plan",
                headers=headers,
                json={
                    "tasks": [
                        {
                            "task_key": "bad_worker",
                            "title": "Violator",
                            "description": "Simulate breach [mock_cli:boundary_violation]",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Should be blocked"],
                            "max_attempts": 1,
                        }
                    ]
                },
            )
            client.post(f"/api/v1/orchestrator/runs/{bad_id}/approve", headers=headers)
            _drain_ws_until_run_status(ws, bad_id, {"FAILED"})

            detail_bad = client.get(f"/api/v1/orchestrator/runs/{bad_id}", headers=headers).json()
            assert detail_bad["status"] == "FAILED"
            assert detail_bad["boundary_ok"] is False
            assert detail_bad["tasks"][0]["status"] == "ESCALATED"
            assert any("AGENTS.md" in v for v in detail_bad["boundary_violations"])

            r_merge_blocked = client.post(f"/api/v1/orchestrator/runs/{bad_id}/merge", headers=headers)
            assert r_merge_blocked.status_code == 409
            assert (repo_dir / "AGENTS.md").read_text(encoding="utf-8") == "# Project Contract\n"

            client.post(f"/api/v1/orchestrator/runs/{bad_id}/rollback", headers=headers)

            # --- Case B: Self-Heal recovers from fail_once AND boundary_violation_once ---
            r_heal = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={"project_id": project_id, "prompt": "Self-heal recovery test"},
            )
            assert r_heal.status_code == 201
            heal_id = r_heal.json()["id"]
            client.put(
                f"/api/v1/orchestrator/runs/{heal_id}/plan",
                headers=headers,
                json={
                    "tasks": [
                        {
                            "task_key": "heal_fail",
                            "title": "Recover from failure",
                            "description": "Test retry [mock_cli:fail_once]",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Recovers on attempt 2"],
                            "max_attempts": 3,
                        },
                        {
                            "task_key": "heal_bound",
                            "title": "Recover from boundary slip",
                            "description": "Test sanitize [mock_cli:boundary_violation_once]",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["frontend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Recovers cleanly on attempt 2"],
                            "max_attempts": 3,
                        },
                    ]
                },
            )
            client.post(f"/api/v1/orchestrator/runs/{heal_id}/approve", headers=headers)
            _drain_ws_until_run_status(ws, heal_id, {"AWAITING_MERGE_APPROVAL", "FAILED"})
            heal_detail = client.get(f"/api/v1/orchestrator/runs/{heal_id}", headers=headers).json()
            assert heal_detail["status"] == "AWAITING_MERGE_APPROVAL"
            assert all(t["attempt_count"] == 2 and t["status"] == "COMPLETED" for t in heal_detail["tasks"])
            client.post(f"/api/v1/orchestrator/runs/{heal_id}/rollback", headers=headers)

            # --- Case C: Abort long sleep process rapidly + clean up worktree ---
            r_abort_create = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={"project_id": project_id, "prompt": "Abort test", "execution_mode_hint": "single_cli_agent"},
            )
            abort_id = r_abort_create.json()["id"]
            client.put(
                f"/api/v1/orchestrator/runs/{abort_id}/plan",
                headers=headers,
                json={
                    "tasks": [
                        {
                            "task_key": "slow_worker",
                            "title": "Long running",
                            "description": "Sleep for cancel [mock_cli:sleep:15]",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Aborted fast"],
                        }
                    ]
                },
            )
            t0 = time.monotonic()
            client.post(f"/api/v1/orchestrator/runs/{abort_id}/approve", headers=headers)
            # Wait for first pty.output showing process started
            for _ in range(100):
                evt = ws.receive_json()
                if evt.get("event_type") == "pty.output" and evt.get("payload", {}).get("run_id") == abort_id:
                    break
            r_abort_done = client.post(
                f"/api/v1/orchestrator/runs/{abort_id}/rollback",
                headers=headers,
                json={"reason": "Cancelled by user test", "cleanup_worktrees": True},
            )
            elapsed = time.monotonic() - t0
            assert r_abort_done.status_code == 200
            assert r_abort_done.json()["status"] == "CANCELLED"
            assert elapsed < 8.0, f"Abort took too long: {elapsed:.2f}s"

            # --- Case D: Interactive pty.input over WebSocket ---
            r_int = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={"project_id": project_id, "prompt": "Interactive test", "execution_mode_hint": "single_cli_agent"},
            )
            int_id = r_int.json()["id"]
            int_task_id = r_int.json()["tasks"][0]["id"]
            client.put(
                f"/api/v1/orchestrator/runs/{int_id}/plan",
                headers=headers,
                json={
                    "tasks": [
                        {
                            "task_key": "int_worker",
                            "title": "Interactive stdin",
                            "description": "Wait stdin [mock_cli:interactive]",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Reads stdin"],
                        }
                    ]
                },
            )
            int_task_id = client.get(f"/api/v1/orchestrator/runs/{int_id}", headers=headers).json()["tasks"][0]["id"]
            client.post(f"/api/v1/orchestrator/runs/{int_id}/approve", headers=headers)
            for _ in range(120):
                evt = ws.receive_json()
                if (
                    evt.get("event_type") == "pty.output"
                    and evt.get("payload", {}).get("run_id") == int_id
                    and "stdin" in evt.get("payload", {}).get("chunk_utf8", "").lower()
                ):
                    break
            ws.send_json(
                {
                    "event_type": "pty.input",
                    "payload": {
                        "run_id": int_id,
                        "dag_task_id": int_task_id,
                        "data": "yes_proceed_stage4\n",
                    },
                }
            )
            _drain_ws_until_run_status(ws, int_id, {"AWAITING_MERGE_APPROVAL", "FAILED"})
            int_detail = client.get(f"/api/v1/orchestrator/runs/{int_id}", headers=headers).json()
            assert int_detail["status"] == "AWAITING_MERGE_APPROVAL"
            wt_file = Path(int_detail["tasks"][0]["worktree_path"]) / "backend" / "hub_worker_int_worker.py"
            assert "yes_proceed_stage4" in wt_file.read_text(encoding="utf-8")
            client.post(f"/api/v1/orchestrator/runs/{int_id}/cleanup", headers=headers)
            client.post(f"/api/v1/orchestrator/runs/{int_id}/rollback", headers=headers)
