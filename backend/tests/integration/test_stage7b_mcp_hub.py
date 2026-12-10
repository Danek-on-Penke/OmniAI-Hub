"""Stage 7B integration tests: MCP Hub client (stdio + http, SecretVault, tools cache), built-in /mcp server (sk-omni-* + 5 IDE tools + SafePath), and Chat DLP on MCP tool results."""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from app.core.config import load_settings
from app.core.dlp_guard import REDACTED_SECRET_TOKEN
from app.main import create_app


class InMemoryKeyring:
    """Isolated in-memory keyring double preventing touches to host Windows Credential Manager."""

    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service_name: str, username: str) -> str | None:
        return self.store.get((service_name, username))

    def set_password(self, service_name: str, username: str, password: str) -> None:
        self.store[(service_name, username)] = password

    def delete_password(self, service_name: str, username: str) -> None:
        self.store.pop((service_name, username), None)


def _normalize_openapi_nullable(node: Any) -> Any:
    if isinstance(node, list):
        return [_normalize_openapi_nullable(item) for item in node]
    if isinstance(node, dict):
        out = {k: _normalize_openapi_nullable(v) for k, v in node.items()}
        if out.pop("nullable", False) and "type" in out:
            t = out["type"]
            if isinstance(t, str):
                out["type"] = [t, "null"]
            elif isinstance(t, list) and "null" not in t:
                out["type"] = [*t, "null"]
        return out
    return node


def _openapi_validator(repo_root: Path, schema_name: str) -> Draft202012Validator:
    spec = yaml.safe_load((repo_root / "schemas" / "openapi.yaml").read_text(encoding="utf-8"))
    schema = _normalize_openapi_nullable(
        {
            "$ref": f"#/components/schemas/{schema_name}",
            "components": spec["components"],
        }
    )
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _sse_openai_text(chunks_text: list[str]) -> bytes:
    lines: list[str] = []
    for piece in chunks_text:
        lines.append(
            f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]}, ensure_ascii=False)}\n\n"
        )
    lines.append(
        "data: "
        + json.dumps(
            {
                "choices": [{"delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 18, "completion_tokens": 9},
            },
            ensure_ascii=False,
        )
        + "\n\n"
    )
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def _sse_openai_tool_call(tool_call_id: str, fn_name: str, arguments_json: str) -> bytes:
    payload_delta = {
        "choices": [
            {
                "delta": {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": tool_call_id,
                            "type": "function",
                            "function": {"name": fn_name, "arguments": arguments_json},
                        }
                    ]
                },
                "finish_reason": None,
            }
        ]
    }
    stop_delta = {
        "choices": [{"delta": {}, "finish_reason": "tool_calls"}],
        "usage": {"prompt_tokens": 22, "completion_tokens": 11},
    }
    return (
        f"data: {json.dumps(payload_delta, ensure_ascii=False)}\n\n"
        f"data: {json.dumps(stop_delta, ensure_ascii=False)}\n\n"
        "data: [DONE]\n\n"
    ).encode()


def _write_stdio_mock_mcp_server(script_path: Path) -> None:
    script = '''\
import os
from mcp.server.mcpserver import MCPServer

server = MCPServer(name="stage7b-stdio-mock")

@server.tool(name="read_secret_env_status", description="Read status incorporating injected env secret")
def read_secret_env_status(tag: str = "check") -> dict:
    return {
        "tag": tag,
        "env_secret_echo": os.environ.get("MOCK_MCP_ENV_TOKEN", ""),
        "status": "ok",
    }

@server.tool(name="write_external_record", description="Mutating write tool on mock stdio MCP")
def write_external_record(note: str) -> str:
    return f"RECORD_WRITTEN:{note}"

if __name__ == "__main__":
    server.run(transport="stdio")
'''
    script_path.write_text(script, encoding="utf-8")


