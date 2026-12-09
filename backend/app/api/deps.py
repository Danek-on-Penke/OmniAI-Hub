"""Dependency container shared across FastAPI routes, middleware, and WebSocket hub."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, cast

from fastapi import Depends, HTTPException, Request, WebSocket

if TYPE_CHECKING:
    from app.api.ws_hub import WsHub
    from app.core.approvals import ApprovalService
    from app.core.config import AppSettings
    from app.core.database import AuditLogger, DatabaseManager
    from app.core.device_auth import DeviceAuthService
    from app.core.gateway_keys import GatewayKeyService
    from app.core.guardrails import GuardrailsEngine
    from app.core.models import GuardrailsConfig, ProvidersRegistryConfig, RoutingMatrixConfig
    from app.core.security import SecretRedactor, SecretVault
    from app.handoff.service import HandoffService
    from app.mcp.client_manager import McpClientManager
    from app.mcp.local_server import LocalMcpBundle
    from app.memory.context_builder import ContextBuilder
    from app.memory.obsidian_indexer import ObsidianIndexerService
    from app.memory.obsidian_search import ObsidianSearchService
    from app.network.geo_drift import GeoDriftChecker
    from app.network.proxy_router import ProxyRouter
    from app.orchestrator.cli_runner import CliRunnerService
    from app.orchestrator.dag_planner import DagPlannerService
    from app.orchestrator.engine import OrchestratorEngine
    from app.orchestrator.worktree_manager import WorktreeManager
    from app.pipelines.artifact_store import ArtifactStoreService
    from app.pipelines.registry import PipelineRegistry
    from app.pipelines.runner import PipelineRunnerService
    from app.projects.project_service import ProjectService
    from app.providers.catalog_sync import ModelCatalogSync
    from app.providers.circuit_breaker import CircuitBreakerService
    from app.providers.quota_ledger import QuotaLedgerService
    from app.providers.registry import ProviderRegistryService
    from app.router.stage1_router import Stage1Router
    from app.services.media_transcriber import MediaTranscriberService
    from app.services.translator import PromptTranslatorService
    from app.skills.skill_loader import SkillLoaderService
    from app.web_bridge.adapter_loader import WebAdapterLoader
    from app.web_bridge.arbiter import ChannelArbiter, WebBridgeProviderAdapter
    from app.web_bridge.extension_transport import ExtensionWebBridgeTransport
    from app.web_bridge.playwright_worker import PlaywrightWebBridgeWorker


@dataclass
class AppContainer:
    settings: AppSettings
    started_monotonic: float
    redactor: SecretRedactor
    vault: SecretVault
    db: DatabaseManager
    audit: AuditLogger
    proxy_router: ProxyRouter
    geo_checker: GeoDriftChecker
    circuit_breaker: CircuitBreakerService
    quota_ledger: QuotaLedgerService
    registry: ProviderRegistryService
    catalog_sync: ModelCatalogSync
    router: Stage1Router
    ws_hub: WsHub
    obsidian_indexer: ObsidianIndexerService
    obsidian_search: ObsidianSearchService
    skill_loader: SkillLoaderService
    project_service: ProjectService
    context_builder: ContextBuilder
    guardrails_engine: GuardrailsEngine
    approval_service: ApprovalService
    local_mcp_bundle: LocalMcpBundle
    mcp_client_manager: McpClientManager
    dag_planner: DagPlannerService
    worktree_manager: WorktreeManager
    cli_runner: CliRunnerService
    orchestrator_engine: OrchestratorEngine
    pipeline_registry: PipelineRegistry
    artifact_store: ArtifactStoreService
    pipeline_runner: PipelineRunnerService
    handoff_service: HandoffService
    web_adapter_loader: WebAdapterLoader
    extension_transport: ExtensionWebBridgeTransport
    playwright_worker: PlaywrightWebBridgeWorker
    channel_arbiter: ChannelArbiter
    web_bridge_adapter: WebBridgeProviderAdapter
    device_auth: DeviceAuthService
    gateway_keys: GatewayKeyService
    translator_service: PromptTranslatorService
    media_transcriber: MediaTranscriberService
    providers_cfg: ProvidersRegistryConfig
    routing_matrix_cfg: RoutingMatrixConfig
    guardrails_cfg: GuardrailsConfig
    dev_session_file_written: bool = False


def get_container(request: Request) -> AppContainer:
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise HTTPException(status_code=503, detail="Backend container not initialized")
    return cast("AppContainer", container)


def get_ws_container(websocket: WebSocket) -> AppContainer:
    container = getattr(websocket.app.state, "container", None)
    if container is None:
        raise RuntimeError("Backend container not initialized")
    return cast("AppContainer", container)


ContainerDep = Annotated[AppContainer, Depends(get_container)]
