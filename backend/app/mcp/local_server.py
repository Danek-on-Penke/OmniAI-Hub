"""Local read-only MCP Server exposing Obsidian RAG, Project AGENTS.md/files, and Progressive Skills."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app.core.config import AppSettings
from app.core.models import LocalMcpServerInfo, McpToolInfo
from app.core.security import PathSecurityError, SecretRedactor
from app.memory.obsidian_search import ObsidianSearchService
from app.projects.project_service import ProjectService
from app.skills.skill_loader import SkillLoaderService, SkillValidationError

logger = logging.getLogger("omniai.mcp.local_server")

_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


@dataclass(slots=True)
class LocalMcpBundle:
    mcp_server: MCPServer
    session_manager: StreamableHTTPSessionManager
    asgi_app: StreamableHTTPASGIApp


def build_local_mcp_server(
    *,
    obsidian_search: ObsidianSearchService,
    project_service: ProjectService,
    skill_loader: SkillLoaderService,
    redactor: SecretRedactor,
) -> MCPServer:
    """Create MCPServer exposing read-only memory, project context, and skill tools."""
    server = MCPServer(
        name="omniai-hub",
        title="OmniAI Hub Local Memory & Skills MCP",
        instructions=(
            "Read-only access to the user's Obsidian Vault (hybrid FTS5 + vector RRF search), "
            "active repository AGENTS.md/files (bounded by SafePathResolver), and "
            "Progressive Disclosure Agent Skills (.agents/skills/)."
        ),
        version="0.2.0",
    )

    @server.tool(
        name="obsidian_search",
        description="Hybrid FTS5 + sqlite-vec RRF search across indexed Obsidian Vault notes.",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def obsidian_search_tool(
        query: str,
        tags: list[str] | None = None,
        folder: str | None = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        clamped_limit = max(1, min(limit, 50))
        res = await obsidian_search.search(
            query=query,
            tags=tags,
            folder=folder,
            mode="hybrid",
            limit=clamped_limit,
        )
        return dict(redactor.redact_obj(res.model_dump(mode="json")))

    @server.tool(
        name="obsidian_read",
        description="Read a Markdown note (or specific heading section) from the Obsidian Vault via SafePathResolver.",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def obsidian_read_tool(
        rel_path: str,
        section: str | None = None,
    ) -> dict[str, Any]:
        try:
            detail = await obsidian_search.read_note(rel_path=rel_path, section=section)
        except PathSecurityError as exc:
            raise ToolError(redactor.redact(f"PATH_SECURITY_ERROR: {exc}")) from exc
        except FileNotFoundError as exc:
            raise ToolError(redactor.redact(f"NOTE_NOT_FOUND: {exc}")) from exc
        return dict(redactor.redact_obj(detail.model_dump(mode="json")))

    @server.tool(
        name="project_context_get",
        description="Read AGENTS.md contract and metadata for a registered or active project.",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def project_context_get_tool(
        project_id: str | None = None,
    ) -> dict[str, Any]:
        project = (
            await project_service.get_project(project_id)
            if project_id
            else await project_service.get_active_project()
        )
        if project is None:
            raise ToolError("PROJECT_NOT_FOUND: No matching or active project is registered.")
        agents = await project_service.read_agents_md(project.id)
        payload = {
            "project": project.model_dump(mode="json"),
            "agents_md": agents.model_dump(mode="json"),
        }
        return dict(redactor.redact_obj(payload))

    @server.tool(
        name="project_file_read",
        description="Safely read a UTF-8 file inside a registered or active project via SafePathResolver.",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def project_file_read_tool(
        path: str,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        project = (
            await project_service.get_project(project_id)
            if project_id
            else await project_service.get_active_project()
        )
        if project is None:
            raise ToolError("PROJECT_NOT_FOUND: No matching or active project is registered.")
        try:
            res = await project_service.read_file(project.id, rel_path=path)
        except PathSecurityError as exc:
            raise ToolError(redactor.redact(f"PATH_SECURITY_ERROR: {exc}")) from exc
        except FileNotFoundError as exc:
            raise ToolError(redactor.redact(f"FILE_NOT_FOUND: {exc}")) from exc
        return dict(redactor.redact_obj(res.model_dump(mode="json")))

    @server.tool(
        name="skills_list",
        description="List YAML headers of available .agents/skills/ (Progressive Disclosure Phase 1).",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def skills_list_tool() -> list[dict[str, Any]]:
        headers = await skill_loader.sync_and_list_headers()
        return [dict(redactor.redact_obj(h.model_dump(mode="json"))) for h in headers]

    @server.tool(
        name="skills_get",
        description="Load full SKILL.md and reference/script paths (Phase 2/3 Progressive Disclosure).",
        annotations=_READ_ONLY_ANNOTATIONS,
    )
    async def skills_get_tool(
        skill_name: str,
        reference_path: str | None = None,
    ) -> dict[str, Any]:
        try:
            detail = await skill_loader.load_skill(skill_name)
        except SkillValidationError as exc:
            raise ToolError(redactor.redact(f"SKILL_VALIDATION_ERROR: {exc}")) from exc
        if detail is None:
            raise ToolError(f"SKILL_NOT_FOUND: Skill {skill_name!r} does not exist.")
        result = detail.model_dump(mode="json")
        if reference_path:
            try:
                result["loaded_reference"] = {
                    "rel_path": reference_path,
                    "content": skill_loader.read_reference(skill_name, reference_path),
                }
            except (PathSecurityError, FileNotFoundError) as exc:
                raise ToolError(redactor.redact(f"REFERENCE_ERROR: {exc}")) from exc
        return dict(redactor.redact_obj(result))

    return server


def create_local_mcp_bundle(
    *,
    obsidian_search: ObsidianSearchService,
    project_service: ProjectService,
    skill_loader: SkillLoaderService,
    redactor: SecretRedactor,
) -> LocalMcpBundle:
    """Create local MCPServer + StreamableHTTPSessionManager mounted on FastAPI /mcp."""
    mcp_server = build_local_mcp_server(
        obsidian_search=obsidian_search,
        project_service=project_service,
        skill_loader=skill_loader,
        redactor=redactor,
    )
    # GatewaySecurityMiddleware already enforces Host, Origin, and per-boot Bearer auth.
    session_manager = StreamableHTTPSessionManager(
        app=mcp_server._lowlevel_server,
        json_response=True,
        stateless=False,
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    asgi_app = StreamableHTTPASGIApp(session_manager)
    return LocalMcpBundle(
        mcp_server=mcp_server,
        session_manager=session_manager,
        asgi_app=asgi_app,
    )


async def describe_local_mcp_server(
    *,
    mcp_server: MCPServer,
    settings: AppSettings,
) -> LocalMcpServerInfo:
    """Return connection endpoints, tool schemas, and safe client snippets (never exposing token)."""
    raw_tools = await mcp_server.list_tools()
    tools = [
        McpToolInfo(
            name=t.name,
            description=t.description or "",
            input_schema=dict(t.input_schema or {}),
            is_mutating=False,
        )
        for t in raw_tools
    ]
    http_endpoint = f"http://{settings.host}:{settings.port}/mcp"
    stdio_cmd = sys.executable
    stdio_args = ["-m", "app.mcp.stdio_server", "--data-dir", str(settings.data_dir)]

    antigravity_snippet = (
        '{\n'
        '  "mcpServers": {\n'
        '    "omniai-hub": {\n'
        f'      "serverUrl": "{http_endpoint}",\n'
        '      "headers": {\n'
        '        "Authorization": "Bearer <OMNIAI_HUB_TOKEN>"\n'
        '      }\n'
        '    }\n'
        '  }\n'
        '}'
    )
    codex_snippet = (
        "[mcp_servers.omniai_hub]\n"
        f'command = "{stdio_cmd.replace(chr(92), "/")}"\n'
        f'args = ["-m", "app.mcp.stdio_server", "--data-dir", "{str(settings.data_dir).replace(chr(92), "/")}"]\n'
        'env = { PYTHONUTF8 = "1" }'
    )
    stdio_json_snippet = (
        '{\n'
        '  "mcpServers": {\n'
        '    "omniai-hub": {\n'
        f'      "command": "{stdio_cmd.replace(chr(92), "/")}",\n'
        f'      "args": ["-m", "app.mcp.stdio_server", "--data-dir", "{str(settings.data_dir).replace(chr(92), "/")}"],\n'
        '      "env": {\n'
        '        "PYTHONUTF8": "1"\n'
        '      }\n'
        '    }\n'
        '  }\n'
        '}'
    )

    return LocalMcpServerInfo(
        http_endpoint=http_endpoint,
        stdio_command=stdio_cmd,
        stdio_args=stdio_args,
        tools=tools,
        client_snippets={
            "antigravity_http": antigravity_snippet,
            "codex_toml": codex_snippet,
            "stdio_json": stdio_json_snippet,
        },
    )
