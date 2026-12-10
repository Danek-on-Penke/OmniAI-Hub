"""Canonical Pydantic v2 models and enums strictly aligned with AGENTS.md and schemas/."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    """Return canonical ISO-8601 UTC timestamp with millisecond precision."""
    return datetime.now(tz=UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Canonical Enums (AGENTS.md Section 2.1)
# ---------------------------------------------------------------------------


class Contour(StrEnum):
    DIRECT_API = "direct_api"
    LOCAL_RUNTIME = "local_runtime"
    CLI_AGENT_BRIDGE = "cli_agent_bridge"
    WEB_HANDOFF = "web_handoff"


class ProxyPolicy(StrEnum):
    DIRECT = "DIRECT"
    STATIC_PINNED_PROXY = "STATIC_PINNED_PROXY"
    PROXY_POOL = "PROXY_POOL"


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CostTier(StrEnum):
    LOCAL_FREE = "local_free"
    SUBSCRIPTION = "subscription"
    CHEAP_API = "cheap_api"
    FLAGSHIP_API = "flagship_api"


class ExecutionMode(StrEnum):
    DIRECT_CHAT = "direct_chat"
    SINGLE_CLI_AGENT = "single_cli_agent"
    MULTI_AGENT_ORCHESTRATOR = "multi_agent_orchestrator"
    SPECIALIZED_PIPELINE = "specialized_pipeline"
    WEB_HANDOFF = "web_handoff"


class GuardrailDecision(StrEnum):
    AUTO_ALLOW = "AUTO_ALLOW"
    ASK_USER = "ASK_USER"
    HARD_DENY = "HARD_DENY"


class ProviderHealth(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    GEO_BLOCKED = "GEO_BLOCKED"


class QuotaMode(StrEnum):
    EXACT_API = "exact_api"
    HEURISTIC_WINDOW = "heuristic_window"
    UNLIMITED_LOCAL = "unlimited_local"


class CostPreference(StrEnum):
    ECO_FIRST = "eco_first"
    BALANCED = "balanced"
    QUALITY_FIRST = "quality_first"
    LOCAL_ONLY = "local_only"


class BlockId(StrEnum):
    I = "I"  # noqa: E741
    II = "II"
    III = "III"
    IV = "IV"
    V = "V"
    VI = "VI"


class AuditSeverity(StrEnum):
    INFO = "INFO"
    WARN = "WARN"
    SECURITY_BLOCK = "SECURITY_BLOCK"
    ERROR = "ERROR"


class TriageSource(StrEnum):
    LLM_TRIAGE = "llm_triage"
    HEURISTIC_FALLBACK = "heuristic_fallback"
    MANUAL_OVERRIDE = "manual_override"


class WsDirection(StrEnum):
    SERVER_TO_CLIENT = "server_to_client"
    CLIENT_TO_SERVER = "client_to_server"
    BIDIRECTIONAL = "bidirectional"


class WsEventType(StrEnum):
    CHAT_DELTA = "chat.delta"
    CHAT_RECEIPT = "chat.receipt"
    CHAT_COMPLETED = "chat.completed"
    PTY_OUTPUT = "pty.output"
    PTY_RESIZE = "pty.resize"
    PTY_INPUT = "pty.input"
    PTY_EXIT = "pty.exit"
    DAG_STATUS = "dag.status"
    DAG_TASK_UPDATE = "dag.task_update"
    QUOTA_UPDATED = "quota.updated"
    CIRCUIT_CHANGED = "circuit.changed"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    PIPELINE_STAGE_UPDATE = "pipeline.stage_update"
    HANDOFF_DISPATCH = "handoff.dispatch"
    HANDOFF_CAPTURE = "handoff.capture"
    HANDOFF_STATUS = "handoff.status"
    WEB_BRIDGE_EXECUTE = "web_bridge.execute"
    WEB_BRIDGE_CHUNK = "web_bridge.chunk"
    WEB_BRIDGE_STATUS = "web_bridge.status"
    WEB_BRIDGE_COMPLETED = "web_bridge.completed"
    WEB_BRIDGE_CHALLENGE = "web_bridge.challenge"
    WEB_BRIDGE_OPEN_TAB = "web_bridge.open_tab"
    OBSIDIAN_INDEX_PROGRESS = "obsidian.index_progress"
    SYSTEM_ERROR = "system.error"


class ObsidianSyncStatus(StrEnum):
    IDLE = "IDLE"
    SCANNING = "SCANNING"
    EMBEDDING = "EMBEDDING"
    ERROR = "ERROR"


class ObsidianEmbeddingMode(StrEnum):
    LOCAL_DETERMINISTIC = "local_deterministic"
    OLLAMA = "ollama"
    FTS_ONLY = "fts_only"


class McpDirection(StrEnum):
    CLIENT = "client"
    LOCAL_SERVER = "local_server"


class McpTransport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"
    STREAMABLE_HTTP = "streamable_http"
    SSE = "sse"


class McpHealthStatus(StrEnum):
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"


class ApprovalType(StrEnum):
    DAG_PLAN = "DAG_PLAN"
    GUARDRAIL_COMMAND = "GUARDRAIL_COMMAND"
    MERGE_WORKTREE = "MERGE_WORKTREE"
    ESCALATION_OVERRIDE = "ESCALATION_OVERRIDE"
    HANDOFF_SUBMIT = "HANDOFF_SUBMIT"


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class OrchestratorRunStatus(StrEnum):
    PLANNING = "PLANNING"
    AWAITING_PLAN_APPROVAL = "AWAITING_PLAN_APPROVAL"
    CONTRACT_FREEZING = "CONTRACT_FREEZING"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    AWAITING_MERGE_APPROVAL = "AWAITING_MERGE_APPROVAL"
    MERGING = "MERGING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ROLLED_BACK = "ROLLED_BACK"
    CANCELLED = "CANCELLED"


class DagTaskStatus(StrEnum):
    PENDING = "PENDING"
    BLOCKED = "BLOCKED"
    WORKTREE_READY = "WORKTREE_READY"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    SELF_HEALING = "SELF_HEALING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ESCALATED = "ESCALATED"
    SKIPPED = "SKIPPED"


class WorktreeStatus(StrEnum):
    ACTIVE = "ACTIVE"
    MERGED = "MERGED"
    PRUNED = "PRUNED"
    PENDING_CLEANUP = "PENDING_CLEANUP"
    FAILED = "FAILED"


class ArtifactType(StrEnum):
    MARKDOWN = "markdown"
    HTML = "html"
    AUDIO = "audio"
    IMAGE = "image"
    VIDEO = "video"
    MODEL_3D = "3d_model"
    PDF = "pdf"
    PPTX = "pptx"
    JSON = "json"
    STEMS_BUNDLE = "stems_bundle"


class PipelineRunStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    AWAITING_HANDOFF = "AWAITING_HANDOFF"
    QUALITY_GATE_FAILED = "QUALITY_GATE_FAILED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PipelineStageType(StrEnum):
    LLM_CALL = "llm_call"
    OBSIDIAN_RAG = "obsidian_rag"
    SKILL_APPLY = "skill_apply"
    LOCAL_TOOL = "local_tool"
    MEDIA_API = "media_api"
    WEB_HANDOFF = "web_handoff"
    TRANSFORM = "transform"
    QUALITY_GATE = "quality_gate"


class HandoffSessionStatus(StrEnum):
    CREATED = "CREATED"
    DISPATCHED = "DISPATCHED"
    INJECTED = "INJECTED"
    AWAITING_USER_ACTION = "AWAITING_USER_ACTION"
    CAPTURED = "CAPTURED"
    COMPLETED = "COMPLETED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class HandoffTargetSite(StrEnum):
    CLAUDE_FREE = "claude_free"
    GAMMA = "gamma"
    ALICE_AI = "alice_ai"
    SUNO = "suno"


class HandoffReturnFormat(StrEnum):
    MARKDOWN = "markdown"
    AUDIO_URL = "audio_url"
    PRESENTATION_URL = "presentation_url"
    FILE_DOWNLOAD = "file_download"


class HandoffClipAction(StrEnum):
    SAVE_TO_OBSIDIAN = "save_to_obsidian"
    SEND_TO_CHAT = "send_to_chat"
    RUN_PIPELINE = "run_pipeline"


# ---------------------------------------------------------------------------
# YAML Config Models (providers.schema.json, routing-matrix.schema.json, guardrails.schema.json)
# ---------------------------------------------------------------------------


class ProvidersDefaultsConfig(BaseModel):
    fx_usd_rub: float = Field(default=98.5, gt=0)
    daily_budget_usd: float = Field(default=10.0, ge=0)
    monthly_budget_usd: float = Field(default=150.0, ge=0)
    geo_check_endpoint: str = "https://ipinfo.io/json"


class ProxyPoolNodeConfig(BaseModel):
    scheme: Literal["socks5h", "http", "https"]
    host: str
    port: int = Field(ge=1, le=65535)
    credential_ref: str | None = None
    expected_country: str | None = None


class ProxyProfileConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    proxy_policy: ProxyPolicy
    scheme: Literal["socks5h", "http", "https", "none"] | None = None
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    credential_ref: str | None = None
    expected_country: str | None = None
    expected_ip_cidr: str | None = None
    geo_check_ttl_sec: int = Field(default=300, ge=30)
    pool_nodes: list[ProxyPoolNodeConfig] = Field(default_factory=list)


class CircuitBreakerConfig(BaseModel):
    failure_threshold: int = Field(default=3, ge=1)
    base_cooldown_sec: int = Field(default=60, ge=5)
    max_cooldown_sec: int = Field(default=1800, ge=60)


class QuotaWindowConfig(BaseModel):
    window_name: str
    window_seconds: int = Field(ge=0)
    limit_units: float = Field(ge=0)


class ProviderQuotaConfig(BaseModel):
    quota_mode: QuotaMode
    windows: list[QuotaWindowConfig] = Field(default_factory=list)
    budget_currency: Literal["USD", "RUB", "NONE"] = "USD"
    monthly_budget: float = Field(default=0.0, ge=0)
    quota_exhausted_patterns: list[str] = Field(default_factory=list)


class CliConfig(BaseModel):
    binary: str
    args_template: list[str]
    env_api_key_name: str | None = None
    supports_worktree_cwd: bool = True
    utf8_required: bool = True


class HandoffConfig(BaseModel):
    target_site: Literal["claude_free", "gamma", "alice_ai", "suno"]
    target_url: str
    return_format: Literal["markdown", "audio_url", "presentation_url", "file_download"]


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    display_name: str
    enabled: bool = True
    cost_tier: CostTier
    modalities: list[str]
    context_window: int = Field(default=128000, ge=512)
    max_output_tokens: int = Field(default=8192, ge=128)
    currency: Literal["USD", "RUB", "NONE"] = "USD"
    billing_unit: Literal[
        "per_1m_tokens",
        "per_second",
        "per_image",
        "per_request",
        "subscription_included",
    ] = "per_1m_tokens"
    input_price: float = Field(default=0.0, ge=0)
    output_price: float = Field(default=0.0, ge=0)
    unit_price: float = Field(default=0.0, ge=0)
    role_tags: list[str] = Field(default_factory=list)
    native_language: str | None = None
    origin_country: str | None = None
    supported_categories: list[int] = Field(min_length=1)
    latency_class: Literal[
        "ultra_fast",
        "fast",
        "balanced",
        "slow_reasoning",
        "async_media_job",
    ] = "balanced"


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str
    contour: Contour
    enabled: bool = True
    proxy_policy: ProxyPolicy
    proxy_profile_id: str | None = None
    geo_pin_country: str | None = None
    origin_country: str | None = None
    secret_ref: str | None = None
    base_url: str | None = None
    runtime_endpoint: str | None = None
    timeout_sec: float = Field(default=60.0, ge=1)
    circuit_breaker: CircuitBreakerConfig = Field(default_factory=CircuitBreakerConfig)
    quota: ProviderQuotaConfig
    cli_config: CliConfig | None = None
    handoff_config: HandoffConfig | None = None
    models: list[ModelConfig] = Field(min_length=1)


class ProvidersRegistryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    defaults: ProvidersDefaultsConfig = Field(default_factory=ProvidersDefaultsConfig)
    proxy_profiles: list[ProxyProfileConfig]
    providers: list[ProviderConfig]


class TriageConfig(BaseModel):
    primary_triage_model_id: str
    fallback_triage_model_id: str
    timeout_ms: int = Field(default=1200, ge=200, le=5000)
    target_latency_ms: int = Field(default=500, ge=100, le=2000)


class ComplexityRule(BaseModel):
    min_complexity: int = Field(ge=1, le=5)
    max_complexity: int = Field(ge=1, le=5)
    execution_mode: ExecutionMode
    preferred_targets: list[str] = Field(default_factory=list)


class CategoryRoutingRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: BlockId
    block_slug: str
    category_id: int = Field(ge=1, le=25)
    category_slug: str
    default_execution_mode: ExecutionMode
    default_pipeline_id: str | None = None
    top_targets: list[str] = Field(min_length=1)
    free_local_targets: list[str] = Field(min_length=1)
    fallback_chain: list[str] = Field(min_length=1)
    escalation_targets: list[str] = Field(default_factory=list)
    default_skills: list[str] = Field(default_factory=list)
    complexity_rules: list[ComplexityRule] = Field(default_factory=list)


class RoutingMatrixConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    triage_config: TriageConfig
    categories: list[CategoryRoutingRule] = Field(min_length=25, max_length=25)


class CommandPoliciesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    AUTO_ALLOW: list[str]
    ASK_USER: list[str]
    HARD_DENY: list[str]


class RedactionPatternConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    regex: str


class GuardrailsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    command_policies: CommandPoliciesConfig
    protected_paths: list[str]
    worker_forbidden_shared_paths: list[str]
    redaction_patterns: list[RedactionPatternConfig]


# ---------------------------------------------------------------------------
# API & WebSocket Contract Models (openapi.yaml + ws-events.schema.json)
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    mode: Literal["dev", "prod"]
    uptime_sec: float


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    details: dict[str, Any] | None = None


class TriageOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: BlockId
    category_id: int = Field(ge=1, le=25)
    category_slug: str
    complexity: int = Field(ge=1, le=5)
    needs_web_search: bool
    skills: list[str] = Field(default_factory=list, max_length=5)
    obsidian_queries: list[str] = Field(default_factory=list, max_length=3)
    execution_mode: ExecutionMode
    recommended_pipeline_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning_brief: str = Field(min_length=5, max_length=280)


class ChatPromptRequest(BaseModel):
    conversation_id: str | None = None
    project_id: str | None = None
    prompt: str = Field(min_length=1)
    cost_preference: CostPreference = CostPreference.BALANCED
    explicit_provider_id: str | None = None
    explicit_model_id: str | None = None
    mentioned_files: list[str] = Field(default_factory=list)
    mentioned_obsidian_notes: list[str] = Field(default_factory=list)
    mentioned_skills: list[str] = Field(default_factory=list)
    mentioned_mcp_tools: list[str] = Field(default_factory=list)
    translation_enabled: bool | None = None
    translation_round_trip: bool | None = None
    requires_tools: bool = False
    requires_vision: bool = False


class ObsidianRefItem(BaseModel):
    rel_path: str
    note_title: str
    heading_path: str = ""
    citation: str
    rrf_score: float = 0.0
    snippet: str = ""


class RoutingReceipt(BaseModel):
    id: str
    block_id: BlockId
    category_id: int = Field(ge=1, le=25)
    category_slug: str
    complexity: int = Field(ge=1, le=5)
    execution_mode: ExecutionMode
    triage_source: TriageSource = TriageSource.HEURISTIC_FALLBACK
    triage_latency_ms: int = 0
    fallback_used: bool = False
    fallback_reason: str | None = None
    provider_id: str
    model_id: str
    contour: Contour
    cost_tier: CostTier
    proxy_policy_applied: ProxyPolicy
    egress_country: str | None = None
    activated_skills: list[str] = Field(default_factory=list)
    obsidian_chunks_count: int = 0
    obsidian_refs: list[ObsidianRefItem] = Field(default_factory=list)
    attached_files: list[str] = Field(default_factory=list)
    estimated_cost_usd: float = 0.0
    estimated_cost_rub: float = 0.0
    decision_reason: str
    escalation_targets: list[str] = Field(default_factory=list)
    translation_applied: bool = False
    translation_engine: str | None = None
    translation_provider: str | None = None
    translation_direction: str | None = None
    translation_tokens_saved: int = 0
    translation_round_trip: bool = False
    translation_skipped_reason: str | None = None
    dlp_redacted_count: int = 0
    transport_used: Literal["api", "web_extension", "web_playwright"] = "api"
    arbiter_reason: str | None = None


DiscoveredModelTier = Literal["local_free", "cheap_api", "balanced", "flagship_api"]
OriginCountryCode = Literal["US", "CN", "EU", "RU", "LOCAL"]


class ProviderKeySlotStatus(BaseModel):
    key_slot: str
    slot_index: int
    state: CircuitState = CircuitState.CLOSED
    is_active: bool = True
    cooldown_until: str | None = None
    last_error_code: str | None = None
    failure_count: int = 0
    last_used_at: str | None = None


class ProviderModel(BaseModel):
    id: str
    provider_id: str
    model_slug: str
    display_name: str
    cost_tier: CostTier
    modalities: list[str]
    context_window: int
    max_output_tokens: int
    currency: Literal["USD", "RUB", "NONE"]
    billing_unit: Literal[
        "per_1m_tokens",
        "per_second",
        "per_image",
        "per_request",
        "subscription_included",
    ]
    input_price: float
    output_price: float
    unit_price: float
    role_tags: list[str] = Field(default_factory=list)
    native_language: str | None = None
    origin_country: str | None = None
    supported_categories: list[int] = Field(default_factory=list)
    latency_class: Literal[
        "ultra_fast",
        "fast",
        "balanced",
        "slow_reasoning",
        "async_media_job",
    ]
    enabled: bool
    is_free: bool = False
    tier: DiscoveredModelTier = "cheap_api"
    supports_tools: bool = False
    supports_vision: bool = False
    avg_ttft_ms: float = 0.0
    health_score: float = 1.0
    quality_rank: int = 50


class QuotaBucketStatus(BaseModel):
    id: str
    window_name: str
    quota_mode: QuotaMode
    window_seconds: int = 0
    limit_units: float = 0.0
    used_units: float = 0.0
    budget_currency: Literal["USD", "RUB", "NONE"] | None = None
    budget_limit: float = 0.0
    budget_spent: float = 0.0
    reset_at: str | None = None
    calibrated_at: str | None = None


class ProviderStatus(BaseModel):
    id: str
    display_name: str
    contour: Contour
    enabled: bool
    proxy_policy: ProxyPolicy
    proxy_profile_id: str | None = None
    geo_pin_country: str | None = None
    origin_country: str | None = None
    base_url: str | None = None
    runtime_endpoint: str | None = None
    has_secret: bool = False
    is_free_tier: bool = False
    is_custom: bool = False
    total_key_count: int = 0
    active_key_count: int = 0
    key_pool: list[ProviderKeySlotStatus] = Field(default_factory=list)
    health: ProviderHealth
    circuit_state: CircuitState
    cooldown_until: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    quotas: list[QuotaBucketStatus] = Field(default_factory=list)
    models: list[ProviderModel] = Field(default_factory=list)


class ProxyProfileStatus(BaseModel):
    id: str
    name: str
    proxy_policy: ProxyPolicy
    scheme: str | None = None
    host: str | None = None
    port: int | None = None
    expected_country: str | None = None
    expected_ip_cidr: str | None = None
    geo_check_ttl_sec: int = 300
    last_checked_at: str | None = None
    last_egress_ip: str | None = None
    last_egress_country: str | None = None
    is_healthy: bool = True
    has_credential: bool = False
    pool_nodes_count: int = 0


class PingResult(BaseModel):
    provider_id: str
    ok: bool
    health: ProviderHealth
    proxy_policy: ProxyPolicy
    egress_country: str | None = None
    egress_ip: str | None = None
    latency_ms: int
    detail: str


class MessageUsage(BaseModel):
    provider_id: str
    model_id: str
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int = 0
    cost_usd: float
    cost_rub: float
    latency_ms: int


class ChatMessage(BaseModel):
    id: str
    conversation_id: str
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    attachments: list[str] = Field(default_factory=list)
    obsidian_refs: list[ObsidianRefItem] = Field(default_factory=list)
    skills_used: list[str] = Field(default_factory=list)
    created_at: str
    receipt: RoutingReceipt | None = None
    usage: MessageUsage | None = None


class ConversationSummary(BaseModel):
    id: str
    project_id: str | None = None
    title: str
    cost_preference: CostPreference = CostPreference.BALANCED
    created_at: str
    updated_at: str
    message_count: int = 0


class ConversationDetail(BaseModel):
    id: str
    project_id: str | None = None
    title: str
    cost_preference: CostPreference = CostPreference.BALANCED
    created_at: str
    updated_at: str
    messages: list[ChatMessage] = Field(default_factory=list)


class AuditLogEntry(BaseModel):
    id: str
    seq_no: int
    created_at: str
    event_type: str
    actor: str
    severity: AuditSeverity
    target_type: str | None = None
    target_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    entry_hash: str


class AuditChainVerifyResult(BaseModel):
    valid: bool
    total_entries: int
    broken_seq_no: int | None = None
    reason: str | None = None


class WsEventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: uuid4().hex)
    seq: int = Field(ge=0)
    timestamp: str = Field(default_factory=utc_now_iso)
    direction: WsDirection
    event_type: WsEventType
    payload: dict[str, Any]


# ---------------------------------------------------------------------------
# Stage 2 Contracts: Projects, Obsidian Memory, Skills, MCP & Approvals
# ---------------------------------------------------------------------------


class Project(BaseModel):
    id: str
    name: str
    root_path: str
    default_branch: str = "main"
    is_active: bool = False


class ProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    root_path: str = Field(min_length=1)
    default_branch: str = "main"


class ProjectAgentsMdResponse(BaseModel):
    project_id: str
    exists: bool
    content: str
    sha256: str | None = None
    updated_at: str | None = None


class ProjectFileEntry(BaseModel):
    rel_path: str
    size_bytes: int
    entry_type: Literal["file", "dir"] = "file"


class ProjectFileContentResponse(BaseModel):
    project_id: str
    rel_path: str
    content: str
    size_bytes: int
    truncated: bool = False


class ProjectFileWriteRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str = ""


class ProjectMkdirRequest(BaseModel):
    path: str = Field(min_length=1)


class ProjectFileMutationResponse(BaseModel):
    project_id: str
    rel_path: str
    created: bool = False
    deleted: bool = False
    size_bytes: int = 0
    is_self_repo: bool = False
    risk_level: Literal["NORMAL", "HIGH_RISK"] = "NORMAL"
    immutable_core_hits: list[str] = Field(default_factory=list)
    warning: str | None = None


class ObsidianConfigRequest(BaseModel):
    vault_path: str = Field(min_length=1)
    embedding_mode: ObsidianEmbeddingMode | None = None
    auto_reindex: bool = True


class ObsidianStatus(BaseModel):
    vault_path: str | None = None
    vault_configured: bool
    sync_status: ObsidianSyncStatus
    watcher_active: bool
    embedding_mode: ObsidianEmbeddingMode
    embedding_dim: int
    sqlite_vec_available: bool
    notes_count: int
    chunks_count: int
    last_indexed_at: str | None = None
    last_error: str | None = None


class ObsidianReindexRequest(BaseModel):
    full: bool = False


class ObsidianReindexResponse(BaseModel):
    status: ObsidianStatus
    indexed_notes: int
    skipped_notes: int
    deleted_notes: int
    total_chunks: int


class ObsidianSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    folder: str | None = None
    mode: Literal["hybrid", "fts", "vec"] = "hybrid"
    limit: int = Field(default=8, ge=1, le=50)


class ObsidianSearchChunk(BaseModel):
    chunk_id: int
    note_id: str
    rel_path: str
    note_title: str
    heading_path: str
    citation: str
    content: str
    tags: list[str] = Field(default_factory=list)
    token_count: int
    rrf_score: float
    fts_rank: int | None = None
    vec_rank: int | None = None


class ObsidianSearchResponse(BaseModel):
    query: str
    mode_used: str
    total_hits: int
    chunks: list[ObsidianSearchChunk] = Field(default_factory=list)


class ObsidianNoteSummary(BaseModel):
    id: str
    rel_path: str
    title: str
    tags: list[str] = Field(default_factory=list)
    word_count: int
    last_indexed_at: str | None = None


class ObsidianNoteDetail(BaseModel):
    rel_path: str
    title: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    outgoing_links: list[str] = Field(default_factory=list)
    sections: list[str] = Field(default_factory=list)
    content: str


class ObsidianNoteSaveRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str = ""


class ObsidianNoteSaveResponse(BaseModel):
    rel_path: str
    title: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    outgoing_links: list[str] = Field(default_factory=list)
    sections: list[str] = Field(default_factory=list)
    content: str
    created: bool = False
    indexed: bool = True
    chunks_count: int = 0


class ObsidianGraphNode(BaseModel):
    id: str
    title: str
    path: str
    folder: str = ""
    tags: list[str] = Field(default_factory=list)
    degree: int = 0
    unresolved: bool = False


class ObsidianGraphEdge(BaseModel):
    source: str
    target: str
    kind: Literal["wikilink", "markdown"] = "wikilink"


class ObsidianGraphStats(BaseModel):
    total_nodes: int = 0
    total_edges: int = 0
    folders: list[str] = Field(default_factory=list)


class ObsidianGraphResponse(BaseModel):
    vault_configured: bool
    nodes: list[ObsidianGraphNode] = Field(default_factory=list)
    edges: list[ObsidianGraphEdge] = Field(default_factory=list)
    stats: ObsidianGraphStats = Field(default_factory=ObsidianGraphStats)


class SkillHeader(BaseModel):
    id: str
    name: str
    description: str
    version: str = "1.0.0"
    file_path: str
    source: Literal["workspace", "project", "global"] = "workspace"
    categories: list[int] = Field(default_factory=list)
    triggers: list[str] = Field(default_factory=list)
    is_meta_skill: bool = False
    composed_skills: list[str] = Field(default_factory=list)
    required_contours: list[str] = Field(default_factory=list)
    required_mcp_tools: list[str] = Field(default_factory=list)
    has_references: bool = False
    has_scripts: bool = False
    enabled: bool = True


class SkillDetail(BaseModel):
    header: SkillHeader
    markdown_content: str
    body: str
    references: list[str] = Field(default_factory=list)
    scripts: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)


class SkillCreateRequest(BaseModel):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    version: str = "1.0.0"
    categories: list[int] = Field(default_factory=lambda: [1])
    triggers: list[str] = Field(default_factory=list)
    markdown_content: str | None = None


class SkillPutRequest(BaseModel):
    markdown_content: str = Field(min_length=1)


class SkillTemplateResponse(BaseModel):
    markdown_content: str


class SkillReferenceResponse(BaseModel):
    skill_name: str
    rel_path: str
    content: str


class McpToolInfo(BaseModel):
    id: str | None = None
    server_id: str | None = None
    server_name: str | None = None
    name: str
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    is_mutating: bool = False
    enabled: bool = True
    require_approval: bool = False
    updated_at: str | None = None


class McpServerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    transport: McpTransport
    command_or_url: str | None = None
    command: str | None = None
    url: str | None = None
    args: list[str] = Field(default_factory=list)
    env_refs: dict[str, str] = Field(default_factory=dict)
    env_secret_refs: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    headers_refs: dict[str, str] = Field(default_factory=dict)
    headers_secret_refs: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    mutating_tools: list[str] = Field(default_factory=list)
    enabled: bool = True


class McpServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    transport: McpTransport | None = None
    command_or_url: str | None = None
    command: str | None = None
    url: str | None = None
    args: list[str] | None = None
    env_refs: dict[str, str] | None = None
    env_secret_refs: dict[str, str] | None = None
    env: dict[str, str] | None = None
    headers_refs: dict[str, str] | None = None
    headers_secret_refs: dict[str, str] | None = None
    headers: dict[str, str] | None = None
    mutating_tools: list[str] | None = None
    enabled: bool | None = None


class McpServerStatus(BaseModel):
    id: str
    name: str
    direction: McpDirection
    transport: McpTransport
    command_or_url: str
    args: list[str] = Field(default_factory=list)
    env_refs: dict[str, str] = Field(default_factory=dict)
    headers_refs: dict[str, str] = Field(default_factory=dict)
    env_secret_keys: list[str] = Field(default_factory=list)
    headers_secret_keys: list[str] = Field(default_factory=list)
    mutating_tools: list[str] = Field(default_factory=list)
    enabled: bool = True
    health_status: McpHealthStatus
    last_connected_at: str | None = None
    tools_count: int = 0
    last_error: str | None = None
    tools: list[McpToolInfo] = Field(default_factory=list)


class McpToolPatchRequest(BaseModel):
    enabled: bool | None = None
    require_approval: bool | None = None


class McpToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_id: str | None = None


class McpToolsCallDirectRequest(BaseModel):
    tool_id: str | None = None
    server_id: str | None = None
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_id: str | None = None


class McpToolCallResult(BaseModel):
    server_id: str
    tool_name: str
    tool_id: str | None = None
    status: Literal["COMPLETED", "APPROVAL_REQUIRED", "DENIED", "ERROR"]
    guardrail_decision: GuardrailDecision
    approval_id: str | None = None
    content: list[dict[str, Any]] = Field(default_factory=list)
    is_error: bool = False
    dlp_redacted_count: int = 0


class McpSyncResponse(BaseModel):
    server: McpServerStatus
    tools: list[McpToolInfo] = Field(default_factory=list)


class McpToolsListResponse(BaseModel):
    tools: list[McpToolInfo] = Field(default_factory=list)


class LocalMcpServerInfo(BaseModel):
    http_endpoint: str
    stdio_command: str
    stdio_args: list[str] = Field(default_factory=list)
    tools: list[McpToolInfo] = Field(default_factory=list)
    published_tools: list[McpToolInfo] = Field(default_factory=list)
    tailscale_http_endpoints: list[str] = Field(default_factory=list)
    tunnel_enabled: bool = False
    client_snippets: dict[str, str] = Field(default_factory=dict)
    ide_snippets: dict[str, str] = Field(default_factory=dict)


class ApprovalRequestItem(BaseModel):
    id: str
    approval_type: ApprovalType
    status: ApprovalStatus
    mcp_server_id: str | None = None
    title: str
    description: str
    payload: dict[str, Any] = Field(default_factory=dict)
    decision_note: str | None = None
    created_at: str
    resolved_at: str | None = None


class ApprovalResolveRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    decision_note: str | None = None


class LlmOpsProviderBreakdown(BaseModel):
    provider_id: str
    requests: int
    tokens: int
    cost_usd: float
    cost_rub: float


class LlmOpsCategoryBreakdown(BaseModel):
    category_id: int = Field(ge=1, le=25)
    category_slug: str
    block_id: BlockId
    requests: int
    tokens: int
    cost_usd: float
    cost_rub: float
    escalated_count: int = 0


class LlmOpsDayBreakdown(BaseModel):
    date: str
    requests: int
    tokens: int
    cost_usd: float
    cost_rub: float


class LlmOpsAnalytics(BaseModel):
    total_requests: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_cost_usd: float
    total_cost_rub: float
    avg_latency_ms: float
    escalation_rate_pct: float
    fallback_count: int = 0
    fallback_rate_pct: float = 0.0
    circuit_trip_count: int = 0
    estimated_savings_usd: float = 0.0
    estimated_savings_rub: float = 0.0
    fx_usd_rub: float
    by_provider: list[LlmOpsProviderBreakdown] = Field(default_factory=list)
    by_category: list[LlmOpsCategoryBreakdown] = Field(default_factory=list)
    by_day: list[LlmOpsDayBreakdown] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Stage 2 Add-on Contracts: Indestructible Token Calculator & Sliding Quotas
# ---------------------------------------------------------------------------


class TokenConversationBreakdown(BaseModel):
    conversation_id: str | None = None
    title: str
    project_id: str | None = None
    project_name: str | None = None
    is_deleted: bool = False
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    cost_rub: float = 0.0
    last_used_at: str | None = None


class TokenProjectBreakdown(BaseModel):
    project_id: str | None = None
    project_name: str
    is_deleted: bool = False
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    cost_rub: float = 0.0


class TokenModelBreakdown(BaseModel):
    provider_id: str
    model_id: str
    cost_tier: str
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    cost_rub: float = 0.0


class TokensSummaryResponse(BaseModel):
    lifetime_requests: int = 0
    lifetime_prompt_tokens: int = 0
    lifetime_completion_tokens: int = 0
    lifetime_reasoning_tokens: int = 0
    lifetime_total_tokens: int = 0
    lifetime_cost_usd: float = 0.0
    lifetime_cost_rub: float = 0.0
    deleted_conversations_tokens: int = 0
    deleted_conversations_count: int = 0
    fx_usd_rub: float
    by_conversation: list[TokenConversationBreakdown] = Field(default_factory=list)
    by_project: list[TokenProjectBreakdown] = Field(default_factory=list)
    by_model: list[TokenModelBreakdown] = Field(default_factory=list)


class ProviderLimitProfileUpdate(BaseModel):
    limit_5h_tokens: int = Field(ge=0, default=0)
    limit_7d_tokens: int = Field(ge=0, default=0)
    limit_30d_tokens: int = Field(ge=0, default=0)
    rpm_limit: int = Field(ge=0, default=0)
    rpd_requests: int = Field(ge=0, default=0)


class ProviderLimitProfile(ProviderLimitProfileUpdate):
    provider_id: str
    updated_at: str | None = None


class QuotaWindowUsage(BaseModel):
    window_key: Literal["5h", "7d", "30d", "rpm", "rpd"]
    label: str
    unit: Literal["tokens", "requests"]
    used: int
    limit: int
    remaining: int | None = None
    pct_remaining: float | None = None
    exhausted: bool = False
    reset_at: str | None = None
    seconds_until_reset: int | None = None


class ProviderSlidingQuotaStatus(BaseModel):
    provider_id: str
    display_name: str
    contour: Contour
    enabled: bool
    health: ProviderHealth
    circuit_state: CircuitState
    cooldown_until: str | None = None
    total_key_count: int = 0
    active_key_count: int = 0
    limits: ProviderLimitProfile
    windows: list[QuotaWindowUsage] = Field(default_factory=list)
    any_exhausted: bool = False
    min_pct_remaining: float | None = None


class QuotasAnalyticsResponse(BaseModel):
    generated_at: str
    providers: list[ProviderSlidingQuotaStatus] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Stage 4 Contracts: Multi-Agent Code Orchestrator, DAG & Git Worktrees
# ---------------------------------------------------------------------------


class ContractFreezeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str
    description: str
    target_files: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)


class DagTaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_key: str = Field(pattern=r"^[a-z0-9_\-]+$")
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    assigned_provider_id: str = Field(min_length=1)
    assigned_model_id: str | None = None
    allowed_paths: list[str] = Field(min_length=1)
    forbidden_paths: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    verification_commands: list[str] = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1)
    max_attempts: int = Field(default=3, ge=1, le=3)
    timeout_sec: int = Field(default=900, ge=60, le=3600)


class DagPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="1.0", pattern=r"^1\.0$")
    run_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    goal_summary: str = Field(min_length=10)
    planner_model_id: str = Field(min_length=1)
    base_branch: str = Field(min_length=1)
    contract_freeze_steps: list[ContractFreezeStep] = Field(default_factory=list)
    tasks: list[DagTaskSpec] = Field(min_length=1)
    post_merge_verification_commands: list[str] = Field(min_length=1)
    agents_md_update_policy: Literal["orchestrator_only_after_merge"] = (
        "orchestrator_only_after_merge"
    )


class OrchestratorRunCreateRequest(BaseModel):
    project_id: str = Field(min_length=1)
    conversation_id: str | None = None
    prompt: str = Field(min_length=5)
    planner_model_id: str | None = None
    execution_mode_hint: Literal["single_cli_agent", "multi_agent_orchestrator"] | None = None
    orchestration_mode: Literal["standard", "strict_three_tier"] = "strict_three_tier"
    max_review_cycles: int = Field(default=4, ge=1, le=8)
    budget_limit_usd: float = Field(default=5.0, ge=0.0, le=500.0)


class ReviewerFeedbackEntry(BaseModel):
    cycle: int = Field(ge=1)
    coder_model: str
    tester_model: str
    verify_passed: bool
    verdict: Literal["APPROVED", "CHANGES_REQUESTED", "ESCALATED"]
    bug_report: str = ""
    suggested_fixes: list[str] = Field(default_factory=list)
    test_logs_excerpt: str = ""
    cost_usd: float = 0.0
    created_at: str = ""


class MegapromptPrepareRequest(BaseModel):
    prompt: str = Field(min_length=1)
    conversation_id: str | None = None
    project_id: str | None = None
    mentioned_files: list[str] = Field(default_factory=list)
    mentioned_obsidian_notes: list[str] = Field(default_factory=list)
    mentioned_skills: list[str] = Field(default_factory=list)
    mentioned_mcp_tools: list[str] = Field(default_factory=list)
    translation_enabled: bool | None = None
    translation_round_trip: bool | None = None
    requires_tools: bool = False
    requires_vision: bool = False


class MegapromptDeconstruction(BaseModel):
    goal: str
    constraints: list[str] = Field(default_factory=list)
    hidden_requirements: list[str] = Field(default_factory=list)
    quality_criteria: list[str] = Field(default_factory=list)
    context_summary: str = ""


class MegapromptPrepareResponse(BaseModel):
    original_prompt: str
    deconstructor_model_id: str
    architect_model_id: str
    deconstruction: MegapromptDeconstruction
    prepared_megaprompt: str
    obsidian_refs: list[ObsidianRefItem] = Field(default_factory=list)
    attached_files: list[str] = Field(default_factory=list)
    used_llm: bool = False
    latency_ms: int = 0


class OrchestratorPlanUpdateRequest(BaseModel):
    goal_summary: str | None = Field(default=None, min_length=10)
    contract_freeze_steps: list[ContractFreezeStep] | None = None
    tasks: list[DagTaskSpec] = Field(min_length=1)
    post_merge_verification_commands: list[str] | None = Field(default=None, min_length=1)


class OrchestratorApproveRequest(BaseModel):
    decision_note: str | None = None


class OrchestratorMergeRequest(BaseModel):
    approval_id: str | None = None
    decision_note: str | None = None
    update_agents_md: bool = False


class OrchestratorRollbackRequest(BaseModel):
    reason: str | None = None
    cleanup_worktrees: bool = True


class OrchestratorDiffFile(BaseModel):
    path: str
    change_type: Literal["A", "M", "D", "R", "U"]
    insertions: int = 0
    deletions: int = 0
    within_allowed_paths: bool
    violation_reason: str | None = None


class WorktreeInfo(BaseModel):
    id: str
    run_id: str
    dag_task_id: str
    branch_name: str
    worktree_path: str
    base_commit: str
    head_commit: str | None = None
    status: WorktreeStatus
    pending_cleanup: bool = False
    boundary_ok: bool = True
    boundary_violations: list[str] = Field(default_factory=list)
    changed_files: list[OrchestratorDiffFile] = Field(default_factory=list)
    diff_patch: str = ""
    created_at: str = ""
    removed_at: str | None = None


class DagTaskStatusItem(BaseModel):
    id: str
    run_id: str
    task_key: str
    title: str
    description: str
    depends_on: list[str] = Field(default_factory=list)
    assigned_provider_id: str
    assigned_model_id: str | None = None
    allowed_paths: list[str] = Field(default_factory=list)
    forbidden_paths: list[str] = Field(default_factory=list)
    verification_commands: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    status: DagTaskStatus
    attempt_count: int = 0
    max_attempts: int = 3
    tier_role: Literal["architect", "coder", "tester"] = "coder"
    tier_label: str = "Кодер · Eco"
    review_cycle: int = 0
    max_review_cycles: int = 4
    reviewer_verdict: Literal["APPROVED", "CHANGES_REQUESTED", "ESCALATED"] | None = None
    review_history: list[ReviewerFeedbackEntry] = Field(default_factory=list)
    last_stderr: str | None = None
    report_path: str | None = None
    report_content: str | None = None
    exit_code: int | None = None
    worktree_path: str | None = None
    branch_name: str | None = None
    boundary_ok: bool = True
    boundary_violations: list[str] = Field(default_factory=list)
    changed_files: list[OrchestratorDiffFile] = Field(default_factory=list)
    diff_patch: str = ""
    started_at: str | None = None
    completed_at: str | None = None


class OrchestratorTaskLogEntry(BaseModel):
    seq: int
    stream: Literal["stdout", "stderr", "system"]
    timestamp: str
    chunk_utf8: str


class OrchestratorTaskLogsResponse(BaseModel):
    run_id: str
    dag_task_id: str
    total_lines: int
    offset: int
    items: list[OrchestratorTaskLogEntry] = Field(default_factory=list)


class OrchestratorRun(BaseModel):
    id: str
    project_id: str
    conversation_id: str | None = None
    goal_summary: str = ""
    planner_model_id: str
    status: OrchestratorRunStatus
    base_branch: str
    base_commit: str
    rollback_tag: str
    dag_plan: DagPlan | None = None
    execution_levels: list[list[str]] = Field(default_factory=list)
    approval_id: str | None = None
    merge_approval_id: str | None = None
    summary_report_md: str | None = None
    boundary_ok: bool = True
    boundary_violations: list[str] = Field(default_factory=list)
    total_cost_usd: float = 0.0
    orchestration_mode: Literal["standard", "strict_three_tier"] = "strict_three_tier"
    max_review_cycles: int = 4
    budget_limit_usd: float = 5.0
    is_self_repo: bool = False
    risk_level: Literal["NORMAL", "HIGH_RISK"] = "NORMAL"
    immutable_core_hits: list[str] = Field(default_factory=list)
    architect_tier_label: str = "Архитектор · Flagship"
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None
    tasks: list[DagTaskStatusItem] = Field(default_factory=list)
    worktrees: list[WorktreeInfo] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Stage 5 Contracts: Multimodal Pipelines, Artifact Store & Browser Handoff
# ---------------------------------------------------------------------------


class PipelineStageTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["regex", "json_extract", "ffmpeg", "marp_cli", "slidev_cli", "demucs", "none"]
    config: dict[str, Any] = Field(default_factory=dict)


class PipelineQualityGate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gate_type: Literal[
        "llm_critic",
        "schema_check",
        "audio_integrity",
        "pdf_page_count",
        "citation_verify",
        "file_non_empty",
    ]
    min_score: float = Field(default=0.8, ge=0.0, le=1.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    on_fail: Literal["retry_stage", "fallback_target", "abort_pipeline", "warn_and_continue"] = (
        "retry_stage"
    )


class PipelineStageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_id: str = Field(pattern=r"^[a-z0-9_\-]+$")
    title: str
    stage_type: PipelineStageType
    optional: bool = False
    primary_target: str | None = None
    fallback_targets: list[str] = Field(default_factory=list)
    skill_name: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    transform: PipelineStageTransform | None = None
    quality_gate: PipelineQualityGate | None = None
    save_as_artifact: bool = False


class PipelineManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default="1.0", pattern=r"^1\.0$")
    pipeline_id: str = Field(pattern=r"^[a-z0-9_\-]+$")
    display_name: str
    description: str
    category_id: int = Field(ge=1, le=25)
    supports_local_only: bool = False
    aliases: list[str] = Field(default_factory=list)
    inputs_schema: dict[str, Any] = Field(default_factory=dict)
    output_artifact_type: ArtifactType
    stages: list[PipelineStageSpec] = Field(min_length=1)


class PipelineRunCreateRequest(BaseModel):
    project_id: str | None = None
    conversation_id: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)


class ArtifactItem(BaseModel):
    id: str
    pipeline_run_id: str | None = None
    project_id: str | None = None
    filename: str = ""
    artifact_type: ArtifactType
    mime_type: str
    file_path: str
    size_bytes: int = 0
    sha256: str
    pinned: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    expires_at: str | None = None
    created_at: str = ""


class ArtifactPinRequest(BaseModel):
    pinned: bool


class ArtifactSaveToObsidianRequest(BaseModel):
    rel_path: str | None = None
    folder: str = "Inbox/Artifacts"
    title: str | None = None
    tags: list[str] = Field(default_factory=list)


class ArtifactSaveToObsidianResponse(BaseModel):
    artifact_id: str
    rel_path: str
    indexed: bool


class PipelineRunItem(BaseModel):
    id: str
    pipeline_id: str
    resolved_pipeline_id: str = ""
    project_id: str | None = None
    conversation_id: str | None = None
    status: PipelineRunStatus
    current_stage: str | None = None
    progress_pct: int = Field(default=0, ge=0, le=100)
    inputs: dict[str, Any] = Field(default_factory=dict)
    stage_outputs: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    total_cost_usd: float = 0.0
    created_at: str = ""
    updated_at: str = ""
    completed_at: str | None = None
    artifacts: list[ArtifactItem] = Field(default_factory=list)


class PairingStartResponse(BaseModel):
    pairing_code: str = Field(min_length=8, max_length=16)
    expires_at: str
    ttl_seconds: int = 60


class PairingExchangeRequest(BaseModel):
    pairing_code: str = Field(min_length=4, max_length=32)
    client_name: str = Field(min_length=1, max_length=120)
    client_secret: str = Field(min_length=32)


class PairingExchangeResponse(BaseModel):
    client_id: str
    pinned_extension_id: str
    handoff_bearer_token: str
    boot_id: str
    expires_at: str


class HandoffTokenRequest(BaseModel):
    client_id: str = Field(min_length=1)
    timestamp: int
    nonce: str = Field(min_length=8, max_length=128)
    signature_hmac: str = Field(min_length=32)


class HandoffTokenResponse(BaseModel):
    handoff_bearer_token: str
    boot_id: str
    expires_at: str


class HandoffClientInfo(BaseModel):
    id: str
    name: str
    pinned_extension_id: str
    is_revoked: bool
    last_seen_at: str | None = None
    created_at: str = ""


class HandoffSessionCreateRequest(BaseModel):
    target_site: HandoffTargetSite
    conversation_id: str | None = None
    pipeline_run_id: str | None = None
    target_url: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class HandoffSessionSubmitRequest(BaseModel):
    result: dict[str, Any] = Field(default_factory=dict)
    fallback_clipboard: bool = False


class HandoffSessionItem(BaseModel):
    id: str
    client_id: str | None = None
    conversation_id: str | None = None
    pipeline_run_id: str | None = None
    target_site: HandoffTargetSite
    target_url: str
    status: HandoffSessionStatus
    payload: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    fallback_clipboard: bool = False
    expires_at: str
    created_at: str
    updated_at: str
    completed_at: str | None = None


class HandoffClipRequest(BaseModel):
    action: HandoffClipAction
    title: str | None = None
    url: str | None = None
    selected_text: str | None = None
    page_excerpt: str | None = None
    tags: list[str] = Field(default_factory=list)
    folder: str = "Clippings"
    pipeline_id: str | None = None
    cost_preference: CostPreference = CostPreference.BALANCED


class HandoffClipResponse(BaseModel):
    action: HandoffClipAction
    status: str
    detail: str
    obsidian_rel_path: str | None = None
    conversation_id: str | None = None
    message_id: str | None = None
    pipeline_run_id: str | None = None


class UserProfileResponse(BaseModel):
    display_name: str
    avatar_initials: str
    node_name: str
    remote_access_enabled: bool
    allow_tunnel: bool = False
    tailscale_hints: list[str] = Field(default_factory=list)
    updated_at: str


class UserProfileUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    avatar_initials: str | None = Field(default=None, min_length=1, max_length=4)
    node_name: str | None = Field(default=None, min_length=1, max_length=80)
    remote_access_enabled: bool | None = None


class DevicePairCodeResponse(BaseModel):
    pairing_code: str
    expires_at: str
    ttl_seconds: int
    node_name: str
    host_hints: list[str] = Field(default_factory=list)
    port: int


class DeviceClaimRequest(BaseModel):
    pairing_code: str = Field(min_length=6, max_length=12)
    device_name: str = Field(min_length=1, max_length=80)


class DeviceClaimResponse(BaseModel):
    device_id: str
    device_name: str
    device_token: str
    node_name: str
    created_at: str


class PairedDeviceInfo(BaseModel):
    id: str
    device_name: str
    created_at: str
    last_seen_at: str | None = None
    last_ip: str | None = None
    revoked_at: str | None = None
    is_revoked: bool = False


class SystemPreferencesResponse(BaseModel):
    auto_megaprompt_short_complex: bool = False
    dlp_enabled: bool = True
    dlp_allow_paid_zero_retention: bool = False


class SystemPreferencesUpdateRequest(BaseModel):
    auto_megaprompt_short_complex: bool | None = None
    dlp_enabled: bool | None = None
    dlp_allow_paid_zero_retention: bool | None = None


# ---------------------------------------------------------------------------
# Stage 6A Contracts: Dynamic 500+ Model Catalog, Multi-Key Pool & Auto-Ingest
# ---------------------------------------------------------------------------


class DiscoveredModelItem(BaseModel):
    id: str
    provider_id: str
    provider_display_name: str = ""
    model_slug: str
    display_name: str
    tier: DiscoveredModelTier
    is_free: bool
    context_length: int
    supports_tools: bool
    supports_vision: bool
    origin_country: OriginCountryCode
    avg_ttft_ms: float = 0.0
    health_score: float = 1.0
    quality_rank: int = 50
    last_seen_at: str
    enabled: bool = True


class ProviderCatalogSyncResult(BaseModel):
    provider_id: str
    ok: bool
    discovered_count: int = 0
    free_count: int = 0
    detail: str = ""


class CatalogSyncRequest(BaseModel):
    provider_id: str | None = None


class CatalogSyncResponse(BaseModel):
    synced_providers: int
    failed_providers: int
    total_discovered: int
    free_discovered: int
    available_free_models: int
    available_free_tokens_pool: int
    provider_results: list[ProviderCatalogSyncResult] = Field(default_factory=list)
    synced_at: str


class CatalogListResponse(BaseModel):
    items: list[DiscoveredModelItem] = Field(default_factory=list)
    total: int
    total_catalog_models: int
    available_free_models: int
    available_free_tokens_pool: int
    limit: int
    offset: int
    last_synced_at: str | None = None


class CatalogModelToggleRequest(BaseModel):
    model_id: str = Field(min_length=1)
    enabled: bool


class ProviderKeysUpdateRequest(BaseModel):
    api_keys: list[str] = Field(min_length=1)
    append: bool = True


class ProviderKeysStatusResponse(BaseModel):
    provider_id: str
    total_key_count: int
    active_key_count: int
    key_pool: list[ProviderKeySlotStatus] = Field(default_factory=list)


class CustomProviderIngestRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=4, max_length=500)
    api_keys: list[str] = Field(default_factory=list)
    is_free_tier: bool = True
    origin_country: OriginCountryCode | None = None


class CustomProviderIngestResponse(BaseModel):
    provider: ProviderStatus
    imported_models_count: int
    free_models_count: int
    active_keys_count: int
    discovered_models: list[DiscoveredModelItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Stage 6B Contracts: Hybrid Web-Chat Bridge (Site Adapters, Transports & Arbiter)
# ---------------------------------------------------------------------------

WebAdapterTier = Literal["local_free", "balanced", "flagship_api"]
AntibotStrictness = Literal["low", "medium", "high"]
WebTypingMode = Literal["paste_with_jitter", "chunked_type"]
WebBridgeArbiterPolicy = Literal["auto", "prefer_extension", "prefer_playwright", "api_only"]
RoutingTransportKind = Literal["api", "web_extension", "web_playwright"]
WebBridgeTransportName = Literal["extension", "playwright"]
WebBridgeChallengeType = Literal["CAPTCHA_REQUIRED", "LOGIN_REQUIRED"]


class WebAdapterModelDescriptor(BaseModel):
    slug: str = Field(min_length=1, max_length=120)
    display_name: str = Field(min_length=1, max_length=160)
    context_length: int = Field(default=128000, ge=1024)
    quality_rank: int = Field(default=78, ge=1, le=100)
    supports_tools: bool = False
    supports_vision: bool = False


class WebAdapterSelectors(BaseModel):
    input: list[str] = Field(min_length=1)
    submit_button: list[str] = Field(min_length=1)
    stop_button: list[str] = Field(default_factory=list)
    response_container: list[str] = Field(min_length=1)
    new_chat_button: list[str] = Field(default_factory=list)
    captcha_indicators: list[str] = Field(min_length=1)
    login_indicators: list[str] = Field(default_factory=list)


class WebAdapterNetworkIntercept(BaseModel):
    sse_url_patterns: list[str] = Field(min_length=1)
    json_content_paths: list[str] = Field(
        default_factory=lambda: [
            "choices.0.delta.content",
            "v",
            "completion",
            "delta.text",
            "text",
        ]
    )


class WebAdapterHumanBehavior(BaseModel):
    typing_mode: WebTypingMode = "paste_with_jitter"
    min_delay_ms: int = Field(default=120, ge=0, le=30000)
    max_delay_ms: int = Field(default=420, ge=0, le=60000)
    cooldown_between_requests_sec: float = Field(default=4.0, ge=0.0, le=3600.0)
    max_requests_per_hour: int = Field(default=30, ge=1, le=1000)


class WebAdapterRecipe(BaseModel):
    schema_version: str = "1.0"
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,62}$")
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    origin_country: OriginCountryCode
    tier: WebAdapterTier
    enabled: bool = True
    antibot_strictness: AntibotStrictness
    models: list[WebAdapterModelDescriptor] = Field(min_length=1)
    selectors: WebAdapterSelectors
    network_intercept: WebAdapterNetworkIntercept
    human_behavior: WebAdapterHumanBehavior


class WebAdapterStatus(BaseModel):
    id: str
    display_name: str
    base_url: str
    origin_country: OriginCountryCode
    tier: WebAdapterTier
    enabled: bool
    is_builtin: bool
    antibot_strictness: AntibotStrictness
    models: list[WebAdapterModelDescriptor] = Field(default_factory=list)
    selectors: WebAdapterSelectors
    network_intercept: WebAdapterNetworkIntercept
    human_behavior: WebAdapterHumanBehavior
    available_transports: list[WebBridgeTransportName] = Field(default_factory=list)
    preferred_transport: WebBridgeTransportName | None = None
    in_cooldown: bool = False
    cooldown_until: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    requests_last_hour: int = 0
    remaining_requests_this_hour: int = 0
    last_transport: str | None = None
    updated_at: str


class WebAdapterUpsertRequest(BaseModel):
    raw_recipe: str | None = None
    recipe: dict[str, Any] | None = None


class WebAdapterPatchRequest(BaseModel):
    enabled: bool | None = None
    reset_cooldown: bool = False


class WebAdapterTestResponse(BaseModel):
    adapter_id: str
    ok: bool
    chosen_transport: WebBridgeTransportName | None = None
    fallback_transport: WebBridgeTransportName | None = None
    in_cooldown: bool = False
    remaining_requests_this_hour: int = 0
    arbiter_reason: str
    detail: str


class WebAdapterOpenTabResponse(BaseModel):
    adapter_id: str
    target_url: str
    dispatched_to_extension: bool
    cooldown_cleared: bool
    detail: str


class WebBridgeSettingsPayload(BaseModel):
    arbiter_policy: WebBridgeArbiterPolicy = "auto"
    playwright_enabled: bool = False
    playwright_headless: bool = False
    playwright_user_data_dir: str = ""
    playwright_cdp_url: str | None = None
    playwright_max_concurrent_tabs: int = Field(default=2, ge=1, le=8)


class WebBridgeSettingsUpdateRequest(BaseModel):
    arbiter_policy: WebBridgeArbiterPolicy | None = None
    playwright_enabled: bool | None = None
    playwright_headless: bool | None = None
    playwright_user_data_dir: str | None = None
    playwright_cdp_url: str | None = None
    playwright_max_concurrent_tabs: int | None = Field(default=None, ge=1, le=8)


class WebBridgeExtensionTransportStatus(BaseModel):
    online: bool
    connected_clients: int = 0
    paired_clients: int = 0
    authorized_sites: list[str] = Field(default_factory=list)


class WebBridgePlaywrightTransportStatus(BaseModel):
    installed: bool
    enabled: bool
    ready: bool
    headless: bool
    user_data_dir: str
    cdp_url: str | None = None
    max_concurrent_tabs: int = 2
    active_tabs: int = 0
    install_command: str
    detail: str


class WebBridgeStatusResponse(BaseModel):
    extension: WebBridgeExtensionTransportStatus
    playwright: WebBridgePlaywrightTransportStatus
    settings: WebBridgeSettingsPayload
    adapters_count: int = 0
    enabled_adapters_count: int = 0


GatewayDefaultProfile = Literal[
    "auto",
    "eco",
    "max",
    "code",
    "balanced",
    "eco_first",
    "quality_first",
    "local_only",
]


class GatewayKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    default_profile: GatewayDefaultProfile = "balanced"
    rpm_limit: int = Field(default=60, ge=0, le=10000)
    allow_web_bridge: bool = False


class GatewayKeyInfo(BaseModel):
    id: str
    name: str
    key_prefix: str
    default_profile: GatewayDefaultProfile
    rpm_limit: int
    allow_web_bridge: bool
    total_requests: int = 0
    total_tokens: int = 0
    last_used_at: str | None = None
    created_at: str
    revoked_at: str | None = None
    is_revoked: bool = False


class GatewayKeyCreatedResponse(GatewayKeyInfo):
    api_key: str


class GatewayKeyListResponse(BaseModel):
    items: list[GatewayKeyInfo] = Field(default_factory=list)
    base_url: str
    tailscale_base_urls: list[str] = Field(default_factory=list)


