"""Managed MCP Client with Windows UTF-8 stdio isolation, Guardrails, HITL Approvals, and Audit."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
    McpToolCallRequest,
    McpToolCallResult,
    McpToolInfo,
    McpTransport,
    utc_now_iso,
)
from app.core.security import SecretRedactor, SecretVault
from mcp import ClientSession, StdioServerParameters

logger = logging.getLogger("omniai.mcp.client")

LOCAL_SERVER_ID = "omniai-hub-local"


class GuardrailBlockedError(PermissionError):
    """Raised when Guardrails HARD_DENY or rejected HITL approval blocks execution."""

    def __init__(self, message: str, *, error_code: str = "GUARDRAIL_DENIED") -> None:
        super().__init__(message)
        self.error_code = error_code


class McpConflictError(ValueError):
    """Raised when registering an MCP server with a duplicate name."""


class McpServerNotFoundError(FileNotFoundError):
    """Raised when an MCP server ID does not exist."""


class McpValidationError(ValueError):
    """Raised when an MCP server operation violates configuration rules."""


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
    for item in raw_content:
        if hasattr(item, "model_dump"):
            blocks.append(dict(item.model_dump(mode="json")))
        elif isinstance(item, dict):
            blocks.append(dict(item))
        else:
            blocks.append({"type": "text", "text": str(item)})
    return blocks


class McpClientManager:
    """Manages local & external MCP servers, tool discovery, Guardrails, and Audit Logs."""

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

        self._tools_cache: dict[str, list[McpToolInfo]] = {}
        self._last_errors: dict[str, str] = {}

    async def ensure_local_server_registered(self) -> None:
        """Ensure the Hub's built-in local MCP server is seeded in mcp_servers."""
        now = utc_now_iso()
        endpoint = f"http://{self._settings.host}:{self._settings.port}/mcp"

        raw_tools = await self._local_mcp_server.list_tools()
        self._tools_cache[LOCAL_SERVER_ID] = [
            McpToolInfo(
                name=t.name,
                description=t.description or "",
                input_schema=dict(t.input_schema or {}),
                is_mutating=False,
            )
            for t in raw_tools
        ]

        conn = await self._db.open_connection()
        try:
            await conn.execute(
                """
                INSERT INTO mcp_servers (
                    id, name, direction, transport, command_or_url, args_json,
                    env_refs_json, mutating_tools_json, enabled, health_status,
                    last_connected_at, created_at
                ) VALUES (?, ?, 'local_server', 'streamable_http', ?, '[]', '{}', '[]', 1, 'CONNECTED', ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    command_or_url = excluded.command_or_url,
                    health_status = 'CONNECTED',
                    last_connected_at = excluded.last_connected_at;
                """,
                (LOCAL_SERVER_ID, LOCAL_SERVER_ID, endpoint, now, now),
            )
            await conn.commit()
        finally:
            await conn.close()

    def _row_to_status(self, row: Any) -> McpServerStatus:
        sid = str(row["id"])
        tools = self._tools_cache.get(sid, [])
        return McpServerStatus(
            id=sid,
            name=str(row["name"]),
            direction=McpDirection(str(row["direction"])),
            transport=McpTransport(str(row["transport"])),
            command_or_url=str(row["command_or_url"]),
            args=json.loads(str(row["args_json"] or "[]")),
            env_refs=json.loads(str(row["env_refs_json"] or "{}")),
            mutating_tools=json.loads(str(row["mutating_tools_json"] or "[]")),
            enabled=bool(row["enabled"]),
            health_status=McpHealthStatus(str(row["health_status"])),
            last_connected_at=row["last_connected_at"],
            tools_count=len(tools),
            last_error=self._last_errors.get(sid),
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
            return [self._row_to_status(r) for r in rows]
        finally:
            await conn.close()

    async def register_server(self, body: McpServerCreateRequest) -> McpServerStatus:
        name = body.name.strip()
        if not name or name == LOCAL_SERVER_ID:
            raise McpValidationError(f"Invalid or reserved MCP server name: {body.name!r}")

        for env_key, ref in body.env_refs.items():
            if not ref.startswith("keyring://"):
                raise McpValidationError(
                    f"env_refs[{env_key!r}] must be a keyring:// URI (never store raw secrets)."
                )
            self._vault.parse_ref(ref)

        if body.transport == McpTransport.STDIO:
            cmd_line = " ".join([body.command_or_url.strip(), *body.args])
            decision, reason = self._guardrails.evaluate_command(cmd_line)
            if decision == GuardrailDecision.HARD_DENY:
                await self._audit.log_event(
                    event_type="GUARDRAIL_BLOCKED",
                    actor="mcp_client_manager",
                    severity=AuditSeverity.SECURITY_BLOCK,
                    target_type="mcp_server",
                    target_id=name,
                    payload={"reason": reason, "command": cmd_line},
                )
                raise GuardrailBlockedError(reason)

        server_id = uuid4().hex
        now = utc_now_iso()

        conn = await self._db.open_connection()
        try:
            dup_cur = await conn.execute("SELECT id FROM mcp_servers WHERE name = ?;", (name,))
            dup = await dup_cur.fetchone()
            await dup_cur.close()
            if dup is not None:
                raise McpConflictError(f"MCP server with name {name!r} already exists.")

            await conn.execute(
                """
                INSERT INTO mcp_servers (
                    id, name, direction, transport, command_or_url, args_json,
                    env_refs_json, mutating_tools_json, enabled, health_status, created_at
                ) VALUES (?, ?, 'client', ?, ?, ?, ?, ?, 1, 'DISCONNECTED', ?);
                """,
                (
                    server_id,
                    name,
                    body.transport.value,
                    body.command_or_url.strip(),
                    json.dumps(body.args, ensure_ascii=False),
                    json.dumps(body.env_refs, ensure_ascii=False),
                    json.dumps(body.mutating_tools, ensure_ascii=False),
                    now,
                ),
            )
            await conn.commit()
        finally:
            await conn.close()

        row = await self._fetch_row(server_id)
        assert row is not None
        return self._row_to_status(row)

    async def delete_server(self, server_id: str) -> None:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            raise McpValidationError("Built-in local MCP server cannot be deleted.")

        conn = await self._db.open_connection()
        try:
            await conn.execute("DELETE FROM mcp_servers WHERE id = ?;", (server_id,))
            await conn.commit()
        finally:
            await conn.close()

        self._tools_cache.pop(server_id, None)
        self._last_errors.pop(server_id, None)

    def _resolve_env_secrets(self, env_refs: dict[str, str]) -> dict[str, str]:
        resolved: dict[str, str] = {}
        for key, ref in env_refs.items():
            secret = self._vault.get_secret(ref)
            if secret:
                resolved[key] = secret
        return resolved

    @asynccontextmanager
    async def _open_client_session(self, row: Any) -> AsyncIterator[ClientSession]:
        transport = McpTransport(str(row["transport"]))
        cmd_or_url = str(row["command_or_url"])
        args: list[str] = json.loads(str(row["args_json"] or "[]"))
        env_refs: dict[str, str] = json.loads(str(row["env_refs_json"] or "{}"))
        secrets_map = self._resolve_env_secrets(env_refs)

        if transport == McpTransport.STDIO:
            env = dict(get_default_environment())
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env.update(secrets_map)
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

        headers: dict[str, str] = {}
        for k, v in secrets_map.items():
            if k.upper() in {"AUTHORIZATION", "BEARER_TOKEN", "MCP_BEARER_TOKEN"}:
                headers["Authorization"] = v if v.lower().startswith("bearer ") else f"Bearer {v}"
            else:
                headers[k] = v

        if transport == McpTransport.STREAMABLE_HTTP:
            async with (
                httpx2.AsyncClient(
                    headers=headers or None,
                    timeout=httpx2.Timeout(self._connect_timeout_sec, read=300.0),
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

        # SSE transport
        async with (
            sse_client(cmd_or_url, headers=headers or None) as (read_s, write_s),
            ClientSession(read_s, write_s) as session,
        ):
            yield session

    async def reconnect_server(self, server_id: str) -> McpServerStatus:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")

        if str(row["direction"]) == McpDirection.LOCAL_SERVER.value:
            await self.ensure_local_server_registered()
            refreshed = await self._fetch_row(server_id)
            assert refreshed is not None
            return self._row_to_status(refreshed)

        mutating_tools: list[str] = json.loads(str(row["mutating_tools_json"] or "[]"))
        now = utc_now_iso()
        try:
            async def _discover() -> list[McpToolInfo]:
                async with self._open_client_session(row) as session:
                    await session.initialize()
                    res = await session.list_tools()
                    return [
                        McpToolInfo(
                            name=t.name,
                            description=t.description or "",
                            input_schema=dict(t.input_schema or {}),
                            is_mutating=_extract_tool_mutating_flag(
                                t,
                                mutating_tools,
                                self._guardrails,
                            ),
                        )
                        for t in res.tools
                    ]

            tools = await asyncio.wait_for(_discover(), timeout=self._connect_timeout_sec)
            self._tools_cache[server_id] = tools
            self._last_errors.pop(server_id, None)
            new_health = McpHealthStatus.CONNECTED
        except Exception as exc:
            safe_err = self._redactor.redact(f"{type(exc).__name__}: {exc}")
            self._last_errors[server_id] = safe_err
            new_health = McpHealthStatus.ERROR
            logger.warning(
                "MCP reconnect failed for %s: %s",
                server_id,
                safe_err,
                extra={"event": "mcp_reconnect_error"},
            )
            await self._audit.log_event(
                event_type="MCP_CONNECTION_ERROR",
                actor="mcp_client_manager",
                severity=AuditSeverity.WARN,
                target_type="mcp_server",
                target_id=server_id,
                payload={"name": str(row["name"]), "error": safe_err},
            )

        conn = await self._db.open_connection()
        try:
            if new_health == McpHealthStatus.CONNECTED:
                await conn.execute(
                    "UPDATE mcp_servers SET health_status = ?, last_connected_at = ? WHERE id = ?;",
                    (new_health.value, now, server_id),
                )
            else:
                await conn.execute(
                    "UPDATE mcp_servers SET health_status = ? WHERE id = ?;",
                    (new_health.value, server_id),
                )
            await conn.commit()
        finally:
            await conn.close()

        updated = await self._fetch_row(server_id)
        assert updated is not None
        return self._row_to_status(updated)

    async def list_tools(self, server_id: str) -> list[McpToolInfo]:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if server_id not in self._tools_cache:
            await self.reconnect_server(server_id)
        return list(self._tools_cache.get(server_id, []))

    async def call_tool(
        self,
        *,
        server_id: str,
        body: McpToolCallRequest,
    ) -> McpToolCallResult:
        row = await self._fetch_row(server_id)
        if row is None:
            raise McpServerNotFoundError(f"MCP server {server_id!r} not found.")
        if not bool(row["enabled"]):
            raise McpValidationError(f"MCP server {row['name']!r} is disabled.")

        direction = McpDirection(str(row["direction"]))
        server_name = str(row["name"])
        mutating_tools: list[str] = json.loads(str(row["mutating_tools_json"] or "[]"))

        tools = await self.list_tools(server_id)
        tool_meta = next((t for t in tools if t.name == body.tool_name), None)
        tool_is_mutating = tool_meta.is_mutating if tool_meta is not None else False

        decision, reason = self._guardrails.evaluate_mcp_tool_call(
            server_name=server_name,
            tool_name=body.tool_name,
            arguments=body.arguments,
            mutating_tools=mutating_tools,
            tool_is_mutating=tool_is_mutating,
        )
        safe_args = self._redactor.redact_obj(body.arguments)

        if decision == GuardrailDecision.HARD_DENY:
            await self._audit.log_event(
                event_type="GUARDRAIL_BLOCKED",
                actor="mcp_client_manager",
                severity=AuditSeverity.SECURITY_BLOCK,
                target_type="mcp_server",
                target_id=server_id,
                payload={
                    "server_name": server_name,
                    "tool_name": body.tool_name,
                    "arguments": safe_args,
                    "reason": reason,
                },
            )
            raise GuardrailBlockedError(reason, error_code="GUARDRAIL_DENIED")

        if decision == GuardrailDecision.ASK_USER:
            if not body.approval_id:
                approval = await self._approvals.create_approval(
                    approval_type=ApprovalType.GUARDRAIL_COMMAND,
                    title=f"MCP: {server_name}.{body.tool_name}",
                    description=reason,
                    payload={
                        "server_id": server_id,
                        "server_name": server_name,
                        "tool_name": body.tool_name,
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
                        "tool_name": body.tool_name,
                        "arguments": safe_args,
                        "guardrail_decision": decision.value,
                        "status": "APPROVAL_REQUIRED",
                        "approval_id": approval.id,
                    },
                )
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=body.tool_name,
                    status="APPROVAL_REQUIRED",
                    guardrail_decision=decision,
                    approval_id=approval.id,
                    content=[],
                    is_error=False,
                )

            approval_item = await self._approvals.get_approval(body.approval_id)
            if approval_item is None:
                raise McpServerNotFoundError(f"Approval request {body.approval_id!r} not found.")
            if (
                approval_item.mcp_server_id != server_id
                or approval_item.payload.get("tool_name") != body.tool_name
                or approval_item.payload.get("arguments") != safe_args
            ):
                raise GuardrailBlockedError(
                    "Approval request does not match MCP server, tool, or arguments.",
                    error_code="APPROVAL_MISMATCH",
                )
            if approval_item.status == ApprovalStatus.PENDING:
                return McpToolCallResult(
                    server_id=server_id,
                    tool_name=body.tool_name,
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

        # Execute tool (AUTO_ALLOW or APPROVED)
        try:
            if direction == McpDirection.LOCAL_SERVER:
                raw_res = await self._local_mcp_server.call_tool(body.tool_name, body.arguments)
                content_blocks = _normalize_content_blocks(getattr(raw_res, "content", raw_res))
                is_error = bool(getattr(raw_res, "is_error", False))
            else:
                async def _invoke() -> tuple[list[dict[str, Any]], bool]:
                    async with self._open_client_session(row) as session:
                        await session.initialize()
                        res = await session.call_tool(body.tool_name, body.arguments)
                        blocks = _normalize_content_blocks(getattr(res, "content", []))
                        err_flag = bool(
                            getattr(res, "is_error", getattr(res, "isError", False))
                        )
                        return blocks, err_flag

                content_blocks, is_error = await asyncio.wait_for(
                    _invoke(),
                    timeout=self._connect_timeout_sec,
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
                    "tool_name": body.tool_name,
                    "arguments": safe_args,
                    "guardrail_decision": decision.value,
                    "approval_id": body.approval_id,
                    "status": "ERROR",
                    "error": safe_err,
                },
            )
            return McpToolCallResult(
                server_id=server_id,
                tool_name=body.tool_name,
                status="ERROR",
                guardrail_decision=decision,
                approval_id=body.approval_id,
                content=[{"type": "text", "text": safe_err}],
                is_error=True,
            )

        safe_content = self._redactor.redact_obj(content_blocks)
        call_status: Any = "ERROR" if is_error else "COMPLETED"
        await self._audit.log_event(
            event_type="MCP_TOOL_CALL",
            actor="user",
            severity=AuditSeverity.WARN if is_error else AuditSeverity.INFO,
            target_type="mcp_server",
            target_id=server_id,
            payload={
                "server_name": server_name,
                "tool_name": body.tool_name,
                "arguments": safe_args,
                "guardrail_decision": decision.value,
                "approval_id": body.approval_id,
                "status": call_status,
                "is_error": is_error,
            },
        )
        return McpToolCallResult(
            server_id=server_id,
            tool_name=body.tool_name,
            status=call_status,
            guardrail_decision=decision,
            approval_id=body.approval_id,
            content=safe_content,
            is_error=is_error,
        )
