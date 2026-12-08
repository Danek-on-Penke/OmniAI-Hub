"""Integration tests for Stage 4A IDE backend: Safe project file CRUD, SelfEditGuard audit, and interactive Terminal WS."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import ProjectCreateRequest
from app.core.security import SecretRedactor
from app.main import create_app
from app.projects.project_service import ProjectService

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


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
    (repo_dir / "AGENTS.md").write_text("# IDE Project\n", encoding="utf-8")
    (repo_dir / ".env").write_text("SECRET_TOKEN=top_secret\n", encoding="utf-8")
    (repo_dir / "src").mkdir()
    (repo_dir / "src" / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (repo_dir / "scripts").mkdir()
    (repo_dir / "scripts" / "dev.ps1").write_text("Write-Output 'dev'\n", encoding="utf-8")
    _git(repo_dir, "add", "AGENTS.md", "src/main.py", "scripts/dev.ps1")
    _git(repo_dir, "commit", "-m", "initial commit")


def test_project_ide_file_crud_and_security_guards(tmp_path: Path) -> None:
    """Verify PUT /file, POST /mkdir, DELETE /file, traversal/.git/.env blocks, and SelfEditGuard audit logging."""
    repo_dir = tmp_path / "ide_repo"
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
            json={"name": "ide-project", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        # 1. Create folder via POST /mkdir and verify include_dirs=true returns it
        r_mkdir = client.post(
            f"/api/v1/projects/{project_id}/mkdir",
            headers=headers,
            json={"path": "src/new_pkg"},
        )
        assert r_mkdir.status_code == 200
        mk_body = r_mkdir.json()
        assert mk_body["rel_path"] == "src/new_pkg"
        assert mk_body["created"] is True

        r_list = client.get(
            f"/api/v1/projects/{project_id}/files?include_dirs=true&limit=200",
            headers=headers,
        )
        assert r_list.status_code == 200
        entries = r_list.json()
        assert any(
            e["rel_path"] == "src/new_pkg" and e["entry_type"] == "dir" for e in entries
        )

        # 2. Create file with UTF-8 content via PUT /file, then update it, then delete it
        sample_code = "# Кириллица и UTF-8\ndef greet() -> str:\n    return 'Привет IDE'\n"
        r_put_create = client.put(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            json={"path": "src/new_pkg/hello.py", "content": sample_code},
        )
        assert r_put_create.status_code == 200
        assert r_put_create.json()["created"] is True
        assert r_put_create.json()["rel_path"] == "src/new_pkg/hello.py"

        r_read = client.get(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            params={"path": "src/new_pkg/hello.py"},
        )
        assert r_read.status_code == 200
        assert r_read.json()["content"] == sample_code

        updated_code = sample_code + "print(greet())\n"
        r_put_update = client.put(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            json={"path": "src/new_pkg/hello.py", "content": updated_code},
        )
        assert r_put_update.status_code == 200
        assert r_put_update.json()["created"] is False

        r_del = client.delete(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            params={"path": "src/new_pkg/hello.py"},
        )
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True

        r_after_del = client.get(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            params={"path": "src/new_pkg/hello.py"},
        )
        assert r_after_del.status_code == 404

        # 3. Security blocks: traversal (..), in-repo .., .git, .env, Win32 reserved names, ADS, UNC
        forbidden_paths = [
            "../outside.txt",
            "src/../../escape.txt",
            "src/../src/main.py",
            ".git/config",
            ".env",
            ".env.local",
            "src/CON.txt",
            r"\\server\share\leak.txt",
            "src/main.py:secret_stream",
        ]
        for bad_path in forbidden_paths:
            resp_put = client.put(
                f"/api/v1/projects/{project_id}/file",
                headers=headers,
                json={"path": bad_path, "content": "bad"},
            )
            assert resp_put.status_code == 403, f"Expected 403 PUT for {bad_path}, got {resp_put.status_code}"
            assert resp_put.json()["error_code"] == "PATH_SECURITY_ERROR"

            resp_mkdir = client.post(
                f"/api/v1/projects/{project_id}/mkdir",
                headers=headers,
                json={"path": bad_path},
            )
            assert resp_mkdir.status_code == 403, f"Expected 403 mkdir for {bad_path}, got {resp_mkdir.status_code}"

            resp_del = client.delete(
                f"/api/v1/projects/{project_id}/file",
                headers=headers,
                params={"path": bad_path},
            )
            assert resp_del.status_code == 403, f"Expected 403 DELETE for {bad_path}, got {resp_del.status_code}"

        # 4. SelfEditGuard immutable path edit emits warning + writes audit_logs while still allowing manual edit
        r_core_put = client.put(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            json={"path": "scripts/dev.ps1", "content": "Write-Output 'edited'\n"},
        )
        assert r_core_put.status_code == 200
        core_body = r_core_put.json()
        assert core_body["risk_level"] == "HIGH_RISK"
        assert "scripts/dev.ps1" in core_body["immutable_core_hits"]
        assert core_body["warning"] is not None

        r_audit = client.get("/api/v1/audit?limit=30", headers=headers)
        assert r_audit.status_code == 200
        assert any(
            ev["event_type"] == "PROJECT_FILE_WRITTEN"
            and ev["target_id"] == f"{project_id}:scripts/dev.ps1"
            for ev in r_audit.json()
        )

        # 5. Type mismatches: PUT over dir -> 400, mkdir over file -> 409, DELETE dir -> 400
        assert client.put(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            json={"path": "src/new_pkg", "content": "nope"},
        ).status_code == 400
        assert client.post(
            f"/api/v1/projects/{project_id}/mkdir",
            headers=headers,
            json={"path": "src/main.py"},
        ).status_code == 409
        assert client.delete(
            f"/api/v1/projects/{project_id}/file",
            headers=headers,
            params={"path": "src/new_pkg"},
        ).status_code == 400


@pytest.mark.asyncio
async def test_self_repo_ide_edit_writes_audit_log_and_warning(tmp_path: Path) -> None:
    """Verify editing a non-core file in the running omni-hub self-repo emits warning and audit_logs event."""
    repo_dir = tmp_path / "self_repo"
    _init_git_repo(repo_dir)
    schema_sql = Path(__file__).resolve().parents[3] / "schemas" / "database.sql"
    db = DatabaseManager(db_path=tmp_path / "self_test.db", schema_sql_path=schema_sql)
    await db.initialize(force_disable_vec=True)
    audit = AuditLogger(db=db, redactor=SecretRedactor())
    svc = ProjectService(
        db=db,
        repo_root=repo_dir,
        audit=audit,
        running_repo_root=repo_dir,
    )
    proj = await svc.create_project(
        ProjectCreateRequest(name="omni-hub-self", root_path=str(repo_dir), default_branch="main")
    )
    res = await svc.write_file(proj.id, rel_path="src/main.py", content="print('self edit')\n")
    assert res.is_self_repo is True
    assert res.risk_level == "NORMAL"
    assert res.warning is not None and "self-repo" in res.warning
    logs = await audit.list_entries(limit=10)
    assert any(
        ev.event_type == "PROJECT_FILE_WRITTEN" and ev.target_id == f"{proj.id}:src/main.py"
        for ev in logs
    )


def test_project_interactive_terminal_websocket(tmp_path: Path) -> None:
    """Verify WebSocket /projects/{id}/terminal/ws runs PowerShell in project root & handles resize/input/output."""
    repo_dir = tmp_path / "term_repo"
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
            json={"name": "term-project", "root_path": str(repo_dir), "default_branch": "main"},
        )
        assert r_proj.status_code == 201
        project_id = r_proj.json()["id"]

        # Reject missing token and foreign Origin before accepting WS
        with (
            pytest.raises(WebSocketDenialResponse),
            client.websocket_connect(
                f"/api/v1/projects/{project_id}/terminal/ws",
                headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
            ),
        ):
            pass

        with (
            pytest.raises(WebSocketDenialResponse),
            client.websocket_connect(
                f"/api/v1/projects/{project_id}/terminal/ws?token={token}",
                headers={"Host": "127.0.0.1:18470", "Origin": "https://evil.com"},
            ),
        ):
            pass

        with client.websocket_connect(
            f"/api/v1/projects/{project_id}/terminal/ws?token={token}&cols=90&rows=24",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            ready_msg = ws.receive_json()
            assert ready_msg["type"] == "ready"
            assert Path(ready_msg["cwd"]).resolve() == repo_dir.resolve()

            ws.send_text(json.dumps({"type": "resize", "cols": 112, "rows": 30}))
            ws.send_text(
                json.dumps(
                    {
                        "type": "input",
                        "data": "Write-Output ('OMNIAI_' + 'IDE_TERM_OK')\r",
                    }
                )
            )

            collected_output: list[str] = []
            plain_joined = ""
            for _ in range(400):
                msg = ws.receive_json()
                if msg.get("type") == "output" and isinstance(msg.get("data"), str):
                    collected_output.append(msg["data"])
                    plain_joined = _ANSI_ESCAPE_RE.sub("", "".join(collected_output))
                    if "OMNIAI_IDE_TERM_OK" in plain_joined:
                        break
                elif msg.get("type") in {"exit", "error"}:
                    break

            assert "OMNIAI_IDE_TERM_OK" in plain_joined
