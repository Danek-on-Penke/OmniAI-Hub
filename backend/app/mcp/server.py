"""Built-in OmniAI Hub Streamable HTTP & JSON-RPC 2.0 MCP Server (/mcp) for IDEs."""

from __future__ import annotations

import contextlib
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import TextContent, ToolAnnotations

from app.core.config import AppSettings
from app.core.dlp_guard import scrub_secrets_for_egress, should_apply_dlp
from app.core.models import (
    AuditSeverity,
    ChatPromptRequest,
    CostPreference,
    LocalMcpServerInfo,
    McpToolInfo,
)
from app.core.security import PathSecurityError, SecretRedactor
from app.mcp.local_server import build_local_mcp_server
from app.mcp.models import (
    BUILTIN_PUBLISHED_TOOL_NAMES,
    JsonRpcError,
    JsonRpcRequest,
    JsonRpcResponse,
)
from app.memory.obsidian_search import ObsidianSearchService
from app.projects.project_service import ProjectService
from app.providers.base import ProviderCallError
from app.skills.skill_loader import SkillLoaderService

if TYPE_CHECKING:
    from app.core.database import AuditLogger
    from app.core.device_auth import DeviceAuthService
    from app.providers.circuit_breaker import CircuitBreakerService
    from app.providers.quota_ledger import QuotaLedgerService
    from app.providers.registry import ProviderRegistryService
    from app.router.stage1_router import Stage1Router

logger = logging.getLogger("omniai.mcp.server")

CORE_STAGE2B_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "obsidian_search",
        "obsidian_read",
        "project_context_get",
        "project_file_read",
        "skills_list",
        "skills_get",
    }
)

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

_WRITE_ANNOTATIONS = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)

_ROUTE_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=True,
)


def _validate_obsidian_rel_path(raw_path: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    if not cleaned or cleaned.endswith("/"):
        raise PathSecurityError(f"Note path must be a non-empty relative path: {raw_path!r}")
    if "\x00" in cleaned:
        raise PathSecurityError("NUL byte in path is forbidden.")
    segments = [seg for seg in cleaned.split("/") if seg]
    if any(seg == ".." for seg in segments):
        raise PathSecurityError(f"Path traversal ('..') is forbidden: {raw_path!r}")
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha()):
        raise PathSecurityError(f"Absolute paths outside Obsidian Vault are forbidden: {raw_path!r}")
    for seg in segments:
        low = seg.lower()
        if low == ".env" or low.startswith(".env.") or (seg.startswith(".") and seg != ".md"):
            raise PathSecurityError(f"Hidden/sensitive file access is forbidden: {raw_path!r}")
    return cleaned