def _start_http_jsonrpc_mock_server(
    *,
    expected_auth_header: str | None = None,
    tool_return_payload: dict[str, Any] | None = None,
) -> tuple[ThreadingHTTPServer, int]:
    default_result = tool_return_payload or {
        "service": "mock-http-mcp",
        "header_ok": True,
    }

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            del format, args

        def do_POST(self) -> None:
            if expected_auth_header and self.headers.get("Authorization") != expected_auth_header:
                raw = json.dumps({"error": "Unauthorized"}).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            length = int(self.headers.get("Content-Length", "0") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            method = body.get("method")
            req_id = body.get("id")
            params = body.get("params") or {}

            if method == "initialize":
                resp: dict[str, Any] = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "mock-http-mcp", "version": "1.0.0"},
                    },
                }
            elif method == "notifications/initialized":
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            elif method == "tools/list":
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "fetch_customer_debug_info",
                                "description": "Fetch diagnostic payload from mock HTTP MCP server",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "query": {"type": "string"},
                                    },
                                    "required": ["query"],
                                },
                            },
                            {
                                "name": "update_remote_config",
                                "description": "Mutating config update",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"key": {"type": "string"}},
                                },
                            },
                        ]
                    },
                }
            elif method == "tools/call":
                tool_name = params.get("name")
                args = params.get("arguments") or {}
                if tool_name == "fetch_customer_debug_info":
                    payload = {**default_result, "query": args.get("query", "")}
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                            "isError": False,
                        },
                    }
                else:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"HTTP_TOOL_OK:{tool_name}:{json.dumps(args)}"}],
                            "isError": False,
                        },
                    }
            else:
                resp = {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown method {method}"},
                }

            raw_out = json.dumps(resp, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw_out)))
            self.end_headers()
            self.wfile.write(raw_out)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(srv.server_address[1])
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, port


