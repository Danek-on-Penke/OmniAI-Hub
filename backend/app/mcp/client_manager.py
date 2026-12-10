"""Managed MCP Client with Windows UTF-8 stdio/HTTP isolation, persistent tool catalog, Guardrails, HITL Approvals, and Audit."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx2
from mcp.client.sse import sse_client
from mcp.client.stdio import get_default_environment, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver import MCPServer

from app.core.approvals import ApprovalService
from app.core.config import AppSettings
from app.core.database import AuditLogger, DatabaseManager
from app.core.guardrails import GuardrailsEngine
from app.core.models import (
    ApprovalStatus,
    ApprovalType,
    AuditSeverity,
    GuardrailDecision,
    McpDirection,
    McpHealthStatus,
    McpServerCreateRequest,
    McpServerStatus,
    McpServerUpdateRequest,
    McpToolCallRequest,
    McpToolCallResult,
    McpToolInfo,
    McpToolPatchRequest,
    McpTransport,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SecretVault
from app.mcp.models import DEFAULT_MCP_TOOL_TIMEOUT_SECONDS, MAX_MCP_TOOL_RESPONSE_BYTES
from mcp import ClientSession, StdioServerParameters

logger = logging.getLogger("omniai.mcp.client")

LOCAL_SERVER_ID = "omniai-hub-local"

_FORBIDDEN_STDIO_SHELLS = frozenset(
    {
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "sh",
        "bash",
        "zsh",
        "fish",
        "wsl",
        "wsl.exe",
    }
)
_SHELL_INJECTION_TOKENS = (";", "&&", "||", "|", "`", "$(", "\n", "\r", ">", "<")


class GuardrailBlockedError(PermissionError):
    """Raised when Guardrails HARD_DENY or rejected HITL approval blocks execution."""

    def __init__(self, message: str, *, error_code: str = "GUARDRAIL_DENIED") -> None:
        super().__init__(message)
        self.error_code = error_code


class McpConflictError(ValueError):
    """Raised when registering an MCP server with a duplicate name."""


class McpServerNotFoundError(FileNotFoundError):
    """Raised when an MCP server ID does not exist."""


class McpToolNotFoundError(FileNotFoundError):
    """Raised when an MCP tool ID does not exist."""


class McpValidationError(ValueError):
    """Raised when an MCP server or tool operation violates configuration/safety rules."""


def _resolve_windows_command(command: str) -> str:
    cleaned = command.strip()
    if cleaned in {"python", "python3"}:
        return sys.executable
    if os.name == "nt":
        found = shutil.which(cleaned)
        if found:
            return found
    return cleaned


def _extract_tool_mutating_flag(tool: Any, mutating_tools: list[str], engine: GuardrailsEngine) -> bool:
    name = str(getattr(tool, "name", ""))
    if name.lower() in {m.strip().lower() for m in mutating_tools}:
        return True
    ann = getattr(tool, "annotations", None)
    if ann is not None:
        destructive = getattr(ann, "destructive_hint", getattr(ann, "destructiveHint", None))
        read_only = getattr(ann, "read_only_hint", getattr(ann, "readOnlyHint", None))
        if destructive is True or read_only is False:
            return True
    return engine.is_tool_name_mutating(name)


def _normalize_content_blocks(raw_content: Any) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if not raw_content:
        return blocks
    if isinstance(raw_content, str):
        return [{"type": "text", "text": raw_content}]
    for item in raw_content:
        if hasattr(item, "model_dump"):
            blocks.append(dict(item.model_dump(mode="json")))
        elif isinstance(item, dict):
            blocks.append(dict(item))
        else:
            blocks.append({"type": "text", "text": str(item)})
    return blocks


def _cap_content_blocks(
    blocks: list[dict[str, Any]],
    *,
    max_bytes: int = MAX_MCP_TOOL_RESPONSE_BYTES,
) -> list[dict[str, Any]]:
    serialized = json.dumps(blocks, ensure_ascii=False).encode("utf-8")
    if len(serialized) <= max_bytes:
        return blocks

    capped: list[dict[str, Any]] = []
    remaining = max(256, max_bytes - 128)
    for blk in blocks:
        encoded = json.dumps(blk, ensure_ascii=False).encode("utf-8")
        if len(encoded) <= remaining:
            capped.append(blk)
            remaining -= len(encoded)
            continue
        if blk.get("type") == "text" and isinstance(blk.get("text"), str) and remaining > 64:
            raw_text = blk["text"].encode("utf-8")[: remaining - 32].decode("utf-8", errors="ignore")
            capped.append({"type": "text", "text": f"{raw_text}... [TRUNCATED_BY_SIZE_LIMIT]"})
        else:
            capped.append({"type": "text", "text": "[TRUNCATED_BY_SIZE_LIMIT]"})
        break
    if not capped:
        capped.append({"type": "text", "text": "[TRUNCATED_BY_SIZE_LIMIT]"})
    return capped


def _sanitize_chat_function_name(raw_name: str, used: set[str], server_id: str) -> str:
    clean = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in raw_name.strip())
    if not clean:
        clean = "mcp_tool"
    if not clean[0].isalpha() and clean[0] != "_":
        clean = f"mcp_{clean}"
    candidate = clean[:64]
    if candidate not in used:
        used.add(candidate)
        return candidate
    prefixed = f"mcp_{server_id[:8]}_{clean}"[:64]
    idx = 2
    final = prefixed
    while final in used:
        suffix = f"_{idx}"
        final = f"{prefixed[: 64 - len(suffix)]}{suffix}"
        idx += 1
    used.add(final)
    return final


class McpClientManager:
    """Manages local & external MCP servers, SQLite tool catalog, Guardrails, HITL, and Audit Logs."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        settings: AppSettings,
        vault: SecretVault,
        redactor: SecretRedactor,
        audit: AuditLogger,
        guardrails: GuardrailsEngine,
        approvals: ApprovalService,
        local_mcp_server: MCPServer,
        connect_timeout_sec: float = 15.0,
        tool_call_timeout_sec: float = DEFAULT_MCP_TOOL_TIMEOUT_SECONDS,
        max_response_bytes: int = MAX_MCP_TOOL_RESPONSE_BYTES,
    ) -> None:
        self._db = db
        self._settings = settings
        self._vault = vault
        self._redactor = redactor
        self._audit = audit
        self._guardrails = guardrails
        self._approvals = approvals
        self._local_mcp_server = local_mcp_server
        self._connect_timeout_sec = connect_timeout_sec
        self._tool_call_timeout_sec = tool_call_timeout_sec
        self._max_response_bytes = max_response_bytes

        self._tools_cache: dict[str, list[McpToolInfo]] = {}
        self._last_errors: dict[str, str] = {}

    async def preload_secrets(self) -> None:
        """Load vault references for all registered MCP servers into SecretRedactor on boot."""
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT id, env_refs_json, headers_refs_json FROM mcp_servers;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        for row in rows:
            for col in ("env_refs_json", "headers_refs_json"):
                try:
                    refs = json.loads(str(row[col] or "{}"))
                except json.JSONDecodeError:
                    refs = {}
                if isinstance(refs, dict):
                    for _key, ref in refs.items():
                        if isinstance(ref, str) and ref.startswith("keyring://"):
                            with contextlib.suppress(Exception):
                                self._vault.get_secret(ref)

    async def ensure_local_server_registered(self) -> None:
        """Ensure the Hub's built-in local MCP server is seeded in mcp_servers."""
        now = utc_now_iso()
        endpoint = f"http://{self._settings.host}:{self._settings.port}/mcp"

        raw_tools = await self._local_mcp_server.list_tools()
        self._tools_cache[LOCAL_SERVER_ID] = [
            McpToolInfo(
                id=f"{LOCAL_SERVER_ID}:{t.name}",
                server_id=LOCAL_SERVER_ID,
                server_name=LOCAL_SERVER_ID,
                name=t.name,
                description=t.description or "",
                input_schema=dict(t.input_schema or {}),
                is_mutating=(t.name == "obsidian_write_note"),
                enabled=True,
                require_approval=False,
            )
            for t in raw_tools
        ]

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO mcp_servers (
                    id, name, direction, transport, command_or_url, args_json,
                    env_refs_json, headers_refs_json, mutating_tools_json,
                    enabled, health_status, last_connected_at, last_error, created_at, updated_at
                ) VALUES (?, ?, 'local_server', 'streamable_http', ?, '[]', '{}', '{}', '[]', 1, 'CONNECTED', ?, NULL, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    command_or_url = excluded.command_or_url,
                    health_status = 'CONNECTED',
                    last_connected_at = excluded.last_connected_at,
                    last_error = NULL,
                    updated_at = excluded.updated_at;
                """,
                (LOCAL_SERVER_ID, LOCAL_SERVER_ID, endpoint, now, now, now),
            )
            await conn.commit()
        finally:
            await conn.close()

    @staticmethod
    def _row_to_tool_info(row: Any, server_name: str | None = None) -> McpToolInfo:
        try:
            schema = json.loads(str(row["input_schema_json"] or "{}"))
        except json.JSONDecodeError:
            schema = {}
        row_cols = set(row.keys())
        return McpToolInfo(
            id=str(row["id"]),
            server_id=str(row["server_id"]),
            server_name=server_name or (str(row["server_name"]) if "server_name" in row_cols else None),
            name=str(row["tool_name"]),
            description=str(row["description"] or ""),
            input_schema=schema if isinstance(schema, dict) else {},
            is_mutating=bool(row["is_mutating"]),
            enabled=bool(row["enabled"]),
            require_approval=bool(row["require_approval"]),
            updated_at=row["updated_at"],
        )

    async def _load_server_tools_from_db(self, server_id: str, server_name: str) -> list[McpToolInfo]:
        if server_id == LOCAL_SERVER_ID:
            return list(self._tools_cache.get(LOCAL_SERVER_ID, []))
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT id, server_id, tool_name, description, input_schema_json,
                       enabled, require_approval, is_mutating, updated_at
                FROM mcp_tools
                WHERE server_id = ?
                ORDER BY tool_name ASC;
                """,
                (server_id,),
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        tools = [self._row_to_tool_info(r, server_name=server_name) for r in rows]
        self._tools_cache[server_id] = tools
        return tools

    def _row_to_status(
        self,
        row: Any,
        *,
        tools: list[McpToolInfo] | None = None,
    ) -> McpServerStatus:
        sid = str(row["id"])
        row_cols = set(row.keys())
        resolved_tools = tools if tools is not None else self._tools_cache.get(sid, [])
        env_refs = json.loads(str(row["env_refs_json"] or "{}"))
        headers_refs_raw = row["headers_refs_json"] if "headers_refs_json" in row_cols else "{}"
        headers_refs = json.loads(str(headers_refs_raw or "{}"))
        db_last_error = row["last_error"] if "last_error" in row_cols else None
        return McpServerStatus(
            id=sid,
            name=str(row["name"]),
            direction=McpDirection(str(row["direction"])),
            transport=McpTransport(str(row["transport"])),
            command_or_url=str(row["command_or_url"]),
            args=json.loads(str(row["args_json"] or "[]")),
            env_refs=env_refs if isinstance(env_refs, dict) else {},
            headers_refs=headers_refs if isinstance(headers_refs, dict) else {},
            env_secret_keys=sorted(env_refs.keys()) if isinstance(env_refs, dict) else [],
            headers_secret_keys=sorted(headers_refs.keys()) if isinstance(headers_refs, dict) else [],
            mutating_tools=json.loads(str(row["mutating_tools_json"] or "[]")),
            enabled=bool(row["enabled"]),
            health_status=McpHealthStatus(str(row["health_status"])),
            last_connected_at=row["last_connected_at"],
            tools_count=len(resolved_tools),
            last_error=self._last_errors.get(sid) or db_last_error,
            tools=list(resolved_tools),
        )

    async def _fetch_row(self, server_id: str) -> Any | None:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute("SELECT * FROM mcp_servers WHERE id = ?;", (server_id,))
            row = await cur.fetchone()
            await cur.close()
            return row
        finally:
            await conn.close()

    async def list_servers(self) -> list[McpServerStatus]:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT * FROM mcp_servers ORDER BY CASE WHEN direction = 'local_server' THEN 0 ELSE 1 END, created_at ASC;"
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()

        statuses: list[McpServerStatus] = []
        for r in rows:
            sid = str(r["id"])
            tools = await self._load_server_tools_from_db(sid, str(r["name"]))
            statuses.append(self._row_to_status(r, tools=tools))
        return statuses

    def _validate_keyring_refs(self, refs: dict[str, str], *, field_label: str) -> dict[str, str]:
        validated: dict[str, str] = {}
        for k, ref in refs.items():
            key = str(k).strip()
            val = str(ref).strip()
            if not key:
                raise McpValidationError(f"{field_label} cannot contain empty keys.")
            if not val.startswith("keyring://"):
                raise McpValidationError(
                    f"{field_label}[{key!r}] must be a keyring:// URI (never store raw secrets)."
                )
            self._vault.parse_ref(val)
            validated[key] = val
        return validated

    def _store_plaintext_secrets_in_vault(
        self,
        *,
        server_id: str,
        server_name: str,
        kind: str,
        raw_map: dict[str, str],
        target_refs: dict[str, str],
    ) -> dict[str, str]:
        updated = dict(target_refs)
        for k, raw_val in raw_map.items():
            key = str(k).strip()
            if not key:
                raise McpValidationError(f"Secret {kind} key cannot be empty.")
            if raw_val == "":
                continue
            if raw_val.startswith("keyring://"):
                self._vault.parse_ref(raw_val)
                updated[key] = raw_val
                continue
            account = f"mcp_{server_id}_{kind}_{key}"
            ref = self._vault.set_secret(self._vault.build_ref(account), raw_val)
            self._redactor.register_secret(raw_val, hint=f"mcp:{server_name}:{key}")
            updated[key] = ref
        return updated

    async def _validate_stdio_command(
        self,
        *,
        server_name: str,
        command: str,
        args: list[str],
    ) -> None:
        clean_cmd = command.strip()
        if not clean_cmd:
            raise McpValidationError("stdio command must not be empty.")
        if any(tok in clean_cmd for tok in _SHELL_INJECTION_TOKENS):
            raise GuardrailBlockedError(
                f"Shell metacharacters are forbidden in stdio command: {clean_cmd!r}"
            )
        exe_name = Path(clean_cmd).name.lower()
        if exe_name in _FORBIDDEN_STDIO_SHELLS:
            raise GuardrailBlockedError(
                f"Shell wrapper {exe_name!r} is forbidden for MCP stdio servers (shell=False strict argv required)."
            )
        for arg in args:
            if "\x00" in arg:
                raise McpValidationError("NUL byte in stdio args is forbidden.")

        cmd_line = " ".join([clean_cmd, *args])
        decision, reason = self._guardrails.evaluate_command(cmd_line)
        if decision == GuardrailDecision.HARD_DENY:
            await self._audit.log_event(
                event_type="GUARDRAIL_BLOCKED",
                actor="mcp_client_manager",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="mcp_server",
                target_id=server_name,
                payload={"reason": reason, "command": self._redactor.redact(cmd_line)},
            )
            raise GuardrailBlockedError(reason)

    async def register_server(self, body: McpServerCreateRequest) -> McpServerStatus:
        name = body.name.strip()
        if not name or name == LOCAL_SERVER_ID:
            raise McpValidationError(f"Invalid or reserved MCP server name: {body.name!r}")

        cmd_or_url = (body.command_or_url or body.command or body.url or "").strip()
        if not cmd_or_url:
            raise McpValidationError("command_or_url (or command/url) is required.")

        merged_env_refs = self._validate_keyring_refs(
            {**body.env_refs, **body.env_secret_refs},
            field_label="env_refs",
        )
        merged_headers_refs = self._validate_keyring_refs(
            {**body.headers_refs, **body.headers_secret_refs},
            field_label="headers_refs",
        )

        if body.transport == McpTransport.STDIO:
            await self._validate_stdio_command(
                server_name=name,
                command=cmd_or_url,
                args=list(body.args),
            )
        elif not cmd_or_url.startswith(("http://", "https://")):
            raise McpValidationError(f"HTTP MCP endpoint must start with http:// or https://: {cmd_or_url!r}")

        conn_check = await self._db.open_connection()
        try:
            dup_cur = await conn_check.execute("SELECT id FROM mcp_servers WHERE name = ?;", (name,))
            dup = await dup_cur.fetchone()
            await dup_cur.close()
            if dup is not None:
                raise McpConflictError(f"MCP server with name {name!r} already exists.")
        finally:
            await conn_check.close()

        server_id = uuid4().hex
        now = utc_now_iso()

        merged_env_refs = self._store_plaintext_secrets_in_vault(
            server_id=server_id,
            server_name=name,
            kind="env",
            raw_map=body.env,
            target_refs=merged_env_refs,
        )
        merged_headers_refs = self._store_plaintext_secrets_in_vault(
            server_id=server_id,
            server_name=name,
            kind="hdr",
            raw_map=body.headers,
            target_refs=merged_headers_refs,
        )

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO mcp_servers (
                    id, name, direction, transport, command_or_url, args_json,
                    env_refs_json, headers_refs_json, mutating_tools_json,
                    enabled, health_status, created_at, updated_at
                ) VALUES (?, ?, 'client', ?, ?, ?, ?, ?, ?, ?, 'DISCONNECTED', ?, ?);
                """,
                (
                    server_id,
                    name,
                    body.transport.value,
                    cmd_or_url,
                    json.dumps(body.args, ensure_ascii=False),
                    json.dumps(merged_env_refs, ensure_ascii=False),
                    json.dumps(merged_headers_refs, ensure_ascii=False),
                    json.dumps(body.mutating_tools, ensure_ascii=False),
                    1 if body.enabled else 0,
                    now,
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="MCP_SERVER_REGISTERED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="mcp_server",
            target_id=server_id,
            payload={
                "name": name,
                "transport": body.transport.value,
                "env_secret_keys": sorted(merged_env_refs.keys()),
                "headers_secret_keys": sorted(merged_headers_refs.keys()),
            },
        )

        row = await self._fetch_row(server_id)
        assert row is not None
        return self._row_to_status(row, tools=[])

    async def update_server(self, server_id: str, body: McpServerUpdateRequest) -> McpServerStatus:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            raise McpValidationError("Built-in local MCP server cannot be modified via client API.")

        name = body.name.strip() if body.name is not None else str(row["name"])
        if not name or name == LOCAL_SERVER_ID:
            raise McpValidationError(f"Invalid MCP server name: {name!r}")

        transport = body.transport or McpTransport(str(row["transport"]))
        raw_target = body.command_or_url or body.command or body.url
        cmd_or_url = raw_target.strip() if raw_target is not None else str(row["command_or_url"])
        if not cmd_or_url:
            raise McpValidationError("command_or_url must not be empty.")
        args = list(body.args) if body.args is not None else json.loads(str(row["args_json"] or "[]"))
        mutating_tools = (
            list(body.mutating_tools)
            if body.mutating_tools is not None
            else json.loads(str(row["mutating_tools_json"] or "[]"))
        )
        enabled = body.enabled if body.enabled is not None else bool(row["enabled"])

        if transport == McpTransport.STDIO:
            await self._validate_stdio_command(server_name=name, command=cmd_or_url, args=args)
        elif not cmd_or_url.startswith(("http://", "https://")):
            raise McpValidationError(f"HTTP MCP endpoint must start with http:// or https://: {cmd_or_url!r}")

        row_cols = set(row.keys())
        existing_env_refs = json.loads(str(row["env_refs_json"] or "{}"))
        existing_hdr_refs = json.loads(
            str((row["headers_refs_json"] if "headers_refs_json" in row_cols else "{}") or "{}")
        )

        if body.env_refs is not None or body.env_secret_refs is not None:
            env_refs = self._validate_keyring_refs(
                {**(body.env_refs or {}), **(body.env_secret_refs or {})},
                field_label="env_refs",
            )
        else:
            env_refs = dict(existing_env_refs)

        if body.env:
            env_refs = self._store_plaintext_secrets_in_vault(
                server_id=server_id,
                server_name=name,
                kind="env",
                raw_map=body.env,
                target_refs=env_refs,
            )

        if body.headers_refs is not None or body.headers_secret_refs is not None:
            headers_refs = self._validate_keyring_refs(
                {**(body.headers_refs or {}), **(body.headers_secret_refs or {})},
                field_label="headers_refs",
            )
        else:
            headers_refs = dict(existing_hdr_refs)

        if body.headers:
            headers_refs = self._store_plaintext_secrets_in_vault(
                server_id=server_id,
                server_name=name,
                kind="hdr",
                raw_map=body.headers,
                target_refs=headers_refs,
            )

        now = utc_now_iso()
        conn = await self._db.open_connection()
        try:
            if name != str(row["name"]):
                dup_cur = await conn.execute(
                    "SELECT id FROM mcp_servers WHERE name = ? AND id != ?;",
                    (name, server_id),
                )
                dup = await dup_cur.fetchone()
                await dup_cur.close()
                if dup is not None:
                    raise McpConflictError(f"MCP server with name {name!r} already exists.")

            await conn.execute(
                """
                UPDATE mcp_servers
                SET name = ?, transport = ?, command_or_url = ?, args_json = ?,
                    env_refs_json = ?, headers_refs_json = ?, mutating_tools_json = ?,
                    enabled = ?, updated_at = ?
                WHERE id = ?;
                """,
                (
                    name,
                    transport.value,
                    cmd_or_url,
                    json.dumps(args, ensure_ascii=False),
                    json.dumps(env_refs, ensure_ascii=False),
                    json.dumps(headers_refs, ensure_ascii=False),
                    json.dumps(mutating_tools, ensure_ascii=False),
                    1 if enabled else 0,
                    now,
                    server_id,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        await self._audit.log_event(
            event_type="MCP_SERVER_UPDATED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="mcp_server",
            target_id=server_id,
            payload={
                "name": name,
                "transport": transport.value,
                "enabled": enabled,
                "env_secret_keys": sorted(env_refs.keys()),
                "headers_secret_keys": sorted(headers_refs.keys()),
            },
        )

        refreshed = await self._fetch_row(server_id)
        assert refreshed is not None
        tools = await self._load_server_tools_from_db(server_id, name)
        return self._row_to_status(refreshed, tools=tools)

    async def delete_server(self, server_id: str) -> None:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            raise McpValidationError("Built-in local MCP server cannot be deleted.")

        row_cols = set(row.keys())
        for col in ("env_refs_json", "headers_refs_json"):
            if col not in row_cols:
                continue
            refs = json.loads(str(row[col] or "{}"))
            if isinstance(refs, dict):
                for ref in refs.values():
                    if isinstance(ref, str) and ref.startswith(f"keyring://OmniAIHub/mcp_{server_id}_"):
                        with contextlib.suppress(Exception):
                            self._vault.delete_secret(ref)

        conn = await self._db.open_connection()
        try:
            await conn.execute("DELETE FROM mcp_tools WHERE server_id = ?;", (server_id,))
            await conn.execute("DELETE FROM mcp_servers WHERE id = ?;", (server_id,))
            await conn.commit()
        finally:
            await conn.close()

        self._tools_cache.pop(server_id, None)
        self._last_errors.pop(server_id, None)
        await self._audit.log_event(
            event_type="MCP_SERVER_DELETED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="mcp_server",
            target_id=server_id,
            payload={"name": str(row["name"])},
        )

    def _resolve_secret_map(self, refs: dict[str, str]) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for key, ref in refs.items():
            secret = self._vault.get_secret(ref)
            if secret:
                resolved[key] = secret
        return resolved

    def _build_http_headers(self, row: Any) -> dict[str, str]:
        row_cols = set(row.keys())
        env_refs: dict[str, str] = json.loads(str(row["env_refs_json"] or "{}"))
        hdr_refs_raw = row["headers_refs_json"] if "headers_refs_json" in row_cols else "{}"
        hdr_refs: dict[str, str] = json.loads(str(hdr_refs_raw or "{}"))
        secrets_map = self._resolve_secret_map({**env_refs, **hdr_refs})

        headers: dict[str, str] = {}
        for k, v in secrets_map.items():
            upper = k.upper()
            if upper in {"AUTHORIZATION", "BEARER_TOKEN", "MCP_BEARER_TOKEN"}:
                headers["Authorization"] = v if v.lower().startswith("bearer ") else f"Bearer {v}"
            else:
                headers[k] = v
        return headers

    @asynccontextmanager
    async def _open_client_session(self, row: Any) -> AsyncIterator[ClientSession]:
        transport = McpTransport(str(row["transport"]))
        cmd_or_url = str(row["command_or_url"])
        args: list[str] = json.loads(str(row["args_json"] or "[]"))
        env_refs: dict[str, str] = json.loads(str(row["env_refs_json"] or "{}"))
        env_secrets = self._resolve_secret_map(env_refs)

        if transport == McpTransport.STDIO:
            env = dict(get_default_environment())
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env.update(env_secrets)
            params = StdioServerParameters(
                command=_resolve_windows_command(cmd_or_url),
                args=args,
                env=env,
                encoding="utf-8",
            )
            async with (
                stdio_client(params) as (read_s, write_s),
                ClientSession(read_s, write_s) as session,
            ):
                yield session
            return

        headers = self._build_http_headers(row)

        if transport in {McpTransport.STREAMABLE_HTTP, McpTransport.HTTP}:
            async with (
                httpx2.AsyncClient(
                    headers=headers or None,
                    timeout=httpx2.Timeout(self._connect_timeout_sec, read=self._tool_call_timeout_sec),
                    trust_env=False,
                ) as http_client,
                streamable_http_client(cmd_or_url, http_client=http_client) as (
                    read_s,
                    write_s,
                ),
                ClientSession(read_s, write_s) as session,
            ):
                yield session
            return

        async with (
            sse_client(cmd_or_url, headers=headers or None) as (read_s, write_s),
            ClientSession(read_s, write_s) as session,
        ):
            yield session

    async def _http_jsonrpc_discover(self, url: str, headers: dict[str, str]) -> list[Any] | None:
        """Probe plain HTTP JSON-RPC 2.0 MCP endpoint; returns None if SSE stream requires SDK client."""
        base_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **headers,
        }
        async with httpx2.AsyncClient(
            timeout=httpx2.Timeout(self._connect_timeout_sec, read=self._tool_call_timeout_sec),
            trust_env=False,
        ) as client:
            init_resp = await client.post(
                url,
                headers=base_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "omniai-hub", "version": "0.7.2"},
                    },
                },
            )
            content_type = init_resp.headers.get("content-type", "").lower()
            if "text/event-stream" in content_type:
                return None
            if init_resp.status_code >= 400:
                raise RuntimeError(
                    self._redactor.redact(f"HTTP {init_resp.status_code}: {init_resp.text[:250]}")
                )
            init_body = init_resp.json()
            if isinstance(init_body, dict) and init_body.get("error"):
                raise RuntimeError(self._redactor.redact(f"MCP initialize error: {init_body['error']}"))

            req_headers = dict(base_headers)
            session_id = init_resp.headers.get("mcp-session-id")
            if session_id:
                req_headers["mcp-session-id"] = session_id

            with contextlib.suppress(Exception):
                await client.post(
                    url,
                    headers=req_headers,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                )

            tools_resp = await client.post(
                url,
                headers=req_headers,
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            if tools_resp.status_code >= 400:
                raise RuntimeError(
                    self._redactor.redact(f"HTTP {tools_resp.status_code}: {tools_resp.text[:250]}")
                )
            tools_body = tools_resp.json()
            if isinstance(tools_body, dict) and tools_body.get("error"):
                raise RuntimeError(self._redactor.redact(f"MCP tools/list error: {tools_body['error']}"))

            raw_tools = (
                tools_body.get("result", {}).get("tools", [])
                if isinstance(tools_body, dict)
                else []
            )
            return [
                SimpleNamespace(
                    name=str(item.get("name", "")),
                    description=str(item.get("description") or ""),
                    input_schema=dict(item.get("inputSchema") or item.get("input_schema") or {}),
                    annotations=item.get("annotations"),
                )
                for item in raw_tools
                if isinstance(item, dict) and item.get("name")
            ]

    async def _http_jsonrpc_call(
        self,
        url: str,
        headers: dict[str, str],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], bool] | None:
        """Invoke a tool on a plain HTTP JSON-RPC 2.0 MCP endpoint; returns None if SSE required."""
        base_headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            **headers,
        }
        async with httpx2.AsyncClient(
            timeout=httpx2.Timeout(self._connect_timeout_sec, read=self._tool_call_timeout_sec),
            trust_env=False,
        ) as client:
            init_resp = await client.post(
                url,
                headers=base_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "omniai-hub", "version": "0.7.2"},
                    },
                },
            )
            if "text/event-stream" in init_resp.headers.get("content-type", "").lower():
                return None
            if init_resp.status_code >= 400:
                raise RuntimeError(
                    self._redactor.redact(f"HTTP {init_resp.status_code}: {init_resp.text[:250]}")
                )
            req_headers = dict(base_headers)
            session_id = init_resp.headers.get("mcp-session-id")
            if session_id:
                req_headers["mcp-session-id"] = session_id

            with contextlib.suppress(Exception):
                await client.post(
                    url,
                    headers=req_headers,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                )

            call_resp = await client.post(
                url,
                headers=req_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                },
            )
            if call_resp.status_code >= 400:
                raise RuntimeError(
                    self._redactor.redact(f"HTTP {call_resp.status_code}: {call_resp.text[:250]}")
                )
            body = call_resp.json()
            if isinstance(body, dict) and body.get("error"):
                raise RuntimeError(self._redactor.redact(f"MCP tools/call error: {body['error']}"))
            result_obj = body.get("result", {}) if isinstance(body, dict) else {}
            if not isinstance(result_obj, dict):
                return _normalize_content_blocks(result_obj), False
            blocks = _normalize_content_blocks(result_obj.get("content", []))
            if not blocks and result_obj.get("structuredContent") is not None:
                blocks = [
                    {
                        "type": "text",
                        "text": json.dumps(result_obj["structuredContent"], ensure_ascii=False),
                    }
                ]
            is_error = bool(result_obj.get("isError", result_obj.get("is_error", False)))
            return blocks, is_error

    async def sync_server(self, server_id: str) -> McpServerStatus:
        """Connect to MCP server (initialize -> tools/list) and persist tools into mcp_tools."""
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")

        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            await self.ensure_local_server_registered()
            refreshed = await self._fetch_row(server_id)
            assert refreshed is not None
            return self._row_to_status(refreshed)

        server_name = str(row["name"])
        transport = McpTransport(str(row["transport"]))
        mutating_tools: list[str] = json.loads(str(row["mutating_tools_json"] or "[]"))
        now = utc_now_iso()
        discovered_raw: list[Any] = []
        last_err_text: str | None = None

        try:
            async def _discover() -> list[Any]:
                if transport == McpTransport.HTTP:
                    http_tools = await self._http_jsonrpc_discover(
                        str(row["command_or_url"]),
                        self._build_http_headers(row),
                    )
                    if http_tools is not None:
                        return http_tools
                async with self._open_client_session(row) as session:
                    await session.initialize()
                    res = await session.list_tools()
                    return list(res.tools)

            discovered_raw = await asyncio.wait_for(_discover(), timeout=self._connect_timeout_sec)
            self._last_errors.pop(server_id, None)
            new_health = McpHealthStatus.CONNECTED
        except Exception as exc:
            last_err_text = self._redactor.redact(f"{type(exc).__name__}: {exc}")
            self._last_errors[server_id] = last_err_text
            new_health = McpHealthStatus.ERROR
            logger.warning(
                "MCP sync failed for %s: %s",
                server_id,
                last_err_text,
                extra={"event": "mcp_reconnect_error"},
            )
            await self._audit.log_event(
                event_type="MCP_CONNECTION_ERROR",
                actor="mcp_client_manager",
                severity=AuditSeverity.WARN,
                target_type="mcp_server",
                target_id=server_id,
                payload={"name": server_name, "error": last_err_text},
            )

        conn = await self._db.open_connection()
        try:
            if new_health == McpHealthStatus.CONNECTED:
                existing_cur = await conn.execute(
                    "SELECT id, tool_name, enabled, require_approval FROM mcp_tools WHERE server_id = ?;",
                    (server_id,),
                )
                existing_map: dict[str, tuple[str, int, int]] = {
                    str(er["tool_name"]): (
                        str(er["id"]),
                        int(er["enabled"]),
                        int(er["require_approval"]),
                    )
                    for er in await existing_cur.fetchall()
                }
                await existing_cur.close()

                seen_names: set[str] = set()
                for t in discovered_raw:
                    t_name = str(getattr(t, "name", "")).strip()
                    if not t_name:
                        continue
                    seen_names.add(t_name)
                    t_desc = str(getattr(t, "description", "") or "")
                    raw_schema = getattr(t, "input_schema", getattr(t, "inputSchema", {}))
                    t_schema = dict(raw_schema) if isinstance(raw_schema, dict) else {}
                    is_mut = _extract_tool_mutating_flag(t, mutating_tools, self._guardrails)

                    if t_name in existing_map:
                        tool_id, prev_enabled, prev_req_approval = existing_map[t_name]
                        await conn.execute(
                            """
                            UPDATE mcp_tools
                            SET description = ?, input_schema_json = ?, is_mutating = ?, updated_at = ?
                            WHERE id = ?;
                            """,
                            (
                                t_desc,
                                json.dumps(t_schema, ensure_ascii=False),
                                1 if is_mut else 0,
                                now,
                                tool_id,
                            ),
                        )
                        _ = (prev_enabled, prev_req_approval)
                    else:
                        tool_id = uuid4().hex
                        await conn.execute(
                            """
                            INSERT INTO mcp_tools (
                                id, server_id, tool_name, description, input_schema_json,
                                enabled, require_approval, is_mutating, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?);
                            """,
                            (
                                tool_id,
                                server_id,
                                t_name,
                                t_desc,
                                json.dumps(t_schema, ensure_ascii=False),
                                1 if is_mut else 0,
                                1 if is_mut else 0,
                                now,
                                now,
                            ),
                        )

                stale_names = set(existing_map.keys()) - seen_names
                for stale in stale_names:
                    await conn.execute(
                        "DELETE FROM mcp_tools WHERE server_id = ? AND tool_name = ?;",
                        (server_id, stale),
                    )

                await conn.execute(
                    """
                    UPDATE mcp_servers
                    SET health_status = ?, last_connected_at = ?, last_error = NULL, updated_at = ?
                    WHERE id = ?;
                    """,
                    (new_health.value, now, now, server_id),
                )
            else:
                await conn.execute(
                    "UPDATE mcp_servers SET health_status = ?, last_error = ?, updated_at = ? WHERE id = ?;",
                    (new_health.value, last_err_text, now, server_id),
                )
            await conn.commit()
        finally:
            await conn.close()

        tools = await self._load_server_tools_from_db(server_id, server_name)
        if new_health == McpHealthStatus.CONNECTED:
            await self._audit.log_event(
                event_type="MCP_SERVER_SYNCED",
                actor="mcp_client_manager",
                severity=AuditSeverity.INFO,
                target_type="mcp_server",
                target_id=server_id,
                payload={"name": server_name, "tools_count": len(tools)},
            )

        updated = await self._fetch_row(server_id)
        assert updated is not None
        return self._row_to_status(updated, tools=tools)

    async def reconnect_server(self, server_id: str) -> McpServerStatus:
        """Backward-compatible alias for sync_server."""
        return await self.sync_server(server_id)

    async def list_tools(self, server_id: str) -> list[McpToolInfo]:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            return list(self._tools_cache.get(LOCAL_SERVER_ID, []))

        tools = await self._load_server_tools_from_db(server_id, str(row["name"]))
        if not tools and row["last_connected_at"] is None:
            status = await self.sync_server(server_id)
            return list(status.tools)
        return tools

    async def list_all_tools(
        self,
        *,
        server_id: str | None = None,
        enabled_only: bool = False,
    ) -> list[McpToolInfo]:
        """List discovered tools stored in mcp_tools joined with mcp_servers."""
        clauses: list[str] = ["s.direction = 'client'"]
        params: list[Any] = []
        if server_id:
            clauses.append("t.server_id = ?")
            params.append(server_id)
        if enabled_only:
            clauses.append("t.enabled = 1 AND s.enabled = 1")
        where_sql = " WHERE " + " AND ".join(clauses)

        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                f"""
                SELECT t.id, t.server_id, s.name AS server_name, t.tool_name,
                       t.description, t.input_schema_json, t.enabled,
                       t.require_approval, t.is_mutating, t.updated_at
                FROM mcp_tools t
                JOIN mcp_servers s ON s.id = t.server_id
                {where_sql}
                ORDER BY s.name ASC, t.tool_name ASC;
                """,
                tuple(params),
            )
            rows = list(await cur.fetchall())
            await cur.close()
        finally:
            await conn.close()
        return [self._row_to_tool_info(r) for r in rows]

    async def patch_tool(self, tool_id: str, body: McpToolPatchRequest) -> McpToolInfo:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                """
                SELECT t.*, s.name AS server_name
                FROM mcp_tools t
                JOIN mcp_servers s ON s.id = t.server_id
                WHERE t.id = ?;
                """,
                (tool_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise McpToolNotFoundError(f"MCP tool {tool_id!r} not found.")

            new_enabled = bool(body.enabled) if body.enabled is not None else bool(row["enabled"])
            new_req_approval = (
                bool(body.require_approval)
                if body.require_approval is not None
                else bool(row["require_approval"])
            )
            now = utc_now_iso()
            await conn.execute(
                "UPDATE mcp_tools SET enabled = ?, require_approval = ?, updated_at = ? WHERE id = ?;",
                (1 if new_enabled else 0, 1 if new_req_approval else 0, now, tool_id),
            )
            await conn.commit()

            upd_cur = await conn.execute(
                """
                SELECT t.id, t.server_id, s.name AS server_name, t.tool_name,
                       t.description, t.input_schema_json, t.enabled,
                       t.require_approval, t.is_mutating, t.updated_at
                FROM mcp_tools t
                JOIN mcp_servers s ON s.id = t.server_id
                WHERE t.id = ?;
                """,
                (tool_id,),
            )
            upd_row = await upd_cur.fetchone()
            await upd_cur.close()
        finally:
            await conn.close()

        assert upd_row is not None
        sid = str(upd_row["server_id"])
        sname = str(upd_row["server_name"])
        await self._load_server_tools_from_db(sid, sname)

        await self._audit.log_event(
            event_type="MCP_TOOL_UPDATED",
            actor="user",
            severity=AuditSeverity.INFO,
            target_type="mcp_tool",
            target_id=tool_id,
            payload={
                "server_id": sid,
                "server_name": sname,
                "tool_name": str(upd_row["tool_name"]),
                "enabled": new_enabled,
                "require_approval": new_req_approval,
            },
        )
        return self._row_to_tool_info(upd_row)

    async def get_active_chat_tools(self) -> list[dict[str, Any]]:
        """Return enabled external MCP tools formatted for OpenAI tool-calling & chat dispatch."""
        tools = await self.list_all_tools(enabled_only=True)
        used_names: set[str] = set()
        entries: list[dict[str, Any]] = []
        for t in tools:
            if not t.server_id:
                continue
            fn_name = _sanitize_chat_function_name(t.name, used_names, t.server_id)
            schema = dict(t.input_schema or {"type": "object", "properties": {}})
            if "type" not in schema:
                schema["type"] = "object"
            entries.append(
                {
                    "tool_info": t,
                    "function_name": fn_name,
                    "openai_tool": {
                        "type": "function",
                        "function": {
                            "name": fn_name,
                            "description": t.description or f"MCP tool {t.name} from {t.server_name}",
                            "parameters": schema,
                        },
                    },
                }
            )
        return entries

    async def call_tool_by_id(
        self,
        *,
        tool_id: str,
        arguments: dict[str, Any] | None = None,
        approval_id: str | None = None,
    ) -> McpToolCallResult:
        conn = await self._db.open_connection()
        try:
            cur = await conn.execute(
                "SELECT server_id, tool_name FROM mcp_tools WHERE id = ?;",
                (tool_id,),
            )
            row = await cur.fetchone()
            await cur.close()
        finally:
            await conn.close()
        if row is None:
            raise McpToolNotFoundError(f"MCP tool {tool_id!r} not found.")
        return await self.call_tool(
            server_id=str(row["server_id"]),
            body=McpToolCallRequest(
                tool_name=str(row["tool_name"]),
                arguments=dict(arguments or {}),
                approval_id=approval_id,
            ),
        )

    async def call_tool(
        self,
        server_id: str,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        *,
        body: McpToolCallRequest | None = None,
        approval_id: str | None = None,
    ) -> McpToolCallResult:
        req = (
            body
            if body is not None
            else McpToolCallRequest(
                tool_name=(tool_name or "").strip(),
                arguments=dict(arguments or {}),
                approval_id=approval_id,
            )
        )

        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if not bool(row["enabled"]):
            raise McpValidationError(f"MCP server {row['name']!r} is disabled.")

        direction = McpDirection(str(row["direction"]))
        transport = McpTransport(str(row["transport"]))
        server_name = str(row["name"])
        mutating_tools: list[str] = json.loads(str(row["mutating_tools_json"] or "[]"))

        tools = await self.list_tools(server_id)
        tool_meta = next((t for t in tools if t.name == req.tool_name), None)
        if tool_meta is not None and not tool_meta.enabled:
            raise McpValidationError(f"MCP tool {req.tool_name!r} on server {server_name!r} is disabled.")

        tool_id = tool_meta.id if tool_meta is not None else None
        tool_is_mutating = tool_meta.is_mutating if tool_meta is not None else False

        decision, reason = self._guardrails.evaluate_mcp_tool_call(
            server_name=server_name,
            tool_name=req.tool_name,
            arguments=req.arguments,
            mutating_tools=mutating_tools,
            tool_is_mutating=tool_is_mutating,
        )
        if decision != GuardrailDecision.HARD_DENY and tool_meta is not None:
            if tool_meta.require_approval:
                decision = GuardrailDecision.ASK_USER
                if not reason:
                    reason = f"MCP tool {server_name}.{req.tool_name} requires explicit approval."
            elif decision == GuardrailDecision.ASK_USER and not tool_meta.require_approval:
                # Tool explicitly marked require_approval=False in DB and no HARD_DENY rule triggered
                decision = GuardrailDecision.AUTO_ALLOW

        safe_args = self._redactor.redact_obj(req.arguments)

        if decision == GuardrailDecision.HARD_DENY:
            await self._audit.log_event(
                event_type="GUARDRAIL_BLOCKED",
                actor="mcp_client_manager",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="mcp_server",
                target_id=server_id,
                payload={
                    "server_name": server_name,
                    "tool_name": req.tool_name,
                    "arguments": safe_args,
                    "reason": reason,
                },
            )
            raise GuardrailBlockedError(reason, error_code="GUARDRAIL_DENIED")

        if decision == GuardrailDecision.ASK_USER:
            if not req.approval_id:
                approval = await self._approvals.create_approval(
                    approval_type=ApprovalType.GUARDRAIL_COMMAND,
                    title=f"MCP: {server_name}.{req.tool_name}",
                    description=reason,
                    payload={
                        "server_id": server_id,
                        "server_name": server_name,
                        "tool_name": req.tool_name,
                        "arguments": safe_args,
                    },
                    mcp_server_id=server_id,
                )
                await self._audit.log_event(
                    event_type="MCP_TOOL_CALL",
                    actor="user",
                    severity=AuditSeverity.INFO,
                    target_type="mcp_server",
                    target_id=server_id,
                    payload={
                        "server_name": server_name,
                        "tool_name": req.tool_name,
                        "arguments": safe_args,
                        "guardrail_decision": decision.value,
                        "status": "APPROVAL_REQUIRED",
                        "approval_id": approval.id,
                    },
                )
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=req.tool_name,
                    tool_id=tool_id,
                    status="APPROVAL_REQUIRED",
                    guardrail_decision=decision,
                    approval_id=approval.id,
                    content=[],
                    is_error=False,
                )

            approval_item = await self._approvals.get_approval(req.approval_id)
            if approval_item is None:
                raise McpServerNotFoundError(f"Approval request {req.approval_id!r} not found.")
            if (
                approval_item.mcp_server_id != server_id
                or approval_item.payload.get("tool_name") != req.tool_name
                or approval_item.payload.get("arguments") != safe_args
            ):
                raise GuardrailBlockedError(
                    "Approval request does not match MCP server, tool, or arguments.",
                    error_code="APPROVAL_MISMATCH",
                )
            if approval_item.status == ApprovalStatus.PENDING:
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=req.tool_name,
                    tool_id=tool_id,
                    status="APPROVAL_REQUIRED",
                    guardrail_decision=decision,
                    approval_id=approval_item.id,
                    content=[],
                    is_error=False,
                )
            if approval_item.status in {ApprovalStatus.REJECTED, ApprovalStatus.EXPIRED}:
                raise GuardrailBlockedError(
                    f"Approval {approval_item.id!r} is {approval_item.status.value}.",
                    error_code="APPROVAL_REJECTED",
                )

        try:
            if direction == McpDirection.LOCAL_SERVER:
                raw_res = await self._local_mcp_server.call_tool(req.tool_name, req.arguments)
                content_blocks = _normalize_content_blocks(getattr(raw_res, "content", raw_res))
                is_error = bool(getattr(raw_res, "is_error", getattr(raw_res, "isError", False)))
            else:
                async def _invoke() -> tuple[list[dict[str, Any]], bool]:
                    if transport == McpTransport.HTTP:
                        http_res = await self._http_jsonrpc_call(
                            str(row["command_or_url"]),
                            self._build_http_headers(row),
                            req.tool_name,
                            req.arguments,
                        )
                        if http_res is not None:
                            return http_res
                    async with self._open_client_session(row) as session:
                        await session.initialize()
                        res = await session.call_tool(req.tool_name, req.arguments)
                        blocks = _normalize_content_blocks(getattr(res, "content", []))
                        err_flag = bool(
                            getattr(res, "is_error", getattr(res, "isError", False))
                        )
                        return blocks, err_flag

                content_blocks, is_error = await asyncio.wait_for(
                    _invoke(),
                    timeout=self._tool_call_timeout_sec,
                )
        except Exception as exc:
            safe_err = self._redactor.redact(f"{type(exc).__name__}: {exc}")
            await self._audit.log_event(
                event_type="MCP_TOOL_CALL",
                actor="user",
                severity=AuditSeverity.ERROR,
                target_type="mcp_server",
                target_id=server_id,
                payload={
                    "server_name": server_name,
                    "tool_name": req.tool_name,
                    "arguments": safe_args,
                    "guardrail_decision": decision.value,
                    "approval_id": req.approval_id,
                    "status": "ERROR",
                    "error": safe_err,
                },
            )
            return McpToolCallResult(
                server_id=server_id,
                tool_name=req.tool_name,
                tool_id=tool_id,
                status="ERROR",
                guardrail_decision=decision,
                approval_id=req.approval_id,
                content=[{"type": "text", "text": safe_err}],
                is_error=True,
            )

        capped = _cap_content_blocks(content_blocks, max_bytes=self._max_response_bytes)
        safe_content = self._redactor.redact_obj(capped)
        call_status: Any = "ERROR" if is_error else "COMPLETED"
        await self._audit.log_event(
            event_type="MCP_TOOL_CALL",
            actor="user",
            severity=AuditSeverity.WARN if is_error else AuditSeverity.INFO,
            target_type="mcp_server",
            target_id=server_id,
            payload={
                "server_name": server_name,
                "tool_name": req.tool_name,
                "arguments": safe_args,
                "guardrail_decision": decision.value,
                "approval_id": req.approval_id,
                "status": call_status,
                "is_error": is_error,
            },
        )
        return McpToolCallResult(
            server_id=server_id,
            tool_name=req.tool_name,
            tool_id=tool_id,
            status=call_status,
            guardrail_decision=decision,
            approval_id=req.approval_id,
            content=safe_content,
            is_error=is_error,
        )


MCPClientManager = McpClientManager
