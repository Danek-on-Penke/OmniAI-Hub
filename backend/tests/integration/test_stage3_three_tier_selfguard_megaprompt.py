"""Integration & unit verification for Stage 3:
1. Strict 3-tier Orchestrator loop (Architect Flagship -> Coder Eco <-> Tester Balanced) + max_review_cycles guard.
2. Self-Protection contour: SelfEditGuard (HIGH_RISK / Immutable Guardrail Lock + HITL requirement) & Anti-Recursion (429).
3. Step-by-step Megaprompt preparation endpoint (/api/v1/chat/megaprompt/prepare).
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.config import load_settings
from app.core.security import SelfEditGuard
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
    (repo_dir / "scripts").mkdir()
    (repo_dir / "AGENTS.md").write_text("# Project Contract\n", encoding="utf-8")
    (repo_dir / "backend" / "init.py").write_text("INIT = True\n", encoding="utf-8")
    (repo_dir / "frontend" / "index.ts").write_text("export const ROOT = true;\n", encoding="utf-8")
    (repo_dir / "scripts" / "dev.ps1").write_text("Write-Output 'ok'\n", encoding="utf-8")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "initial commit")


def _drain_ws_until_run_status(
    ws: Any,
    run_id: str,
    target_statuses: set[str],
    max_events: int = 300,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for _ in range(max_events):
        evt = ws.receive_json()
        collected.append(evt)
        if evt.get("event_type") == "dag.status":
            payload = evt.get("payload", {})
            if payload.get("run_id") == run_id and payload.get("status") in target_statuses:
                return collected
    raise AssertionError(
        f"Timed out waiting for dag.status in {target_statuses} for run_id={run_id}"
    )


def test_strict_three_tier_tester_catches_bug_and_coder_fixes_on_cycle_2(tmp_path: Path) -> None:
    """Level-3 Tester catches bug in Cycle 1 -> returns CHANGES_REQUESTED -> Coder fixes in Cycle 2 -> APPROVED."""
    repo_dir = tmp_path / "repo_3tier"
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
            json={"name": "three-tier-repo", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_create = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={
                    "project_id": project_id,
                    "prompt": "Реализуй изолированный модуль backend для ревью Тестировщика",
                    "orchestration_mode": "strict_three_tier",
                    "max_review_cycles": 4,
                    "budget_limit_usd": 5.0,
                },
            )
            assert r_create.status_code == 201
            run = r_create.json()
            run_id = run["id"]
            assert run["orchestration_mode"] == "strict_three_tier"
            assert run["max_review_cycles"] == 4
            assert run["architect_tier_label"] == "Архитектор · Flagship"

            r_plan = client.put(
                f"/api/v1/orchestrator/runs/{run_id}/plan",
                headers=headers,
                json={
                    "goal_summary": "Verify strict 3-tier bug catch and fix loop",
                    "tasks": [
                        {
                            "task_key": "tier_bug_fix",
                            "title": "Backend module with reviewer defect",
                            "description": "[mock_cli:tester_bug_once] Write clean Python code without defect markers",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["No REVIEWER_FAIL markers remain in diff"],
                        }
                    ],
                },
            )
            assert r_plan.status_code == 200

            r_approve = client.post(
                f"/api/v1/orchestrator/runs/{run_id}/approve",
                headers=headers,
                json={},
            )
            assert r_approve.status_code == 202

            events = _drain_ws_until_run_status(ws, run_id, {"AWAITING_MERGE_APPROVAL", "FAILED"})
            assert any(
                evt.get("event_type") == "dag.task_update"
                and evt.get("payload", {}).get("reviewer_verdict") == "CHANGES_REQUESTED"
                for evt in events
            )

        r_detail = client.get(f"/api/v1/orchestrator/runs/{run_id}", headers=headers)
        assert r_detail.status_code == 200
        finished = r_detail.json()
        assert finished["status"] == "AWAITING_MERGE_APPROVAL"
        assert len(finished["tasks"]) == 1
        task = finished["tasks"][0]
        assert task["status"] == "COMPLETED"
        assert task["review_cycle"] == 2
        assert task["reviewer_verdict"] == "APPROVED"
        assert len(task["review_history"]) == 2
        assert task["review_history"][0]["verdict"] == "CHANGES_REQUESTED"
        assert "REVIEWER_FAIL" in (task["review_history"][0]["bug_report"] or "")
        assert task["review_history"][1]["verdict"] == "APPROVED"


def test_strict_three_tier_max_review_cycles_exhaustion_escalates(tmp_path: Path) -> None:
    """When Tester keeps rejecting beyond max_review_cycles=2, run stops cleanly & raises ESCALATION_OVERRIDE HITL."""
    repo_dir = tmp_path / "repo_exhaust"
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
            json={"name": "exhaust-repo", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_create = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={
                    "project_id": project_id,
                    "prompt": "Неисправимый дефект для проверки лимита кругов",
                    "orchestration_mode": "strict_three_tier",
                    "max_review_cycles": 2,
                    "budget_limit_usd": 5.0,
                },
            )
            assert r_create.status_code == 201
            run_id = r_create.json()["id"]

            r_plan = client.put(
                f"/api/v1/orchestrator/runs/{run_id}/plan",
                headers=headers,
                json={
                    "goal_summary": "Verify max_review_cycles=2 hard escalation stop",
                    "tasks": [
                        {
                            "task_key": "tier_always_bug",
                            "title": "Persistent reviewer failure",
                            "description": "[mock_cli:tester_bug_always] Always triggers REVIEWER_FAIL",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["backend/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Clean diff"],
                        }
                    ],
                },
            )
            assert r_plan.status_code == 200

            r_approve = client.post(
                f"/api/v1/orchestrator/runs/{run_id}/approve",
                headers=headers,
                json={},
            )
            assert r_approve.status_code == 202

            _drain_ws_until_run_status(ws, run_id, {"FAILED", "AWAITING_MERGE_APPROVAL"})

        r_detail = client.get(f"/api/v1/orchestrator/runs/{run_id}", headers=headers)
        assert r_detail.status_code == 200
        finished = r_detail.json()
        assert finished["status"] == "FAILED"
        task = finished["tasks"][0]
        assert task["status"] == "ESCALATED"
        assert task["review_cycle"] == 2
        assert task["reviewer_verdict"] == "ESCALATED"
        assert len(task["review_history"]) == 2

        r_app = client.get("/api/v1/approvals?status=PENDING", headers=headers)
        assert r_app.status_code == 200
        assert any(
            item["approval_type"] == "ESCALATION_OVERRIDE"
            and item["payload"].get("dag_task_id") == task["id"]
            for item in r_app.json()
        )


def test_self_edit_guard_blocks_high_risk_merge_until_hitl_and_anti_recursion_429(tmp_path: Path) -> None:
    """SelfEditGuard flags HIGH_RISK immutable paths, blocks /merge (409) until HITL approval, and depth>1 returns 429."""
    repo_dir = tmp_path / "repo_guard"
    _init_git_repo(repo_dir)
    data_dir = tmp_path / "hub_data"

    # Unit check on SelfEditGuard self-repo & immutable path matching
    guard = SelfEditGuard(running_repo_root=repo_dir)
    assert guard.is_self_repo(repo_dir) is True
    assess_core = guard.assess_paths(
        ["backend/app/core/security.py", ".env.production", "scripts/dev.ps1"],
        target_repo_root=repo_dir,
    )
    assert assess_core.is_self_repo is True
    assert assess_core.risk_level == "HIGH_RISK"
    assert set(assess_core.immutable_core_hits) == {
        ".env.production",
        "backend/app/core/security.py",
        "scripts/dev.ps1",
    }

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=InMemoryKeyring())
    token = settings.boot_session_token
    headers = {"Authorization": f"Bearer {token}", "Origin": "http://localhost:5173"}

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Anti-recursion guard checks
        r_depth1 = client.get(
            "/api/v1/projects",
            headers={**headers, "X-OmniAI-Recursion-Depth": "1"},
        )
        assert r_depth1.status_code == 200

        r_depth2 = client.get(
            "/api/v1/projects",
            headers={**headers, "X-OmniAI-Recursion-Depth": "2"},
        )
        assert r_depth2.status_code == 429
        assert r_depth2.json()["error_code"] == "RECURSION_LIMIT_EXCEEDED"

        r_audit = client.get("/api/v1/audit?limit=30", headers=headers)
        assert r_audit.status_code == 200
        assert any(
            ev["event_type"] == "RECURSION_DEPTH_EXCEEDED" and ev["severity"] == "SECURITY_BLOCK"
            for ev in r_audit.json()
        )

        # 2. Register repo and create HIGH_RISK run targeting scripts/dev.ps1
        r_proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "guard-repo", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        with client.websocket_connect(
            f"/api/v1/ws?token={token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_create = client.post(
                "/api/v1/orchestrator/runs",
                headers=headers,
                json={
                    "project_id": project_id,
                    "prompt": "Обнови scripts/dev.ps1",
                    "orchestration_mode": "strict_three_tier",
                    "max_review_cycles": 2,
                },
            )
            assert r_create.status_code == 201
            run_id = r_create.json()["id"]

            r_plan = client.put(
                f"/api/v1/orchestrator/runs/{run_id}/plan",
                headers=headers,
                json={
                    "goal_summary": "Update immutable scripts path safely via HITL lock",
                    "tasks": [
                        {
                            "task_key": "edit_scripts",
                            "title": "Edit script helper",
                            "description": "Write isolated script artifact under scripts/dev.ps1 scope",
                            "depends_on": [],
                            "assigned_provider_id": "mock_cli",
                            "assigned_model_id": "mock_cli/mock-cli-worker",
                            "allowed_paths": ["scripts/**"],
                            "forbidden_paths": [],
                            "verification_commands": ["git status --short"],
                            "acceptance_criteria": ["Clean status"],
                        }
                    ],
                },
            )
            assert r_plan.status_code == 200
            assert r_plan.json()["risk_level"] == "HIGH_RISK"

            r_approve = client.post(
                f"/api/v1/orchestrator/runs/{run_id}/approve",
                headers=headers,
                json={},
            )
            assert r_approve.status_code == 202

            _drain_ws_until_run_status(ws, run_id, {"AWAITING_MERGE_APPROVAL", "FAILED"})

        r_ready = client.get(f"/api/v1/orchestrator/runs/{run_id}", headers=headers)
        assert r_ready.status_code == 200
        ready_run = r_ready.json()
        assert ready_run["status"] == "AWAITING_MERGE_APPROVAL"
        assert ready_run["risk_level"] == "HIGH_RISK"
        merge_approval_id = ready_run["merge_approval_id"]
        assert merge_approval_id is not None

        # Merge MUST be blocked with 409 until merge_approval_id is explicitly APPROVED via /approvals/.../resolve
        r_merge_blocked = client.post(
            f"/api/v1/orchestrator/runs/{run_id}/merge",
            headers=headers,
            json={},
        )
        assert r_merge_blocked.status_code == 409
        assert "Immutable Guardrail Lock" in r_merge_blocked.json()["message"]

        # Resolve HITL approval explicitly
        r_hitl = client.post(
            f"/api/v1/approvals/{merge_approval_id}/resolve",
            headers=headers,
            json={"decision": "APPROVED", "decision_note": "Approved HIGH_RISK change in test"},
        )
        assert r_hitl.status_code == 200

        # Now merge MUST succeed
        r_merge_ok = client.post(
            f"/api/v1/orchestrator/runs/{run_id}/merge",
            headers=headers,
            json={"approval_id": merge_approval_id},
        )
        assert r_merge_ok.status_code == 200
        assert r_merge_ok.json()["status"] == "COMPLETED"


def test_megaprompt_prepare_endpoint_with_obsidian_and_project_context(tmp_path: Path) -> None:
    """POST /api/v1/chat/megaprompt/prepare deconstructs & formats a structured prompt with Obsidian & file refs."""
    repo_dir = tmp_path / "repo_mega"
    _init_git_repo(repo_dir)
    vault_dir = tmp_path / "obsidian_vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    (vault_dir / "architecture.md").write_text(
        "---\ntags: [architecture, cache]\n---\n# Architecture Cache\nUse SQLite FTS5 + vector RRF.\n",
        encoding="utf-8",
    )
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
            json={"name": "mega-repo", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        r_obs = client.put(
            "/api/v1/memory/obsidian/config",
            headers=headers,
            json={"vault_path": str(vault_dir)},
        )
        assert r_obs.status_code == 200

        r_reidx = client.post("/api/v1/memory/obsidian/reindex", headers=headers)
        assert r_reidx.status_code == 202
        for _ in range(30):
            st_resp = client.get("/api/v1/memory/obsidian/status", headers=headers)
            assert st_resp.status_code == 200
            if st_resp.json().get("indexed_notes", 0) >= 1:
                break
            time.sleep(0.1)

        r_mega = client.post(
            "/api/v1/chat/megaprompt/prepare",
            headers=headers,
            json={
                "prompt": "Спроектируй локальное кэширование запросов Obsidian и @file:backend/init.py",
                "project_id": project_id,
                "mentioned_files": ["backend/init.py"],
                "mentioned_obsidian_notes": ["architecture"],
            },
        )
        assert r_mega.status_code == 200
        body = r_mega.json()
        assert body["original_prompt"].startswith("Спроектируй")
        assert body["deconstructor_model_id"]
        assert body["architect_model_id"]
        assert body["deconstruction"]["goal"]
        assert len(body["deconstruction"]["constraints"]) >= 2
        assert len(body["deconstruction"]["quality_criteria"]) >= 1
        assert "backend/init.py" in body["attached_files"]
        assert len(body["obsidian_refs"]) >= 1
        assert "# Задача" in body["prepared_megaprompt"]
        assert "backend/init.py" in body["prepared_megaprompt"]

        r_audit = client.get("/api/v1/audit?limit=20", headers=headers)
        assert r_audit.status_code == 200
        assert any(ev["event_type"] == "MEGAPROMPT_PREPARED" for ev in r_audit.json())