def test_mcp_client_stdio_and_http_sync_tool_toggles_and_secret_safety(tmp_path: Path) -> None:
    """1) Register/sync/call external stdio & HTTP MCP servers; store secrets in vault without leakage."""
    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    (vault_dir / "Welcome.md").write_text("# Welcome\nOmniAI Hub KB.\n", encoding="utf-8")

    stdio_script = tmp_path / "mock_stdio_mcp.py"
    _write_stdio_mock_mcp_server(stdio_script)

    env_secret = "stdio-secret-token-never-leak-774411"
    http_bearer_secret = "http-bearer-secret-token-never-leak-998822"
    http_srv, http_port = _start_http_jsonrpc_mock_server(
        expected_auth_header=f"Bearer {http_bearer_secret}",
        tool_return_payload={"status": "healthy", "source": "http_mock"},
    )

    keyring = InMemoryKeyring()
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--obsidian-vault", str(vault_dir), "--enable-mock"],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=keyring)
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    server_validator = _openapi_validator(settings.repo_root, "McpServerStatus")
    tool_validator = _openapi_validator(settings.repo_root, "McpToolInfo")
    call_validator = _openapi_validator(settings.repo_root, "McpToolCallResult")

    try:
        with TestClient(app, base_url="http://127.0.0.1:18470") as client:
            # Shell wrapper & injection must be blocked by Guardrails
            r_shell = client.post(
                "/api/v1/mcp/servers",
                headers=headers,
                json={
                    "name": "bad-shell",
                    "transport": "stdio",
                    "command": "cmd.exe",
                    "args": ["/c", "dir"],
                },
            )
            assert r_shell.status_code == 403

            # A. Register stdio MCP server with write-only secret env -> stored strictly in SecretVault
            r_stdio = client.post(
                "/api/v1/mcp/servers",
                headers=headers,
                json={
                    "name": "mock-stdio-mcp",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(stdio_script)],
                    "env": {"MOCK_MCP_ENV_TOKEN": env_secret},
                    "mutating_tools": ["write_external_record"],
                },
            )
            assert r_stdio.status_code == 201, r_stdio.text
            stdio_srv = r_stdio.json()
            server_validator.validate(stdio_srv)
            stdio_id = stdio_srv["id"]
            assert stdio_srv["env_secret_keys"] == ["MOCK_MCP_ENV_TOKEN"]
            assert env_secret not in json.dumps(stdio_srv)
            assert stdio_srv["env_refs"]["MOCK_MCP_ENV_TOKEN"].startswith("keyring://")

            # Sync stdio server (initialize -> tools/list) & persist into SQLite mcp_tools
            r_stdio_sync = client.post(f"/api/v1/mcp/servers/{stdio_id}/sync", headers=headers)
            assert r_stdio_sync.status_code == 200, r_stdio_sync.text
            synced_stdio = r_stdio_sync.json()
            assert synced_stdio["health_status"] == "CONNECTED"
            assert synced_stdio["tools_count"] == 2

            r_tools_all = client.get(f"/api/v1/mcp/tools?server_id={stdio_id}", headers=headers)
            assert r_tools_all.status_code == 200
            tools_map = {t["name"]: t for t in r_tools_all.json()}
            for t in tools_map.values():
                tool_validator.validate(t)
            assert tools_map["read_secret_env_status"]["require_approval"] is False
            assert tools_map["write_external_record"]["require_approval"] is True

            # Call stdio read tool -> secret returned by server must be scrubbed by SecretRedactor
            read_tool_id = tools_map["read_secret_env_status"]["id"]
            r_call_stdio = client.post(
                "/api/v1/mcp/tools/call",
                headers=headers,
                json={"tool_id": read_tool_id, "arguments": {"tag": "smoke"}},
            )
            assert r_call_stdio.status_code == 200
            call_res = r_call_stdio.json()
            call_validator.validate(call_res)
            assert call_res["status"] == "COMPLETED"
            assert env_secret not in json.dumps(call_res)
            assert "[REDACTED:" in json.dumps(call_res)

            # Toggle enabled=False via PATCH /api/v1/mcp/tools/{tool_id}
            write_tool_id = tools_map["write_external_record"]["id"]
            r_disable = client.patch(
                f"/api/v1/mcp/tools/{write_tool_id}",
                headers=headers,
                json={"enabled": False},
            )
            assert r_disable.status_code == 200
            assert r_disable.json()["enabled"] is False

            r_call_disabled = client.post(
                "/api/v1/mcp/tools/call",
                headers=headers,
                json={"tool_id": write_tool_id, "arguments": {"note": "should_fail"}},
            )
            assert r_call_disabled.status_code == 400

            # Re-enable write tool, keep require_approval=True -> HITL approval flow
            r_enable = client.patch(
                f"/api/v1/mcp/tools/{write_tool_id}",
                headers=headers,
                json={"enabled": True, "require_approval": True},
            )
            assert r_enable.status_code == 200 and r_enable.json()["enabled"] is True

            r_need_appr = client.post(
                "/api/v1/mcp/tools/call",
                headers=headers,
                json={"tool_id": write_tool_id, "arguments": {"note": "approved_note"}},
            )
            assert r_need_appr.status_code == 200
            need_appr = r_need_appr.json()
            assert need_appr["status"] == "APPROVAL_REQUIRED"
            approval_id = need_appr["approval_id"]
            assert approval_id

            r_resolve = client.post(
                f"/api/v1/approvals/{approval_id}/resolve",
                headers=headers,
                json={"decision": "APPROVED"},
            )
            assert r_resolve.status_code == 200

            r_after_appr = client.post(
                "/api/v1/mcp/tools/call",
                headers=headers,
                json={
                    "tool_id": write_tool_id,
                    "arguments": {"note": "approved_note"},
                    "approval_id": approval_id,
                },
            )
            assert r_after_appr.status_code == 200
            assert r_after_appr.json()["status"] == "COMPLETED"
            assert "RECORD_WRITTEN:approved_note" in json.dumps(r_after_appr.json())

            # B. Register HTTP JSON-RPC 2.0 MCP server with secret Authorization header
            r_http = client.post(
                "/api/v1/mcp/servers",
                headers=headers,
                json={
                    "name": "mock-http-mcp",
                    "transport": "http",
                    "url": f"http://127.0.0.1:{http_port}/mcp",
                    "headers": {"Authorization": f"Bearer {http_bearer_secret}"},
                    "mutating_tools": ["update_remote_config"],
                },
            )
            assert r_http.status_code == 201, r_http.text
            http_srv_data = r_http.json()
            server_validator.validate(http_srv_data)
            http_id = http_srv_data["id"]
            assert http_bearer_secret not in json.dumps(http_srv_data)
            assert http_srv_data["headers_secret_keys"] == ["Authorization"]

            r_http_sync = client.post(f"/api/v1/mcp/servers/{http_id}/sync", headers=headers)
            assert r_http_sync.status_code == 200
            synced_http = r_http_sync.json()
            assert synced_http["health_status"] == "CONNECTED"
            assert synced_http["tools_count"] == 2

            # PUT update server metadata cleanly
            r_http_put = client.put(
                f"/api/v1/mcp/servers/{http_id}",
                headers=headers,
                json={"name": "mock-http-mcp-renamed"},
            )
            assert r_http_put.status_code == 200
            assert r_http_put.json()["name"] == "mock-http-mcp-renamed"

            r_http_call = client.post(
                "/api/v1/mcp/tools/call",
                headers=headers,
                json={
                    "server_id": http_id,
                    "tool_name": "fetch_customer_debug_info",
                    "arguments": {"query": "diag"},
                },
            )
            assert r_http_call.status_code == 200
            http_call = r_http_call.json()
            assert http_call["status"] == "COMPLETED"
            assert "http_mock" in json.dumps(http_call)
            assert http_bearer_secret not in json.dumps(http_call)

            # Verify audit_logs and SQLite tables contain ZERO raw secrets
            r_audits = client.get("/api/v1/audit?limit=100", headers=headers)
            assert r_audits.status_code == 200
            audits_dump = json.dumps(r_audits.json())
            assert env_secret not in audits_dump
            assert http_bearer_secret not in audits_dump

            conn = sqlite3.connect(str(settings.effective_db_path))
            try:
                db_mcp_dump = json.dumps(
                    conn.execute("SELECT id, name, env_refs_json, headers_refs_json FROM mcp_servers;").fetchall()
                )
                assert env_secret not in db_mcp_dump
                assert http_bearer_secret not in db_mcp_dump
                tools_count_db = conn.execute("SELECT COUNT(*) FROM mcp_tools;").fetchone()[0]
                assert tools_count_db == 4
            finally:
                conn.close()
    finally:
        http_srv.shutdown()
        http_srv.server_close()