class McpStreamableHttpDispatcher:
    """ASGI dispatcher supporting both StreamableHTTP (SSE) and plain JSON-RPC 2.0 POST /mcp."""

    def __init__(
        self,
        *,
        mcp_server: MCPServer,
        session_manager: StreamableHTTPSessionManager,
        sdk_asgi_app: StreamableHTTPASGIApp,
        redactor: SecretRedactor,
    ) -> None:
        self._mcp_server = mcp_server
        self._session_manager = session_manager
        self._sdk_asgi_app = sdk_asgi_app
        self._redactor = redactor

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self._sdk_asgi_app(scope, receive, send)
            return

        method = str(scope.get("method") or "POST").upper()
        raw_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in (scope.get("headers") or [])
        }
        accept_header = raw_headers.get("accept", "").lower()
        mcp_session_id = raw_headers.get("mcp-session-id", "").strip()

        # Official MCP Python SDK streamable_http_client always sends Accept: application/json, text/event-stream
        if method != "POST" or "text/event-stream" in accept_header or bool(mcp_session_id):
            await self._sdk_asgi_app(scope, receive, send)
            return

        body_bytes = await self._read_body(receive)
        if not body_bytes.strip():
            await self._send_json(
                send,
                status_code=400,
                payload=JsonRpcResponse(
                    id=None,
                    error=JsonRpcError(code=-32700, message="Empty JSON-RPC request body."),
                ).model_dump(mode="json", exclude_none=True),
            )
            return

        try:
            decoded = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            await self._send_json(
                send,
                status_code=400,
                payload=JsonRpcResponse(
                    id=None,
                    error=JsonRpcError(code=-32700, message=f"Parse error: {exc}"),
                ).model_dump(mode="json", exclude_none=True),
            )
            return

        if isinstance(decoded, list):
            if not decoded:
                await self._send_json(
                    send,
                    status_code=400,
                    payload=JsonRpcResponse(
                        id=None,
                        error=JsonRpcError(code=-32600, message="Invalid empty batch request."),
                    ).model_dump(mode="json", exclude_none=True),
                )
                return
            responses: list[dict[str, Any]] = []
            for item in decoded:
                resp = await self._dispatch_single(item)
                if resp is not None:
                    responses.append(resp)
            if not responses:
                await self._send_empty(send, status_code=202)
                return
            await self._send_json(send, status_code=200, payload=responses)
            return

        single_resp = await self._dispatch_single(decoded)
        if single_resp is None:
            await self._send_empty(send, status_code=202)
            return
        await self._send_json(send, status_code=200, payload=single_resp)

    async def _dispatch_single(self, raw_payload: Any) -> dict[str, Any] | None:
        if not isinstance(raw_payload, dict):
            return JsonRpcResponse(
                id=None,
                error=JsonRpcError(code=-32600, message="Invalid JSON-RPC request object."),
            ).model_dump(mode="json", exclude_none=True)

        req_id = raw_payload.get("id")
        try:
            rpc_req = JsonRpcRequest.model_validate(raw_payload)
        except Exception as exc:
            return JsonRpcResponse(
                id=req_id,
                error=JsonRpcError(code=-32600, message=f"Invalid Request: {exc}"),
            ).model_dump(mode="json", exclude_none=True)

        method = rpc_req.method
        params = rpc_req.params
        is_notification = rpc_req.id is None or method.startswith("notifications/")

        if method == "initialize":
            proto = str(params.get("protocolVersion") or "2025-03-26")
            return JsonRpcResponse(
                id=rpc_req.id,
                result={
                    "protocolVersion": proto,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": "omniai-hub",
                        "title": "OmniAI Hub MCP Server",
                        "version": "0.7.2",
                    },
                },
            ).model_dump(mode="json", exclude_none=True)

        if method in {"notifications/initialized", "initialized"}:
            if rpc_req.id is None:
                return None
            return JsonRpcResponse(id=rpc_req.id, result={}).model_dump(mode="json", exclude_none=True)

        if is_notification and method.startswith("notifications/"):
            return None

        if method == "ping":
            return JsonRpcResponse(id=rpc_req.id, result={}).model_dump(mode="json", exclude_none=True)

        if method == "tools/list":
            raw_tools = await self._mcp_server.list_tools()
            serialized = [
                {
                    "name": tool.name,
                    "description": tool.description or "",
                    "inputSchema": dict(tool.input_schema or {"type": "object", "properties": {}}),
                }
                for tool in raw_tools
            ]
            return JsonRpcResponse(
                id=rpc_req.id,
                result={"tools": serialized},
            ).model_dump(mode="json", exclude_none=True)

        if method == "tools/call":
            tool_name = str(params.get("name") or "").strip()
            raw_args = params.get("arguments")
            arguments = dict(raw_args) if isinstance(raw_args, dict) else {}
            if not tool_name:
                return JsonRpcResponse(
                    id=rpc_req.id,
                    error=JsonRpcError(code=-32602, message="Invalid params: 'name' is required."),
                ).model_dump(mode="json", exclude_none=True)

            known_names = {t.name for t in await self._mcp_server.list_tools()}
            if tool_name not in known_names:
                return JsonRpcResponse(
                    id=rpc_req.id,
                    error=JsonRpcError(code=-32602, message=f"Unknown tool: {tool_name}"),
                ).model_dump(mode="json", exclude_none=True)

            try:
                call_res = await self._mcp_server.call_tool(tool_name, arguments)
                dumped = call_res.model_dump(mode="json", by_alias=True, exclude_none=True)
                content_blocks = dumped.get("content")
                if not content_blocks and dumped.get("structuredContent") is not None:
                    text_block = json.dumps(dumped["structuredContent"], ensure_ascii=False)
                    dumped["content"] = [{"type": "text", "text": text_block}]
                safe_dumped = self._redactor.redact_obj(dumped)
                return JsonRpcResponse(id=rpc_req.id, result=safe_dumped).model_dump(
                    mode="json", exclude_none=True
                )
            except ToolError as exc:
                safe_err = self._redactor.redact(str(exc))
                err_result = {
                    "content": [TextContent(type="text", text=safe_err).model_dump(mode="json")],
                    "isError": True,
                }
                return JsonRpcResponse(id=rpc_req.id, result=err_result).model_dump(
                    mode="json", exclude_none=True
                )
            except Exception as exc:
                safe_err = self._redactor.redact(str(exc))
                return JsonRpcResponse(
                    id=rpc_req.id,
                    error=JsonRpcError(code=-32603, message=f"Tool execution failed: {safe_err}"),
                ).model_dump(mode="json", exclude_none=True)

        return JsonRpcResponse(
            id=rpc_req.id,
            error=JsonRpcError(code=-32601, message=f"Method not found: {method}"),
        ).model_dump(mode="json", exclude_none=True)

    @staticmethod
    async def _read_body(receive: Any) -> bytes:
        chunks: list[bytes] = []
        while True:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.request":
                chunk = message.get("body") or b""
                if chunk:
                    chunks.append(chunk)
                if not message.get("more_body", False):
                    break
            elif msg_type == "http.disconnect":
                break
        return b"".join(chunks)

    @staticmethod
    async def _send_json(send: Any, *, status_code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(raw)).encode("ascii")),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": raw, "more_body": False})

    @staticmethod
    async def _send_empty(send: Any, *, status_code: int = 202) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [(b"content-length", b"0"), (b"cache-control", b"no-store")],
            }
        )
        await send({"type": "http.response.body", "body": b"", "more_body": False})


