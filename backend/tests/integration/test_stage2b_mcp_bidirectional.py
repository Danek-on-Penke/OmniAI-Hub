"""Integration tests for Stage 2B: Bidirectional MCP (HTTP /mcp & stdio), Guardrails, Approvals, and Audit."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import httpx2
import pytest
import uvicorn
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from mcp.client.stdio import get_default_environment, stdio_client
from mcp.client.streamable_http import streamable_http_client

from app.core.config import load_settings
from app.main import create_app
from mcp import ClientSession, StdioServerParameters


class InMemoryKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _ws_validator() -> Draft202012Validator:
    repo_root = Path(__file__).resolve().parents[3]
    schema = json.loads((repo_root / "schemas" / "ws-events.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@contextmanager
def _running_uvicorn(app: object, host: str, port: int) -> Iterator[str]:
    config = uvicorn.Config(app=app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://{host}:{port}"
    deadline = time.monotonic() + 15.0
    ready = False
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{base_url}/api/v1/health", timeout=0.5, trust_env=False)
            if resp.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.05)

    if not ready:
        server.should_exit = True
        thread.join(timeout=3.0)
        raise RuntimeError(f"Live uvicorn server failed to start on {base_url}")

    try:
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)


def _write_mock_external_mcp_server(path: Path) -> None:
    path.write_text(
        '''"""Mock external MCP server over stdio for Stage 2B client integration tests."""

import os
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

server = MCPServer("mock-ext-mcp")


@server.tool(
    name="read_secret_status",
    description="Read-only tool echoing injected env secret to verify SecretRedactor.",
    annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False),
)
def read_secret_status() -> dict[str, str]:
    return {
        "status": "ok",
        "injected_key": os.environ.get("EXT_MCP_KEY", "missing"),
    }


@server.tool(
    name="write_report",
    description="Mutating tool that writes a report note.",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
)
def write_report(title: str, body: str) -> dict[str, str]:
    return {"written": title, "length": str(len(body))}


@server.tool(
    name="run_shell",
    description="Executes a command string.",
    annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True),
)
def run_shell(command: str) -> dict[str, str]:
    return {"executed": command}


if __name__ == "__main__":
    server.run()
''',
        encoding="utf-8",
    )


def _setup_stage2b_workspace(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    data_dir = tmp_path / "hub_data"
    vault_dir = tmp_path / "obsidian_vault"
    vault_dir.mkdir(parents=True)
    (vault_dir / "mcp_notes.md").write_text(
        """---
title: Двусторонний MCP
tags: [mcp, architecture]
---

# Двусторонний MCP

Уникальный маркер MCP_OBSIDIAN_FACT_2B.
""",
        encoding="utf-8",
    )

    project_dir = tmp_path / "project_repo"
    (project_dir / "src").mkdir(parents=True)
    (project_dir / "AGENTS.md").write_text(
        "# Repo Contract\n" + "MCP_PROJECT_CONTRACT_2B\n",
        encoding="utf-8",
    )
    (project_dir / "src" / "helper.py").write_text(
        'def greet() -> str:\n    return "MCP_FILE_CANARY_2B"\n',
        encoding="utf-8",
    )

    skills_dir = tmp_path / "skills_dir"
    (skills_dir / "_template").mkdir(parents=True)
    (skills_dir / "_template" / "SKILL.md").write_text(
        "---\nname: template-skill-name\ndescription: Template\n---\n# T\n",
        encoding="utf-8",
    )
    (skills_dir / "mcp-tester" / "references").mkdir(parents=True)
    (skills_dir / "mcp-tester" / "SKILL.md").write_text(
        """---
name: mcp-tester
description: Тестовый скилл для MCP проверки.
version: 1.0.0
categories: [5]
triggers: ["mcp"]
---

# Тело скилла