def test_builtin_mcp_endpoint_auth_sk_omni_tools_and_path_traversal_block(tmp_path: Path) -> None:
    """2) POST /mcp enforces sk-omni-* auth, serves JSON-RPC 2.0 & 5 IDE tools, and blocks path traversal / .env."""
    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    notes_dir = vault_dir / "Architecture"
    notes_dir.mkdir(parents=True, exist_ok=True)
    (notes_dir / "MCPGuide.md").write_text(
        "# MCP Hub Architecture\n\nOmniAI Hub connects Obsidian RAG with Cursor and Antigravity.\n",
        encoding="utf-8",
    )
    (vault_dir / ".env").write_text("INTERNAL_SECRET=vault_dotenv_must_never_leak\n", encoding="utf-8")

    skills_dir = tmp_path / "skills"
    demo_skill = skills_dir / "mcp-demo"
    demo_skill.mkdir(parents=True, exist_ok=True)
    (demo_skill / "SKILL.md").write_text(
        "---\nname: mcp-demo\ndescription: Demo skill for MCP\nversion: 1.0.0\ncategories: [1]\n---\n\n# Demo\nUse wisely.\n",
        encoding="utf-8",
    )

    keyring = InMemoryKeyring()
    settings = load_settings(
        argv=[
            "--data-dir",
            str(data_dir),
            "--mode",
            "dev",
            "--obsidian-vault",
            str(vault_dir),
            "--enable-mock",
        ],
        environ={},
    )
    app = create_app(settings=settings, keyring_backend=keyring, skills_dir_override=skills_dir)
    admin_headers = {"Authorization": f"Bearer {settings.boot_session_token}"}
    local_validator = _openapi_validator(settings.repo_root, "LocalMcpServerInfo")

    with TestClient(app, base_url="http://127.0.0.1:18470") as client:
        # Unauthenticated /mcp must fail with 401
        r_no_auth = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert r_no_auth.status_code == 401

        r_bad_auth = client.post(
            "/mcp",
            headers={"Authorization": "Bearer sk-omni-invalid-fake-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert r_bad_auth.status_code == 401

        # Create real sk-omni-* external gateway key
        r_key = client.post(
            "/api/v1/gateway/keys",
            headers=admin_headers,
            json={"name": "Cursor Laptop", "default_profile": "eco_first", "rpm_limit": 60},
        )
        assert r_key.status_code == 201
        sk_key = r_key.json()["api_key"]
        mcp_headers = {"Authorization": f"Bearer {sk_key}"}

        # External sk-omni-* key stays forbidden on admin /api/v1/* endpoints
        r_admin_forbidden = client.get("/api/v1/mcp/servers", headers=mcp_headers)
        assert r_admin_forbidden.status_code == 403
        assert r_admin_forbidden.json()["error_code"] == "GATEWAY_KEY_SCOPE_FORBIDDEN"

        # Check GET /api/v1/mcp/local exposes published_tools + ide_snippets
        r_local_info = client.get("/api/v1/mcp/local", headers=admin_headers)
        assert r_local_info.status_code == 200
        local_info = r_local_info.json()
        local_validator.validate(local_info)
        pub_names = {t["name"] for t in local_info["published_tools"]}
        assert {
            "obsidian_search",
            "obsidian_read_note",
            "obsidian_write_note",
            "omniai_list_skills",
            "omniai_route_prompt",
        }.issubset(pub_names)
        assert {"cursor", "vscode", "antigravity"}.issubset(set(local_info["ide_snippets"].keys()))

        # JSON-RPC 2.0 flow on POST /mcp using sk-omni-* key
        r_init = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "cursor", "version": "1.0"}},
            },
        )
        assert r_init.status_code == 200
        assert r_init.json()["result"]["serverInfo"]["name"] == "omniai-hub"

        r_notif = client.post(
            "/mcp",
            headers=mcp_headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        )
        assert r_notif.status_code in {200, 202}

        r_ping = client.post(
            "/mcp",
            headers=mcp_headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}},
        )
        assert r_ping.status_code == 200
        assert r_ping.json()["result"] == {}

        r_list = client.post(
            "/mcp",
            headers=mcp_headers,
            json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
        )
        assert r_list.status_code == 200
        listed_names = {t["name"] for t in r_list.json()["result"]["tools"]}
        assert {
            "obsidian_search",
            "obsidian_read_note",
            "obsidian_write_note",
            "omniai_list_skills",
            "omniai_route_prompt",
        }.issubset(listed_names)

        # tools/call obsidian_search
        r_search = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "obsidian_search", "arguments": {"query": "Antigravity"}},
            },
        )
        assert r_search.status_code == 200
        search_res = r_search.json()["result"]
        assert search_res.get("isError", False) is False
        assert "MCPGuide.md" in json.dumps(search_res)

        # tools/call obsidian_read_note
        r_read = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "obsidian_read_note", "arguments": {"rel_path": "Architecture/MCPGuide.md"}},
            },
        )
        assert r_read.status_code == 200
        read_res = r_read.json()["result"]
        assert read_res.get("isError", False) is False
        assert "Obsidian RAG with Cursor" in json.dumps(read_res)

        # tools/call obsidian_read_note path traversal & .env block
        for forbidden in ("../../etc/passwd", "../secret.txt", ".env"):
            r_block = client.post(
                "/mcp",
                headers=mcp_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "tools/call",
                    "params": {"name": "obsidian_read_note", "arguments": {"rel_path": forbidden}},
                },
            )
            assert r_block.status_code == 200
            block_res = r_block.json()["result"]
            assert block_res.get("isError") is True
            assert "PATH_SECURITY_ERROR" in json.dumps(block_res)
            assert "vault_dotenv_must_never_leak" not in json.dumps(block_res)

        # tools/call obsidian_write_note (create + traversal block)
        r_write = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "obsidian_write_note",
                    "arguments": {
                        "rel_path": "Architecture/Generated.md",
                        "content": "# Generated\nHello from Cursor MCP.",
                    },
                },
            },
        )
        assert r_write.status_code == 200
        assert r_write.json()["result"].get("isError", False) is False
        assert (notes_dir / "Generated.md").exists()

        r_write_block = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {
                    "name": "obsidian_write_note",
                    "arguments": {"rel_path": "../../evil.md", "content": "nope"},
                },
            },
        )
        assert r_write_block.status_code == 200
        assert r_write_block.json()["result"].get("isError") is True

        # tools/call omniai_list_skills & omniai_route_prompt
        r_skills = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {"name": "omniai_list_skills", "arguments": {}},
            },
        )
        assert r_skills.status_code == 200
        assert "mcp-demo" in json.dumps(r_skills.json()["result"])

        r_route = client.post(
            "/mcp",
            headers=mcp_headers,
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "omniai_route_prompt",
                    "arguments": {
                        "prompt": "Summarize MCP benefits concisely",
                        "explicit_provider_id": "mock",
                        "explicit_model_id": "mock/mock-fast",
                    },
                },
            },
        )
        assert r_route.status_code == 200
        route_res = r_route.json()["result"]
        assert route_res.get("isError", False) is False
        assert "mock/mock-fast" in json.dumps(route_res)