@dataclass(slots=True)
class LocalMcpBundle:
    mcp_server: MCPServer
    session_manager: StreamableHTTPSessionManager
    asgi_app: Any


def register_stage7b_ide_tools(
    server: MCPServer,
    *,
    obsidian_search: ObsidianSearchService,
    project_service: ProjectService,
    skill_loader: SkillLoaderService,
    redactor: SecretRedactor,
    audit: AuditLogger | None = None,
    stage1_router: Stage1Router | None = None,
    registry: ProviderRegistryService | None = None,
    circuit_breaker: CircuitBreakerService | None = None,
    quota_ledger: QuotaLedgerService | None = None,
    settings: AppSettings | None = None,
) -> MCPServer:
    """Register the Stage 7B built-in IDE MCP tools alongside Stage 2B local tools."""

    @server.tool(
        name="obsidian_read_note",
        description=(
            "Read a Markdown note (or heading section) from the Obsidian Vault via SafePathResolver. "
            "Blocks path traversal and sensitive dotfiles (.env)."
        ),
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def obsidian_read_note_tool(
        rel_path: str | None = None,
        path: str | None = None,
        section: str | None = None,
    ) -> dict[str, Any]:
        target_path = (rel_path if rel_path is not None else path) or ""
        try:
            validated = _validate_obsidian_rel_path(target_path)
            detail = await obsidian_search.read_note(rel_path=validated, section=section)
        except PathSecurityError as exc:
            raise ToolError(redactor.redact(f"PATH_SECURITY_ERROR: {exc}")) from exc
        except FileNotFoundError as exc:
            raise ToolError(redactor.redact(f"NOTE_NOT_FOUND: {exc}")) from exc
        return dict(redactor.redact_obj(detail.model_dump(mode="json")))

    @server.tool(
        name="obsidian_write_note",
        description=(
            "Create or append a Markdown note inside the Obsidian Vault via SafePathResolver "
            "with audit logging and path traversal protection."
        ),
        annotations=_WRITE_ANNOTATIONS,
    )
    async def obsidian_write_note_tool(
        content: str,
        rel_path: str | None = None,
        path: str | None = None,
        mode: Literal["overwrite", "append"] = "overwrite",
    ) -> dict[str, Any]:
        target_path = (rel_path if rel_path is not None else path) or ""
        try:
            validated = _validate_obsidian_rel_path(target_path)
            if Path(validated).suffix.lower() != ".md":
                raise PathSecurityError("Only .md Markdown notes can be written in the vault.")
            final_content = content
            if mode == "append":
                try:
                    existing = await obsidian_search.read_note(rel_path=validated)
                    prefix = existing.content.rstrip("\n")
                    final_content = f"{prefix}\n\n{content}" if prefix else content
                except FileNotFoundError:
                    final_content = content
            saved = await obsidian_search.save_note(raw_path=validated, content=final_content)
        except (PathSecurityError, ValueError) as exc:
            raise ToolError(redactor.redact(f"PATH_SECURITY_ERROR: {exc}")) from exc

        if audit is not None:
            with contextlib.suppress(Exception):
                await audit.log_event(
                    event_type="OBSIDIAN_NOTE_WRITTEN_VIA_MCP",
                    actor="mcp_server",
                    severity=AuditSeverity.INFO,
                    payload={"rel_path": saved.rel_path, "mode": mode, "created": saved.created},
                )
        payload = {
            **saved.model_dump(mode="json"),
            "mode": mode,
        }
        return dict(redactor.redact_obj(payload))

    @server.tool(
        name="omniai_list_skills",
        description="List available Agent Skills (.agents/skills/) and registered OmniAI Hub projects.",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def omniai_list_skills_tool() -> dict[str, Any]:
        headers = await skill_loader.sync_and_list_headers()
        projects = await project_service.list_projects()
        payload = {
            "skills": [h.model_dump(mode="json") for h in headers],
            "projects": [p.model_dump(mode="json") for p in projects],
        }
        return dict(redactor.redact_obj(payload))

    @server.tool(
        name="omniai_route_prompt",
        description=(
            "Route a prompt through the OmniAI Hub smart 500+ model router while enforcing "
            "DLP Secret Scrubber on external/free cloud models and recording quotas."
        ),
        annotations=_ROUTE_ANNOTATIONS,
    )
    async def omniai_route_prompt_tool(
        prompt: str,
        cost_preference: Literal["eco_first", "free_only", "balanced", "quality_first", "local_only"] = "balanced",
        explicit_provider_id: str | None = None,
        explicit_model_id: str | None = None,
    ) -> dict[str, Any]:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ToolError("INVALID_PROMPT: Prompt must not be empty.")
        if (
            stage1_router is None
            or registry is None
            or circuit_breaker is None
            or quota_ledger is None
            or settings is None
        ):
            raise ToolError("ROUTER_UNAVAILABLE: OmniAI Hub routing services are not attached.")

        from app.router.stage1_router import RouteExhaustedError

        mapped_pref = CostPreference.ECO_FIRST if cost_preference == "free_only" else CostPreference(cost_preference)
        req = ChatPromptRequest(
            prompt=clean_prompt,
            cost_preference=mapped_pref,
            explicit_provider_id=explicit_provider_id,
            explicit_model_id=explicit_model_id,
        )
        try:
            _assessment, candidates, _reasons = await stage1_router.select_candidate_routes(
                req,
                max_candidates=4,
            )
        except RouteExhaustedError as exc:
            raise ToolError(f"ROUTE_EXHAUSTED: {exc.message}") from exc

        last_err: str | None = None
        for route in candidates:
            cb_ok, _cb_state, cb_reason = await circuit_breaker.can_execute(route.provider.id)
            if not cb_ok:
                last_err = cb_reason or "CIRCUIT_OPEN"
                continue
            quota_ok, quota_reason = await quota_ledger.has_available_quota(route.provider.id)
            if not quota_ok:
                last_err = quota_reason or "QUOTA_EXHAUSTED"
                continue
            adapter = registry.resolve_adapter(route.provider)
            if adapter is None:
                last_err = f"Adapter unavailable for {route.provider.id}"
                continue

            apply_dlp, dlp_reason = should_apply_dlp(
                route.provider,
                route.model,
                dlp_enabled=settings.dlp_enabled,
                dlp_allow_paid_zero_retention=settings.dlp_allow_paid_zero_retention,
            )
            egress_prompt = clean_prompt
            dlp_redacted_count = 0
            if apply_dlp:
                scrubbed = scrub_secrets_for_egress(clean_prompt)
                egress_prompt = scrubbed.text
                dlp_redacted_count = scrubbed.redacted_count
                if dlp_redacted_count > 0 and audit is not None:
                    with contextlib.suppress(Exception):
                        await audit.log_event(
                            event_type="DLP_SECRET_REDACTED",
                            actor="mcp_server",
                            severity=AuditSeverity.WARN,
                            payload={
                                "provider_id": route.provider.id,
                                "model_id": route.model.id,
                                "reason": dlp_reason,
                                "redacted_count": dlp_redacted_count,
                                "matched_categories": scrubbed.matched_categories,
                            },
                        )

            chunks: list[str] = []
            prompt_tokens = 0
            completion_tokens = 0
            reasoning_tokens = 0
            key_slot: str | None = None
            try:
                async for chunk in adapter.stream_chat(
                    provider=route.provider,
                    model_slug=route.model.model_slug,
                    messages=[{"role": "user", "content": egress_prompt}],
                ):
                    if chunk.delta_text:
                        chunks.append(chunk.delta_text)
                    if chunk.prompt_tokens is not None:
                        prompt_tokens = chunk.prompt_tokens
                    if chunk.completion_tokens is not None:
                        completion_tokens = chunk.completion_tokens
                    if chunk.reasoning_tokens is not None:
                        reasoning_tokens = chunk.reasoning_tokens
                    if chunk.key_slot_used is not None:
                        key_slot = chunk.key_slot_used
            except ProviderCallError as exc:
                last_err = redactor.redact(exc.message)
                await circuit_breaker.record_failure(
                    route.provider.id,
                    status_code=exc.status_code,
                    error_code=exc.error_code,
                    message=last_err,
                )
                continue

            await circuit_breaker.record_success(route.provider.id)
            usage = await quota_ledger.record_usage(
                provider_id=route.provider.id,
                model=route.model,
                receipt_id=None,
                category_id=route.triage.category_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                reasoning_tokens=reasoning_tokens,
                latency_ms=0,
                escalated=False,
                conversation_id=None,
                conversation_title="MCP omniai_route_prompt",
                key_slot=key_slot,
            )
            if audit is not None:
                with contextlib.suppress(Exception):
                    await audit.log_event(
                        event_type="MCP_ROUTE_PROMPT",
                        actor="mcp_server",
                        severity=AuditSeverity.INFO,
                        payload={
                            "provider_id": route.provider.id,
                            "model_id": route.model.id,
                            "cost_tier": route.model.cost_tier.value,
                            "dlp_redacted_count": dlp_redacted_count,
                        },
                    )
            return dict(
                redactor.redact_obj(
                    {
                        "provider_id": route.provider.id,
                        "model_id": route.model.id,
                        "model_slug": route.model.model_slug,
                        "cost_tier": route.model.cost_tier.value,
                        "category_id": route.triage.category_id,
                        "text": "".join(chunks),
                        "prompt_tokens": usage.prompt_tokens,
                        "completion_tokens": usage.completion_tokens,
                        "dlp_redacted_count": dlp_redacted_count,
                    }
                )
            )

        raise ToolError(last_err or "ALL_CANDIDATES_FAILED: Unable to route prompt.")

    return server


def create_stage7b_local_mcp_bundle(
    *,
    obsidian_search: ObsidianSearchService,
    project_service: ProjectService,
    skill_loader: SkillLoaderService,
    redactor: SecretRedactor,
    audit: AuditLogger | None = None,
    stage1_router: Stage1Router | None = None,
    registry: ProviderRegistryService | None = None,
    circuit_breaker: CircuitBreakerService | None = None,
    quota_ledger: QuotaLedgerService | None = None,
    settings: AppSettings | None = None,
) -> LocalMcpBundle:
    """Create unified MCPServer + Streamable HTTP / JSON-RPC 2.0 dispatcher mounted on /mcp."""
    mcp_server = build_local_mcp_server(
        obsidian_search=obsidian_search,
        project_service=project_service,
        skill_loader=skill_loader,
        redactor=redactor,
    )
    register_stage7b_ide_tools(
        mcp_server,
        obsidian_search=obsidian_search,
        project_service=project_service,
        skill_loader=skill_loader,
        redactor=redactor,
        audit=audit,
        stage1_router=stage1_router,
        registry=registry,
        circuit_breaker=circuit_breaker,
        quota_ledger=quota_ledger,
        settings=settings,
    )
    session_manager = StreamableHTTPSessionManager(
        app=mcp_server._lowlevel_server,
        json_response=True,
        stateless=False,
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    sdk_asgi_app = StreamableHTTPASGIApp(session_manager)
    dispatcher = McpStreamableHttpDispatcher(
        mcp_server=mcp_server,
        session_manager=session_manager,
        sdk_asgi_app=sdk_asgi_app,
        redactor=redactor,
    )
    return LocalMcpBundle(
        mcp_server=mcp_server,
        session_manager=session_manager,
        asgi_app=dispatcher,
    )


async def describe_stage7b_local_mcp_server(
    *,
    mcp_server: MCPServer,
    settings: AppSettings,
    device_auth: DeviceAuthService | None = None,
) -> LocalMcpServerInfo:
    """Return connection endpoints, Tailscale URLs, tool lists, and IDE snippets."""
    raw_tools = await mcp_server.list_tools()
    by_name = {t.name: t for t in raw_tools}

    core_tools: list[McpToolInfo] = []
    for t in raw_tools:
        if t.name in CORE_STAGE2B_TOOL_NAMES:
            core_tools.append(
                McpToolInfo(
                    id=f"local:{t.name}",
                    server_id="local_obsidian_skills_mcp",
                    server_name="omniai-hub",
                    name=t.name,
                    description=t.description or "",
                    input_schema=dict(t.input_schema or {}),
                    is_mutating=False,
                    enabled=True,
                    require_approval=False,
                )
            )

    published_tools: list[McpToolInfo] = []
    for tool_name in BUILTIN_PUBLISHED_TOOL_NAMES:
        pub_tool = by_name.get(tool_name)
        if pub_tool is None:
            continue
        published_tools.append(
            McpToolInfo(
                id=f"local:{pub_tool.name}",
                server_id="local_obsidian_skills_mcp",
                server_name="omniai-hub",
                name=pub_tool.name,
                description=pub_tool.description or "",
                input_schema=dict(pub_tool.input_schema or {}),
                is_mutating=(tool_name == "obsidian_write_note"),
                enabled=True,
                require_approval=False,
            )
        )

    effective_host = "127.0.0.1" if settings.host in {"0.0.0.0", "::"} else settings.host
    http_endpoint = f"http://{effective_host}:{settings.port}/mcp"

    tailscale_endpoints: list[str] = []
    tunnel_enabled = False
    if device_auth is not None:
        try:
            profile = await device_auth.get_profile()
            tunnel_enabled = bool(profile.remote_access_enabled or profile.allow_tunnel)
            if tunnel_enabled:
                for hint in profile.tailscale_hints:
                    clean = hint.strip()
                    if not clean:
                        continue
                    if clean.startswith(("http://", "https://")):
                        tailscale_endpoints.append(f"{clean.rstrip('/')}/mcp")
                    else:
                        tailscale_endpoints.append(f"http://{clean}:{settings.port}/mcp")
        except Exception:
            tailscale_endpoints = []

    preferred_url = tailscale_endpoints[0] if tailscale_endpoints else http_endpoint
    stdio_cmd = sys.executable
    stdio_args = ["-m", "app.mcp.stdio_server", "--data-dir", str(settings.data_dir)]

    cursor_snippet = json.dumps(
        {
            "mcpServers": {
                "omniai-hub": {
                    "url": preferred_url,
                    "headers": {"Authorization": "Bearer <SK_OMNI_API_KEY>"},
                }
            }
        },
        indent=2,
        ensure_ascii=False,
    )
    vscode_snippet = json.dumps(
        {
            "servers": {
                "omniai-hub": {
                    "type": "http",
                    "url": preferred_url,
                    "headers": {"Authorization": "Bearer <SK_OMNI_API_KEY>"},
                }
            }
        },
        indent=2,
        ensure_ascii=False,
    )
    antigravity_snippet = json.dumps(
        {
            "mcpServers": {
                "omniai-hub": {
                    "serverUrl": preferred_url,
                    "headers": {"Authorization": "Bearer <SK_OMNI_API_KEY>"},
                }
            }
        },
        indent=2,
        ensure_ascii=False,
    )
    codex_snippet = (
        "[mcp_servers.omniai_hub]\n"
        f'command = "{stdio_cmd.replace(chr(92), "/")}"\n'
        f'args = ["-m", "app.mcp.stdio_server", "--data-dir", "{str(settings.data_dir).replace(chr(92), "/")}"]\n'
        'env = { PYTHONUTF8 = "1" }'
    )
    stdio_json_snippet = json.dumps(
        {
            "mcpServers": {
                "omniai-hub": {
                    "command": stdio_cmd.replace("\\", "/"),
                    "args": ["-m", "app.mcp.stdio_server", "--data-dir", str(settings.data_dir).replace("\\", "/")],
                    "env": {"PYTHONUTF8": "1"},
                }
            }
        },
        indent=2,
        ensure_ascii=False,
    )

    return LocalMcpServerInfo(
        http_endpoint=http_endpoint,
        stdio_command=stdio_cmd,
        stdio_args=stdio_args,
        tools=core_tools,
        published_tools=published_tools,
        tailscale_http_endpoints=tailscale_endpoints,
        tunnel_enabled=tunnel_enabled,
        client_snippets={
            "antigravity_http": antigravity_snippet,
            "cursor_http": cursor_snippet,
            "vscode_http": vscode_snippet,
            "codex_toml": codex_snippet,
            "stdio_json": stdio_json_snippet,
        },
        ide_snippets={
            "cursor": cursor_snippet,
            "vscode": vscode_snippet,
            "antigravity": antigravity_snippet,
        },
    )