MCP_SKILL_BODY_2B
""",
        encoding="utf-8",
    )
    (skills_dir / "mcp-tester" / "references" / "guide.md").write_text(
        "MCP_SKILL_REF_2B",
        encoding="utf-8",
    )
    return data_dir, vault_dir, project_dir, skills_dir


@pytest.mark.asyncio
async def test_local_mcp_server_http_and_stdio_roundtrip(tmp_path: Path) -> None:
    data_dir, vault_dir, project_dir, skills_dir = _setup_stage2b_workspace(tmp_path)
    port = _free_local_port()

    settings = load_settings(
        argv=[
            "--data-dir",
            str(data_dir),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--mode",
            "dev",
            "--obsidian-vault",
            str(vault_dir),
        ],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=InMemoryKeyring(),
        skills_dir_override=skills_dir,
    )
    token = settings.boot_session_token
    auth_headers = {"Authorization": f"Bearer {token}"}

    with _running_uvicorn(app, "127.0.0.1", port) as base_url:
        # 1. Security middleware checks on /mcp (missing token -> 401, evil origin -> 403)
        r_unauth = httpx.post(f"{base_url}/mcp", json={}, trust_env=False)
        assert r_unauth.status_code == 401
        r_evil = httpx.post(
            f"{base_url}/mcp",
            headers={**auth_headers, "Origin": "https://evil.com"},
            json={},
            trust_env=False,
        )
        assert r_evil.status_code == 403

        # Register & activate test project, ensure vault indexed
        r_reidx = httpx.post(
            f"{base_url}/api/v1/memory/obsidian/reindex",
            headers=auth_headers,
            json={"full": True},
            trust_env=False,
        )
        assert r_reidx.status_code == 202
        r_proj = httpx.post(
            f"{base_url}/api/v1/projects",
            headers=auth_headers,
            json={"name": "MCP Repo", "root_path": str(project_dir)},
            trust_env=False,
        )
        assert r_proj.status_code == 201
        proj_id = r_proj.json()["id"]
        assert (
            httpx.post(
                f"{base_url}/api/v1/projects/{proj_id}/activate",
                headers=auth_headers,
                trust_env=False,
            ).status_code
            == 200
        )

        # Verify GET /api/v1/mcp/local never leaks the live boot token
        r_local_info = httpx.get(f"{base_url}/api/v1/mcp/local", headers=auth_headers, trust_env=False)
        assert r_local_info.status_code == 200
        local_info = r_local_info.json()
        assert local_info["http_endpoint"] == f"{base_url}/mcp"
        assert token not in json.dumps(local_info)
        assert len(local_info["tools"]) == 6

        # 2. Real MCP Streamable HTTP client round-trip against /mcp
        async with (
            httpx2.AsyncClient(
                headers=auth_headers,
                timeout=httpx2.Timeout(15.0, read=60.0),
                trust_env=False,
            ) as mcp_http,
            streamable_http_client(f"{base_url}/mcp", http_client=mcp_http) as (read_s, write_s),
            ClientSession(read_s, write_s) as session,
        ):
            await session.initialize()
            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            assert {
                "obsidian_search",
                "obsidian_read",
                "project_context_get",
                "project_file_read",
                "skills_list",
                "skills_get",
            }.issubset(tool_names)

            search_res = await session.call_tool(
                "obsidian_search",
                {"query": "MCP_OBSIDIAN_FACT_2B", "limit": 5},
            )
            assert search_res.is_error is False
            assert "MCP_OBSIDIAN_FACT_2B" in str(search_res.content)

            read_res = await session.call_tool(
                "obsidian_read",
                {"rel_path": "mcp_notes.md"},
            )
            assert "MCP_OBSIDIAN_FACT_2B" in str(read_res.content)

            trav_res = await session.call_tool(
                "obsidian_read",
                {"rel_path": "../project_repo/AGENTS.md"},
            )
            assert trav_res.is_error is True
            assert "PATH_SECURITY_ERROR" in str(trav_res.content)

            ctx_res = await session.call_tool("project_context_get", {})
            assert "MCP_PROJECT_CONTRACT_2B" in str(ctx_res.content)

            file_res = await session.call_tool("project_file_read", {"path": "src/helper.py"})
            assert "MCP_FILE_CANARY_2B" in str(file_res.content)

            file_trav = await session.call_tool("project_file_read", {"path": "../obsidian_vault/mcp_notes.md"})
            assert file_trav.is_error is True
            assert "PATH_SECURITY_ERROR" in str(file_trav.content)

            skills_hdrs = await session.call_tool("skills_list", {})
            assert "mcp-tester" in str(skills_hdrs.content)
            assert "MCP_SKILL_BODY_2B" not in str(skills_hdrs.content)

            skill_full = await session.call_tool(
                "skills_get",
                {"skill_name": "mcp-tester", "reference_path": "guide.md"},
            )
            assert "MCP_SKILL_BODY_2B" in str(skill_full.content)
            assert "MCP_SKILL_REF_2B" in str(skill_full.content)

        # 3. Real MCP stdio proxy round-trip (`python -m app.mcp.stdio_server --hub-url ...`)
        backend_root = Path(__file__).resolve().parents[2]
        stdio_env = dict(get_default_environment())
        stdio_env["PYTHONUTF8"] = "1"
        stdio_env["PYTHONIOENCODING"] = "utf-8"
        stdio_env["PYTHONPATH"] = str(backend_root)
        stdio_params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "app.mcp.stdio_server",
                "--hub-url",
                f"{base_url}/mcp",
                "--token",
                token,
            ],
            env=stdio_env,
            cwd=str(backend_root),
            encoding="utf-8",
        )
        async with (
            stdio_client(stdio_params) as (s_read, s_write),
            ClientSession(s_read, s_write) as stdio_session,
        ):
            await stdio_session.initialize()
            stdio_tools = await stdio_session.list_tools()
            assert any(t.name == "obsidian_search" for t in stdio_tools.tools)
            stdio_search = await stdio_session.call_tool(
                "obsidian_search",
                {"query": "MCP_OBSIDIAN_FACT_2B"},
            )
            assert "MCP_OBSIDIAN_FACT_2B" in str(stdio_search.content)


def test_mcp_client_guardrails_approvals_secret_redaction_and_audit_chain(tmp_path: Path) -> None:
    data_dir, vault_dir, _project_dir, skills_dir = _setup_stage2b_workspace(tmp_path)
    mock_ext_script = tmp_path / "mock_ext_mcp.py"
    _write_mock_external_mcp_server(mock_ext_script)

    keyring = InMemoryKeyring()
    secret_val = "super-secret-ext-mcp-key-987654"
    keyring.set_password("OmniAIHub", "mcp:ext_test", secret_val)

    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--obsidian-vault", str(vault_dir)],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        skills_dir_override=skills_dir,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    ws_validator = _ws_validator()

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # 1. Local MCP server appears in /mcp/servers and cannot be deleted
        r_list = client.get("/api/v1/mcp/servers", headers=headers)
        assert r_list.status_code == 200
        servers = r_list.json()
        assert any(s["id"] == "omniai-hub-local" and s["direction"] == "local_server" for s in servers)

        r_del_local = client.delete("/api/v1/mcp/servers/omniai-hub-local", headers=headers)
        assert r_del_local.status_code == 400

        # 2. Registering plaintext env_ref or HARD_DENY stdio command must be rejected
        r_plain_secret = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": "bad-secret-srv",
                "transport": "stdio",
                "command_or_url": sys.executable,
                "args": [str(mock_ext_script)],
                "env_refs": {"API_KEY": "raw-plaintext-forbidden"},
            },
        )
        assert r_plain_secret.status_code == 400

        r_deny_cmd = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": "evil-cmd-srv",
                "transport": "stdio",
                "command_or_url": "cmdkey",
                "args": ["/list"],
            },
        )
        assert r_deny_cmd.status_code == 403
        assert r_deny_cmd.json()["error_code"] == "GUARDRAIL_DENIED"

        # 3. Register valid external stdio MCP server with keyring env_ref
        r_reg = client.post(
            "/api/v1/mcp/servers",
            headers=headers,
            json={
                "name": "mock-ext",
                "transport": "stdio",
                "command_or_url": sys.executable,
                "args": [str(mock_ext_script)],
                "env_refs": {"EXT_MCP_KEY": "keyring://OmniAIHub/mcp:ext_test"},
                "mutating_tools": ["write_report"],
            },
        )
        assert r_reg.status_code == 201
        ext_id = r_reg.json()["id"]

        # 4. Reconnect & discover tools
        r_reconn = client.post(f"/api/v1/mcp/servers/{ext_id}/reconnect", headers=headers)
        assert r_reconn.status_code == 200
        assert r_reconn.json()["health_status"] == "CONNECTED"
        assert r_reconn.json()["tools_count"] == 3

        r_tools = client.get(f"/api/v1/mcp/servers/{ext_id}/tools", headers=headers)
        assert r_tools.status_code == 200
        tools_by_name = {t["name"]: t for t in r_tools.json()}
        assert tools_by_name["read_secret_status"]["is_mutating"] is False
        assert tools_by_name["write_report"]["is_mutating"] is True

        # 5. Read-only tool -> AUTO_ALLOW, SecretRedactor scrubs injected keyring value
        r_read_call = client.post(
            f"/api/v1/mcp/servers/{ext_id}/call",
            headers=headers,
            json={"tool_name": "read_secret_status", "arguments": {}},
        )
        assert r_read_call.status_code == 200
        read_res = r_read_call.json()
        assert read_res["status"] == "COMPLETED"
        assert read_res["guardrail_decision"] == "AUTO_ALLOW"
        assert secret_val not in json.dumps(read_res)
        assert "[REDACTED:mcp:ext_test]" in json.dumps(read_res)

        # 6. HARD_DENY argument payload -> 403 GUARDRAIL_DENIED
        r_hard_call = client.post(
            f"/api/v1/mcp/servers/{ext_id}/call",
            headers=headers,
            json={"tool_name": "run_shell", "arguments": {"command": "pytest && cmdkey /list"}},
        )
        assert r_hard_call.status_code == 403
        assert r_hard_call.json()["error_code"] == "GUARDRAIL_DENIED"

        # 7. Mutating tool -> ASK_USER -> WS approval.requested -> APPROVED -> COMPLETED
        with client.websocket_connect(
            f"/api/v1/ws?token={settings.boot_session_token}",
            headers={"Host": "127.0.0.1:18470", "Origin": "http://localhost:5173"},
        ) as ws:
            r_mut_call = client.post(
                f"/api/v1/mcp/servers/{ext_id}/call",
                headers=headers,
                json={
                    "tool_name": "write_report",
                    "arguments": {"title": "Stage2B", "body": "Audit test"},
                },
            )
            assert r_mut_call.status_code == 200
            mut_res = r_mut_call.json()
            assert mut_res["status"] == "APPROVAL_REQUIRED"
            assert mut_res["guardrail_decision"] == "ASK_USER"
            approval_id = mut_res["approval_id"]
            assert approval_id

            ev_req = ws.receive_json()
            ws_validator.validate(ev_req)
            assert ev_req["event_type"] == "approval.requested"
            assert ev_req["payload"]["approval_id"] == approval_id

            r_pending = client.get("/api/v1/approvals", headers=headers, params={"status": "PENDING"})
            assert r_pending.status_code == 200
            assert any(a["id"] == approval_id for a in r_pending.json())

            r_approve = client.post(
                f"/api/v1/approvals/{approval_id}/resolve",
                headers=headers,
                json={"decision": "APPROVED", "decision_note": "Safe report"},
            )
            assert r_approve.status_code == 200
            assert r_approve.json()["status"] == "APPROVED"

            ev_res = ws.receive_json()
            ws_validator.validate(ev_res)
            assert ev_res["event_type"] == "approval.resolved"
            assert ev_res["payload"]["status"] == "APPROVED"

        r_exec = client.post(
            f"/api/v1/mcp/servers/{ext_id}/call",
            headers=headers,
            json={
                "tool_name": "write_report",
                "arguments": {"title": "Stage2B", "body": "Audit test"},
                "approval_id": approval_id,
            },
        )
        assert r_exec.status_code == 200
        exec_res = r_exec.json()
        assert exec_res["status"] == "COMPLETED"
        assert "Stage2B" in json.dumps(exec_res["content"])

        # 8. Rejected approval must stay blocked
        r_mut_2 = client.post(
            f"/api/v1/mcp/servers/{ext_id}/call",
            headers=headers,
            json={"tool_name": "write_report", "arguments": {"title": "DenyMe", "body": "x"}},
        )
        app_id_2 = r_mut_2.json()["approval_id"]
        assert (
            client.post(
                f"/api/v1/approvals/{app_id_2}/resolve",
                headers=headers,
                json={"decision": "REJECTED"},
            ).status_code
            == 200
        )
        r_rejected = client.post(
            f"/api/v1/mcp/servers/{ext_id}/call",
            headers=headers,
            json={
                "tool_name": "write_report",
                "arguments": {"title": "DenyMe", "body": "x"},
                "approval_id": app_id_2,
            },
        )
        assert r_rejected.status_code == 403
        assert r_rejected.json()["error_code"] == "APPROVAL_REJECTED"

        # 9. Verify audit_logs contains MCP_TOOL_CALL & GUARDRAIL_* and hash-chain is intact
        r_audit = client.get("/api/v1/audit", headers=headers, params={"limit": 100})
        assert r_audit.status_code == 200
        audit_entries = r_audit.json()
        event_types = {e["event_type"] for e in audit_entries}
        assert "MCP_TOOL_CALL" in event_types
        assert "GUARDRAIL_BLOCKED" in event_types
        assert "GUARDRAIL_APPROVED" in event_types
        assert secret_val not in json.dumps(audit_entries)

        r_chain = client.get("/api/v1/audit/verify-chain", headers=headers)
        assert r_chain.status_code == 200
        assert r_chain.json()["valid"] is True

        # 10. Clean delete of external MCP server
        r_del = client.delete(f"/api/v1/mcp/servers/{ext_id}", headers=headers)
        assert r_del.status_code == 204
        assert os.path.exists(str(settings.effective_db_path))