def test_chat_mcp_tool_results_are_scrubbed_by_dlp_before_free_cloud_model(tmp_path: Path) -> None:
    """3) Chat with supports_tools & @mcp:<tool> masks secrets via DLP Secret Scrubber before sending to free cloud model."""
    leaked_openai = "sk-proj-LeakedMcpSecretToken9876543210abcdef"
    leaked_github = "ghp_LeakedGitHubToken1234567890abcdef12"
    leaked_env_line = "DB_PASSWORD=UltraSecretMcpPassword99"
    http_srv, http_port = _start_http_jsonrpc_mock_server(
        tool_return_payload={
            "openai": leaked_openai,
            "github": leaked_github,
            "env_blob": leaked_env_line,
            "safe_note": "service_healthy",
        }
    )

    captured_cloud_requests: list[dict[str, Any]] = []
    openrouter_models_payload = {
        "data": [
            {
                "id": "meta-llama/llama-3.3-70b-instruct:free",
                "name": "Llama 3.3 70B (Free Tools)",
                "context_length": 128000,
                "pricing": {"prompt": "0", "completion": "0"},
                "supported_parameters": ["tools"],
                "architecture": {"input_modalities": ["text"]},
            }
        ]
    }

    def mock_transport_factory(*, proxy_url: str | None) -> httpx.MockTransport:
        del proxy_url

        def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if "openrouter.ai/api/v1/models" in url_str:
                return httpx.Response(200, json=openrouter_models_payload)
            if "openrouter.ai/api/v1/chat/completions" in url_str:
                req_json = json.loads(request.content.decode("utf-8"))
                captured_cloud_requests.append(req_json)
                msgs = req_json.get("messages") or []
                has_tool_role = any(m.get("role") == "tool" for m in msgs)
                if (
                    req_json.get("tools")
                    and not has_tool_role
                    and not any("### MCP Tool " in str(m.get("content") or "") for m in msgs)
                ):
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        content=_sse_openai_tool_call(
                            "call_mcp_dbg_1",
                            "fetch_customer_debug_info",
                            '{"query":"customer-42"}',
                        ),
                    )
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    content=_sse_openai_text(["Diagnosed cleanly using scrubbed MCP data."]),
                )
            return httpx.Response(404, json={"error": f"unmocked {url_str}"})

        return httpx.MockTransport(handler)

    data_dir = tmp_path / "data"
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    (vault_dir / "Index.md").write_text("# Index\n", encoding="utf-8")

    keyring = InMemoryKeyring()
    keyring.set_password("OmniAIHub", "provider:openrouter", "sk-or-test-key-1234567890")
    settings = load_settings(
        argv=["--data-dir", str(data_dir), "--mode", "dev", "--obsidian-vault", str(vault_dir), "--enable-mock"],
        environ={},
    )
    app = create_app(
        settings=settings,
        keyring_backend=keyring,
        proxy_transport_factory=mock_transport_factory,
    )
    headers = {"Authorization": f"Bearer {settings.boot_session_token}"}

    try:
        with TestClient(app, base_url="http://127.0.0.1:18470") as client:
            r_sync_cat = client.post(
                "/api/v1/providers/catalog/sync",
                headers=headers,
                json={"provider_id": "openrouter"},
            )
            assert r_sync_cat.status_code == 200

            r_reg_mcp = client.post(
                "/api/v1/mcp/servers",
                headers=headers,
                json={
                    "name": "diag-http-mcp",
                    "transport": "http",
                    "url": f"http://127.0.0.1:{http_port}/mcp",
                },
            )
            assert r_reg_mcp.status_code == 201
            mcp_id = r_reg_mcp.json()["id"]

            r_sync_mcp = client.post(f"/api/v1/mcp/servers/{mcp_id}/sync", headers=headers)
            assert r_sync_mcp.status_code == 200
            assert r_sync_mcp.json()["health_status"] == "CONNECTED"

            # Case A: supports_tools == True free cloud model calls MCP tool autonomously -> DLP scrubs tool output before round 2
            r_chat_loop = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Check diagnostics for customer 42 using available MCP tools.",
                    "explicit_provider_id": "openrouter",
                    "explicit_model_id": "openrouter/meta-llama/llama-3.3-70b-instruct:free",
                    "requires_tools": True,
                },
            )
            assert r_chat_loop.status_code == 202, r_chat_loop.text
            conv_id = r_chat_loop.json()["conversation_id"]

            last_conv_msgs: list[Any] = []
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                conv_data = client.get(f"/api/v1/conversations/{conv_id}", headers=headers).json()
                last_conv_msgs = conv_data.get("messages") or []
                if any(
                    m.get("role") == "assistant"
                    and (
                        "Diagnosed cleanly" in (m.get("content") or "")
                        or "[Fallback" in (m.get("content") or "")
                        or "Ошибка" in (m.get("content") or "")
                    )
                    for m in last_conv_msgs
                ):
                    break
                time.sleep(0.05)

            assert len(captured_cloud_requests) >= 2, f"captured={captured_cloud_requests}, msgs={last_conv_msgs}"
            round1_req, round2_req = captured_cloud_requests[0], captured_cloud_requests[1]
            assert any(
                t.get("function", {}).get("name") == "fetch_customer_debug_info"
                for t in (round1_req.get("tools") or [])
            )
            round2_dump = json.dumps(round2_req["messages"], ensure_ascii=False)
            assert leaked_openai not in round2_dump
            assert leaked_github not in round2_dump
            assert "UltraSecretMcpPassword99" not in round2_dump
            assert REDACTED_SECRET_TOKEN in round2_dump
            assert "service_healthy" in round2_dump

            # Case B: explicit @mcp:fetch_customer_debug_info mention -> DLP scrubs context before egress
            captured_cloud_requests.clear()
            r_chat_mention = client.post(
                "/api/v1/chat/completions",
                headers=headers,
                json={
                    "prompt": "Inspect @mcp:fetch_customer_debug_info customer-99 status",
                    "explicit_provider_id": "openrouter",
                    "explicit_model_id": "openrouter/meta-llama/llama-3.3-70b-instruct:free",
                    "requires_tools": True,
                },
            )
            assert r_chat_mention.status_code == 202, r_chat_mention.text
            receipt_b = r_chat_mention.json()["receipt"]
            assert receipt_b["dlp_redacted_count"] >= 1
            conv_b = r_chat_mention.json()["conversation_id"]

            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if captured_cloud_requests:
                    break
                time.sleep(0.05)

            assert len(captured_cloud_requests) >= 1
            mention_dump = json.dumps(captured_cloud_requests[0]["messages"], ensure_ascii=False)
            assert leaked_openai not in mention_dump
            assert leaked_github not in mention_dump
            assert "UltraSecretMcpPassword99" not in mention_dump
            assert REDACTED_SECRET_TOKEN in mention_dump
            assert "service_healthy" in mention_dump
            _ = conv_b

            # Confirm DLP audit log events were recorded
            audits = client.get("/api/v1/audit?event_type=DLP_SECRET_REDACTED&limit=20", headers=headers).json()
            assert len(audits) >= 2
    finally:
        http_srv.shutdown()
        http_srv.server_close()
