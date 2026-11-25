"""Stdio MCP Server entrypoint for external CLI agents (`python -m app.mcp.stdio_server`)."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx2
from mcp.client.streamable_http import streamable_http_client
from mcp.server import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
)

from app.core.config import load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.models import ProjectCreateRequest
from app.core.security import SecretRedactor
from app.memory.obsidian_indexer import ObsidianIndexerService
from app.memory.obsidian_search import ObsidianSearchService
from app.projects.project_service import ProjectService
from app.skills.skill_loader import SkillLoaderService
from mcp import ClientSession


def _build_stdio_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omniai-mcp-stdio")
    parser.add_argument("--data-dir", type=str, default=None)
    parser.add_argument("--obsidian-vault", type=str, default=None)
    parser.add_argument("--project-root", type=str, default=None)
    parser.add_argument("--hub-url", type=str, default=None)
    parser.add_argument("--token", type=str, default=None)
    parser.add_argument("--reindex-on-start", action="store_true", default=False)
    return parser


async def _run_http_proxy_stdio(hub_url: str, token: str | None) -> None:
    """Bridge stdio MCP client calls directly to the running OmniAI Hub /mcp endpoint."""
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with (
        httpx2.AsyncClient(
            headers=headers,
            timeout=httpx2.Timeout(30.0, read=300.0),
            trust_env=False,
        ) as http_client,
        streamable_http_client(hub_url, http_client=http_client) as (read_s, write_s),
        ClientSession(read_s, write_s) as remote,
    ):
        await remote.initialize()

        async def handle_list_tools(
            _ctx: ServerRequestContext[Any],
            _params: PaginatedRequestParams | None,
        ) -> ListToolsResult:
            return await remote.list_tools()

        async def handle_call_tool(
            _ctx: ServerRequestContext[Any],
            params: CallToolRequestParams,
        ) -> CallToolResult:
            return await remote.call_tool(params.name, dict(params.arguments or {}))

        proxy = Server(
            "omniai-hub-stdio-proxy",
            on_list_tools=handle_list_tools,
            on_call_tool=handle_call_tool,
        )

        async with stdio_server() as (stdio_read, stdio_write):
            await proxy.run(stdio_read, stdio_write, proxy.create_initialization_options())


async def _run_standalone_stdio(args: argparse.Namespace) -> None:
    """Run Hub MCP Server directly against local SQLite, Obsidian Vault, Skills, and Projects."""
    from app.mcp.local_server import build_local_mcp_server

    argv: list[str] = []
    if args.data_dir:
        argv.extend(["--data-dir", args.data_dir])
    if args.obsidian_vault:
        argv.extend(["--obsidian-vault", args.obsidian_vault])

    settings = load_settings(argv=argv)
    settings.ensure_directories()

    redactor = SecretRedactor()
    schema_sql = settings.repo_root / "schemas" / "database.sql"
    db = DatabaseManager(db_path=settings.effective_db_path, schema_sql_path=schema_sql)
    await db.initialize()
    audit = AuditLogger(db=db, redactor=redactor)

    skill_loader = SkillLoaderService(db=db, repo_root=settings.repo_root)
    project_service = ProjectService(
        db=db,
        repo_root=settings.repo_root,
        skill_loader=skill_loader,
    )
    await project_service.ensure_default_project()

    if args.project_root:
        target_root = Path(args.project_root).resolve(strict=False)
        existing_projects = await project_service.list_projects()
        matched = next(
            (p for p in existing_projects if Path(p.root_path).resolve(strict=False) == target_root),
            None,
        )
        if matched is None:
            matched = await project_service.create_project(
                ProjectCreateRequest(name=target_root.name or "workspace", root_path=str(target_root))
            )
        await project_service.activate_project(matched.id)

    await skill_loader.sync_and_list_headers()

    obsidian_indexer = ObsidianIndexerService(
        db=db,
        settings=settings,
        audit=audit,
    )
    if args.reindex_on_start and obsidian_indexer.vault_path is not None:
        await obsidian_indexer.reindex_all(full=False)

    obsidian_search = ObsidianSearchService(db=db, indexer=obsidian_indexer)
    mcp_server = build_local_mcp_server(
        obsidian_search=obsidian_search,
        project_service=project_service,
        skill_loader=skill_loader,
        redactor=redactor,
    )
    await mcp_server.run_stdio_async()


async def async_main(argv: Sequence[str] | None = None) -> None:
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    parser = _build_stdio_parser()
    args, _unknown = parser.parse_known_args(list(argv) if argv is not None else sys.argv[1:])
    hub_url = args.hub_url or os.environ.get("OMNIAI_HUB_URL")
    token = args.token or os.environ.get("OMNIAI_HUB_TOKEN")

    if hub_url:
        await _run_http_proxy_stdio(hub_url.strip(), token.strip() if token else None)
    else:
        await _run_standalone_stdio(args)


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
