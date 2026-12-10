"""FastAPI application factory, lifespan manager, error handlers, and CLI entrypoint."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app import __version__
from app.api.deps import AppContainer
from app.api.middleware import GatewaySecurityMiddleware
from app.api.routes_approvals import router as approvals_router
from app.api.routes_auth import router as auth_router
from app.api.routes_chat import router as chat_router
from app.api.routes_conversations import router as conversations_router
from app.api.routes_gateway_keys import router as gateway_keys_router
from app.api.routes_handoff import router as handoff_router
from app.api.routes_mcp import router as mcp_router
from app.api.routes_media import router as media_router
from app.api.routes_memory import router as memory_router
from app.api.routes_openai_compat import router as openai_compat_router
from app.api.routes_orchestrator import router as orchestrator_router
from app.api.routes_pipelines import router as pipelines_router
from app.api.routes_projects import router as projects_router
from app.api.routes_providers import router as providers_router
from app.api.routes_skills import router as skills_router
from app.api.routes_system import router as system_router
from app.api.routes_terminal import router as terminal_router
from app.api.routes_web_bridge import router as web_bridge_router
from app.api.ws_hub import WsHub, ws_router
from app.core.approvals import ApprovalService
from app.core.config import AppSettings, load_settings
from app.core.database import AuditLogger, DatabaseManager
from app.core.device_auth import DeviceAuthService
from app.core.gateway_keys import GatewayKeyService
from app.core.guardrails import GuardrailsEngine
from app.core.logging import configure_logging, shutdown_logging
from app.core.models import AuditSeverity, Contour, ErrorResponse
from app.core.security import KeyringBackendProtocol, SecretRedactor, SecretVault
from app.core.yaml_loader import (
    load_guardrails_config,
    load_providers_config,
    load_routing_matrix_config,
)
from app.handoff.service import HandoffService
from app.mcp.client_manager import McpClientManager
from app.mcp.server import create_stage7b_local_mcp_bundle
from app.memory.context_builder import ContextBuilder
from app.memory.obsidian_indexer import ObsidianIndexerService
from app.memory.obsidian_search import ObsidianSearchService
from app.network.geo_drift import GeoDriftChecker
from app.network.proxy_router import ProxyRouter
from app.orchestrator.cli_runner import CliRunnerService
from app.orchestrator.dag_planner import DagPlannerService
from app.orchestrator.engine import OrchestratorEngine
from app.orchestrator.worktree_manager import WorktreeManager
from app.pipelines.adapters import PipelineAdapterHub
from app.pipelines.artifact_store import ArtifactStoreService
from app.pipelines.registry import PipelineRegistry
from app.pipelines.runner import PipelineRunnerService
from app.projects.project_service import ProjectService
from app.providers.base import ProviderAdapter
from app.providers.catalog_sync import ModelCatalogSync
from app.providers.circuit_breaker import CircuitBreakerService
from app.providers.direct_api import DirectApiAdapter
from app.providers.local_runtime import LocalRuntimeAdapter
from app.providers.mock_adapter import MockProviderAdapter
from app.providers.quota_ledger import QuotaLedgerService
from app.providers.registry import ProviderRegistryService
from app.router.stage1_router import Stage1Router
from app.services.media_transcriber import MediaTranscriberService
from app.services.translator import (
    ExternalTranslatorProvider,
    PromptTranslatorService,
    TranslatorConfigState,
    TranslatorEngine,
)
from app.skills.skill_loader import SkillLoaderService
from app.web_bridge.adapter_loader import WebAdapterLoader
from app.web_bridge.arbiter import ChannelArbiter, WebBridgeProviderAdapter
from app.web_bridge.extension_transport import ExtensionWebBridgeTransport
from app.web_bridge.playwright_worker import PlaywrightWebBridgeWorker

logger = logging.getLogger("omniai.main")


class _LocalMcpRouteApp:
    """ASGI wrapper delegating /mcp HTTP requests to the lifespan-bound Streamable HTTP manager."""

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        app = scope.get("app")
        container = getattr(getattr(app, "state", None), "container", None)
        if container is None:
            raise RuntimeError("Backend container not initialized")
        await container.local_mcp_bundle.asgi_app(scope, receive, send)


def _write_dev_session_file(settings: AppSettings) -> Path:
    session_path = settings.effective_run_dir / "dev-session.json"
    session_path.parent.mkdir(parents=True, exist_ok=True)
    advertise_host = "127.0.0.1" if settings.host in {"0.0.0.0", "::", "[::]"} else settings.host
    payload = {
        "host": advertise_host,
        "port": settings.port,
        "token": settings.boot_session_token,
        "mode": settings.mode,
        "pid": os.getpid(),
    }
    session_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return session_path


def create_app(
    settings: AppSettings | None = None,
    *,
    keyring_backend: KeyringBackendProtocol | None = None,
    proxy_transport_factory: Any | None = None,
    geo_check_endpoint_override: str | None = None,
    skills_dir_override: Path | None = None,
    obsidian_debounce_sec: float = 0.75,
    auto_catalog_sync_on_boot: bool | None = None,
) -> FastAPI:
    """Create configured FastAPI application with strict lifespan isolation."""
    resolved_settings = settings or load_settings(argv=[])

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved_settings.ensure_directories()
        redactor = SecretRedactor()
        redactor.register_secret(resolved_settings.boot_session_token, hint="boot_token")
        configure_logging(resolved_settings.effective_logs_dir, redactor)

        providers_cfg = load_providers_config(resolved_settings)
        routing_matrix_cfg = load_routing_matrix_config(resolved_settings)
        guardrails_cfg = load_guardrails_config(resolved_settings)
        redactor.set_patterns(
            [(p.name, p.regex) for p in guardrails_cfg.redaction_patterns]
        )

        vault = SecretVault(
            redactor=redactor,
            backend=keyring_backend,
            fallback_vault_path=resolved_settings.data_dir / "secrets.vault.enc",
        )
        schema_sql = resolved_settings.repo_root / "schemas" / "database.sql"
        db = DatabaseManager(
            db_path=resolved_settings.effective_db_path,
            schema_sql_path=schema_sql,
        )
        await db.initialize()
        await db.seed_registry(providers_cfg, include_mock=resolved_settings.is_mock_enabled)

        audit = AuditLogger(db=db, redactor=redactor)
        device_auth = DeviceAuthService(
            db=db,
            audit=audit,
            allow_tunnel=resolved_settings.allow_tunnel,
            port=resolved_settings.port,
        )
        await device_auth.ensure_tunnel_boot_state()
        gateway_keys = GatewayKeyService(
            db=db,
            audit=audit,
            redactor=redactor,
        )
        ws_hub = WsHub(redactor=redactor)
        proxy_router = ProxyRouter(
            db=db,
            vault=vault,
            redactor=redactor,
            transport_factory=proxy_transport_factory,
            audit=audit,
        )
        geo_endpoint = (
            geo_check_endpoint_override
            or os.environ.get("OMNIAI_GEO_CHECK_ENDPOINT")
            or providers_cfg.defaults.geo_check_endpoint
        )
        geo_checker = GeoDriftChecker(
            db=db,
            proxy_router=proxy_router,
            audit=audit,
            geo_check_endpoint=geo_endpoint,
            ws_emit=ws_hub.broadcast,
        )
        circuit_breaker = CircuitBreakerService(
            db=db,
            audit=audit,
            redactor=redactor,
            ws_emit=ws_hub.broadcast,
        )
        quota_ledger = QuotaLedgerService(
            db=db,
            fx_usd_rub=providers_cfg.defaults.fx_usd_rub,
            ws_emit=ws_hub.broadcast,
            vault=vault,
        )

        adapters: dict[str, ProviderAdapter] = {
            "mock": MockProviderAdapter(),
            Contour.DIRECT_API.value: DirectApiAdapter(
                db=db,
                proxy_router=proxy_router,
                geo_checker=geo_checker,
                vault=vault,
                redactor=redactor,
                circuit_breaker=circuit_breaker,
                quota_ledger=quota_ledger,
            ),
            Contour.LOCAL_RUNTIME.value: LocalRuntimeAdapter(proxy_router=proxy_router),
        }
        registry = ProviderRegistryService(
            db=db,
            vault=vault,
            redactor=redactor,
            audit=audit,
            circuit_breaker=circuit_breaker,
            adapters=adapters,
        )
        await registry.preload_secrets_into_redactor()
        catalog_sync = ModelCatalogSync(
            db=db,
            proxy_router=proxy_router,
            vault=vault,
            redactor=redactor,
            audit=audit,
            registry=registry,
            quota_ledger=quota_ledger,
        )

        skill_loader = SkillLoaderService(
            db=db,
            repo_root=resolved_settings.repo_root,
            workspace_skills_dir=skills_dir_override,
            scan_global=skills_dir_override is None,
        )
        project_service = ProjectService(
            db=db,
            repo_root=resolved_settings.repo_root,
            skill_loader=skill_loader,
            audit=audit,
            running_repo_root=resolved_settings.repo_root,
        )
        await project_service.ensure_default_project()
        await skill_loader.sync_and_list_headers()

        stage1_router = Stage1Router(
            db=db,
            registry=registry,
            circuit_breaker=circuit_breaker,
            quota_ledger=quota_ledger,
            geo_checker=geo_checker,
            matrix=routing_matrix_cfg,
            enable_mock=resolved_settings.is_mock_enabled,
            skill_loader=skill_loader,
            project_service=project_service,
        )

        obsidian_indexer = ObsidianIndexerService(
            db=db,
            settings=resolved_settings,
            audit=audit,
            ws_emit=ws_hub.broadcast,
            debounce_sec=obsidian_debounce_sec,
        )
        obsidian_search = ObsidianSearchService(db=db, indexer=obsidian_indexer)
        context_builder = ContextBuilder(
            project_service=project_service,
            skill_loader=skill_loader,
            obsidian_search=obsidian_search,
            redactor=redactor,
        )
        guardrails_engine = GuardrailsEngine(guardrails_cfg)
        approval_service = ApprovalService(
            db=db,
            audit=audit,
            redactor=redactor,
            ws_emit=ws_hub.broadcast,
        )
        local_mcp_bundle = create_stage7b_local_mcp_bundle(
            obsidian_search=obsidian_search,
            project_service=project_service,
            skill_loader=skill_loader,
            redactor=redactor,
            audit=audit,
            stage1_router=stage1_router,
            registry=registry,
            circuit_breaker=circuit_breaker,
            quota_ledger=quota_ledger,
            settings=resolved_settings,
        )
        mcp_client_manager = McpClientManager(
            db=db,
            settings=resolved_settings,
            vault=vault,
            redactor=redactor,
            audit=audit,
            guardrails=guardrails_engine,
            approvals=approval_service,
            local_mcp_server=local_mcp_bundle.mcp_server,
        )
        await mcp_client_manager.ensure_local_server_registered()
        await mcp_client_manager.preload_secrets()

        dag_planner = DagPlannerService(
            repo_root=resolved_settings.repo_root,
            shared_forbidden_paths=guardrails_cfg.worker_forbidden_shared_paths,
        )
        worktree_manager = WorktreeManager(
            db=db,
            audit=audit,
            redactor=redactor,
            worktree_base_dir=resolved_settings.effective_worktree_dir,
            shared_forbidden_paths=guardrails_cfg.worker_forbidden_shared_paths,
        )
        with suppress(Exception):
            await worktree_manager.prune_orphaned_worktrees()
        cli_runner = CliRunnerService(
            redactor=redactor,
            vault=vault,
            proxy_router=proxy_router,
            guardrails=guardrails_engine,
            ws_emit=ws_hub.broadcast,
        )
        orchestrator_engine = OrchestratorEngine(
            db=db,
            audit=audit,
            redactor=redactor,
            project_service=project_service,
            registry=registry,
            approval_service=approval_service,
            dag_planner=dag_planner,
            worktree_manager=worktree_manager,
            cli_runner=cli_runner,
            ws_emit=ws_hub.broadcast,
            running_repo_root=resolved_settings.repo_root,
            obsidian_search=obsidian_search,
        )

        pipeline_registry = PipelineRegistry(
            repo_root=resolved_settings.repo_root,
            extra_pipelines_dir=resolved_settings.data_dir / "pipelines",
        )
        artifact_store = ArtifactStoreService(
            db=db,
            audit=audit,
            artifacts_dir=resolved_settings.effective_artifacts_dir,
            protected_paths=guardrails_cfg.protected_paths,
            obsidian_indexer=obsidian_indexer,
        )
        adapter_hub = PipelineAdapterHub(
            vault=vault,
            artifacts_dir=resolved_settings.effective_artifacts_dir,
            obsidian_search=obsidian_search,
        )
        pipeline_runner = PipelineRunnerService(
            db=db,
            audit=audit,
            redactor=redactor,
            registry=pipeline_registry,
            artifact_store=artifact_store,
            adapter_hub=adapter_hub,
            project_service=project_service,
            ws_emit=ws_hub.broadcast,
            fx_usd_rub=providers_cfg.defaults.fx_usd_rub,
        )
        handoff_service = HandoffService(
            db=db,
            vault=vault,
            redactor=redactor,
            audit=audit,
            ws_emit=ws_hub.broadcast,
            obsidian_indexer=obsidian_indexer,
            configured_pinned_extension_id=resolved_settings.pinned_extension_id,
            protected_paths=guardrails_cfg.protected_paths,
        )
        await handoff_service.load_allowed_extensions()
        pipeline_runner.set_handoff_service(handoff_service)
        handoff_service.set_pipeline_completion_callback(
            lambda r_id, s_id, res: pipeline_runner.complete_handoff_stage(
                run_id=r_id,
                session_id=s_id,
                result=res,
            )
        )

        web_adapter_loader = WebAdapterLoader(
            db=db,
            repo_root=resolved_settings.repo_root,
            audit=audit,
        )
        await web_adapter_loader.sync_builtin_adapters()
        extension_transport = ExtensionWebBridgeTransport(handoff_service=handoff_service)
        playwright_worker = PlaywrightWebBridgeWorker(
            default_user_data_dir=resolved_settings.data_dir / "browser_profile"
        )
        channel_arbiter = ChannelArbiter(
            db=db,
            loader=web_adapter_loader,
            extension_transport=extension_transport,
            playwright_worker=playwright_worker,
            audit=audit,
            redactor=redactor,
            ws_emit=ws_hub.broadcast,
        )
        web_bridge_adapter = WebBridgeProviderAdapter(
            arbiter=channel_arbiter,
            redactor=redactor,
            audit=audit,
        )
        registry.register_adapter(Contour.WEB_HANDOFF.value, web_bridge_adapter)
        stage1_router.set_channel_arbiter(channel_arbiter)

        translator_service = PromptTranslatorService(
            initial_config=TranslatorConfigState(
                enabled=resolved_settings.translator_enabled,
                engine=TranslatorEngine(resolved_settings.translator_engine),
                external_provider=ExternalTranslatorProvider(
                    resolved_settings.translator_external_provider
                ),
                round_trip=resolved_settings.translator_round_trip,
            ),
            vault=vault,
            redactor=redactor,
            on_persist_config=lambda cfg: resolved_settings.persist_translator_config(
                enabled=cfg.enabled,
                engine="offline_cpu" if cfg.engine == TranslatorEngine.OFFLINE_CPU else "external",
                external_provider="yandex"
                if cfg.external_provider == ExternalTranslatorProvider.YANDEX
                else "google",
                round_trip=cfg.round_trip,
            ),
        )
        media_transcriber = MediaTranscriberService(
            db=db,
            vault=vault,
            redactor=redactor,
            proxy_router=proxy_router,
            project_service=project_service,
            enable_mock=resolved_settings.is_mock_enabled,
        )

        obsidian_boot_task: asyncio.Task[Any] | None = None
        if obsidian_indexer.vault_path is not None:
            await obsidian_indexer.start_watcher()
            obsidian_boot_task = asyncio.create_task(obsidian_indexer.reindex_all(full=False))

        should_boot_sync_catalog = (
            auto_catalog_sync_on_boot
            if auto_catalog_sync_on_boot is not None
            else (proxy_transport_factory is None and not os.environ.get("PYTEST_CURRENT_TEST"))
        )
        catalog_boot_task: asyncio.Task[Any] | None = None
        if should_boot_sync_catalog:
            catalog_boot_task = asyncio.create_task(
                catalog_sync.maybe_sync_if_stale(max_age_hours=6.0)
            )

        dev_session_path: Path | None = None
        if resolved_settings.mode == "dev":
            dev_session_path = _write_dev_session_file(resolved_settings)

        container = AppContainer(
            settings=resolved_settings,
            started_monotonic=time.monotonic(),
            redactor=redactor,
            vault=vault,
            db=db,
            audit=audit,
            proxy_router=proxy_router,
            geo_checker=geo_checker,
            circuit_breaker=circuit_breaker,
            quota_ledger=quota_ledger,
            registry=registry,
            catalog_sync=catalog_sync,
            router=stage1_router,
            ws_hub=ws_hub,
            obsidian_indexer=obsidian_indexer,
            obsidian_search=obsidian_search,
            skill_loader=skill_loader,
            project_service=project_service,
            context_builder=context_builder,
            guardrails_engine=guardrails_engine,
            approval_service=approval_service,
            local_mcp_bundle=local_mcp_bundle,
            mcp_client_manager=mcp_client_manager,
            dag_planner=dag_planner,
            worktree_manager=worktree_manager,
            cli_runner=cli_runner,
            orchestrator_engine=orchestrator_engine,
            pipeline_registry=pipeline_registry,
            artifact_store=artifact_store,
            pipeline_runner=pipeline_runner,
            handoff_service=handoff_service,
            web_adapter_loader=web_adapter_loader,
            extension_transport=extension_transport,
            playwright_worker=playwright_worker,
            channel_arbiter=channel_arbiter,
            web_bridge_adapter=web_bridge_adapter,
            device_auth=device_auth,
            gateway_keys=gateway_keys,
            translator_service=translator_service,
            media_transcriber=media_transcriber,
            providers_cfg=providers_cfg,
            routing_matrix_cfg=routing_matrix_cfg,
            guardrails_cfg=guardrails_cfg,
            dev_session_file_written=dev_session_path is not None,
        )
        app.state.container = container

        await audit.log_event(
            event_type="APP_BOOT",
            actor="system",
            severity=AuditSeverity.INFO,
            payload={
                "version": __version__,
                "mode": resolved_settings.mode,
                "host": resolved_settings.host,
                "port": resolved_settings.port,
                "mock_enabled": resolved_settings.is_mock_enabled,
                "sqlite_vec_available": db.sqlite_vec_available,
            },
        )
        logger.info(
            "OmniAI Hub gateway booted on %s:%s (mode=%s)",
            resolved_settings.host,
            resolved_settings.port,
            resolved_settings.mode,
            extra={"event": "app_boot"},
        )

        try:
            async with local_mcp_bundle.session_manager.run():
                yield
        finally:
            if catalog_boot_task is not None and not catalog_boot_task.done():
                catalog_boot_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await catalog_boot_task
            if obsidian_boot_task is not None and not obsidian_boot_task.done():
                obsidian_boot_task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await obsidian_boot_task
            await pipeline_runner.shutdown()
            await handoff_service.shutdown()
            await orchestrator_engine.shutdown()
            await obsidian_indexer.stop_watcher()
            await ws_hub.shutdown()
            await proxy_router.aclose()
            if dev_session_path is not None and dev_session_path.exists():
                with suppress(OSError):
                    dev_session_path.unlink()
            shutdown_logging()

    app = FastAPI(
        title="OmniAI Hub Local Gateway API",
        version=__version__,
        docs_url="/docs" if resolved_settings.mode == "dev" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(GatewaySecurityMiddleware)

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "error_code" in exc.detail:
            err = ErrorResponse(
                error_code=str(exc.detail["error_code"]),
                message=str(exc.detail.get("message", "Request error")),
                details=exc.detail.get("details"),
            )
        else:
            err = ErrorResponse(
                error_code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
            )
        return JSONResponse(status_code=exc.status_code, content=err.model_dump())

    app.include_router(system_router)
    app.include_router(auth_router)
    app.include_router(projects_router)
    app.include_router(terminal_router)
    app.include_router(memory_router)
    app.include_router(skills_router)
    app.include_router(mcp_router)
    app.include_router(approvals_router)
    app.include_router(conversations_router)
    app.include_router(providers_router)
    app.include_router(chat_router)
    app.include_router(orchestrator_router)
    app.include_router(pipelines_router)
    app.include_router(media_router)
    app.include_router(handoff_router)
    app.include_router(web_bridge_router)
    app.include_router(gateway_keys_router)
    app.include_router(openai_compat_router)
    app.include_router(ws_router)
    app.router.routes.append(Route("/mcp", endpoint=_LocalMcpRouteApp()))
    return app


def cli_main() -> None:
    """Run local FastAPI gateway via uvicorn."""
    settings = load_settings(argv=sys.argv[1:])
    app = create_app(settings=settings)
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info" if settings.mode == "dev" else "warning",
    )


if __name__ == "__main__":
    cli_main()
