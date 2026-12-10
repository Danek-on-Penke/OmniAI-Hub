-- =============================================================================
-- OmniAI Hub — Canonical SQLite DDL (SQLite 3.45+, WAL, FTS5, sqlite-vec)
-- Single Source of Truth for local persistence (%LOCALAPPDATA%\OmniAIHub\data\omniai_hub.db)
-- =============================================================================

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA busy_timeout = 5000;

-- -----------------------------------------------------------------------------
-- 1. Проекты (Repositories & Workspaces)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS projects (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    root_path       TEXT NOT NULL UNIQUE,
    default_branch  TEXT NOT NULL DEFAULT 'main',
    agents_md_hash  TEXT,
    is_active       INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 2. Сетевые профили прокси (Per-Provider Proxy Isolation)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS proxy_profiles (
    id                    TEXT PRIMARY KEY,
    name                  TEXT NOT NULL,
    proxy_policy          TEXT NOT NULL CHECK (proxy_policy IN ('DIRECT', 'STATIC_PINNED_PROXY', 'PROXY_POOL')),
    scheme                TEXT CHECK (scheme IN ('socks5h', 'http', 'https', 'none')),
    host                  TEXT,
    port                  INTEGER CHECK (port IS NULL OR (port BETWEEN 1 AND 65535)),
    credential_ref        TEXT, -- keyring://OmniAIHub/proxy:<id>
    expected_country      TEXT, -- ISO 3166-1 alpha-2 (например 'DE', 'NL', 'US')
    expected_ip_cidr      TEXT,
    pool_nodes_json       TEXT NOT NULL DEFAULT '[]',
    geo_check_ttl_sec     INTEGER NOT NULL DEFAULT 300,
    last_checked_at       TEXT,
    last_egress_ip        TEXT,
    last_egress_country   TEXT,
    is_healthy            INTEGER NOT NULL DEFAULT 1 CHECK (is_healthy IN (0, 1)),
    created_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 3. Провайдеры и контуры интеграции
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS providers (
    id                   TEXT PRIMARY KEY,
    display_name         TEXT NOT NULL,
    contour              TEXT NOT NULL CHECK (contour IN ('direct_api', 'local_runtime', 'cli_agent_bridge', 'web_handoff')),
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    proxy_policy         TEXT NOT NULL CHECK (proxy_policy IN ('DIRECT', 'STATIC_PINNED_PROXY', 'PROXY_POOL')),
    proxy_profile_id     TEXT REFERENCES proxy_profiles(id) ON DELETE SET NULL,
    geo_pin_country      TEXT,
    origin_country       TEXT,
    secret_ref           TEXT, -- keyring://OmniAIHub/provider:<id>
    base_url             TEXT,
    runtime_endpoint     TEXT,
    health               TEXT NOT NULL DEFAULT 'HEALTHY' CHECK (health IN ('HEALTHY', 'DEGRADED', 'UNAVAILABLE', 'GEO_BLOCKED')),
    is_free_tier         INTEGER NOT NULL DEFAULT 0 CHECK (is_free_tier IN (0, 1)),
    is_custom            INTEGER NOT NULL DEFAULT 0 CHECK (is_custom IN (0, 1)),
    cli_config_json      TEXT NOT NULL DEFAULT '{}',
    handoff_config_json  TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 4. Модели / Инструменты провайдеров
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS models (
    id                        TEXT PRIMARY KEY, -- <provider_id>/<model_slug>
    provider_id               TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_slug                TEXT NOT NULL,
    display_name              TEXT NOT NULL,
    cost_tier                 TEXT NOT NULL CHECK (cost_tier IN ('local_free', 'subscription', 'cheap_api', 'flagship_api')),
    modalities_json           TEXT NOT NULL DEFAULT '["text"]',
    context_window            INTEGER NOT NULL DEFAULT 128000,
    max_output_tokens         INTEGER NOT NULL DEFAULT 8192,
    currency                  TEXT NOT NULL DEFAULT 'USD' CHECK (currency IN ('USD', 'RUB', 'NONE')),
    billing_unit              TEXT NOT NULL DEFAULT 'per_1m_tokens'
                              CHECK (billing_unit IN ('per_1m_tokens', 'per_second', 'per_image', 'per_request', 'subscription_included')),
    input_price               REAL NOT NULL DEFAULT 0.0,
    output_price              REAL NOT NULL DEFAULT 0.0,
    unit_price                REAL NOT NULL DEFAULT 0.0,
    role_tags_json            TEXT NOT NULL DEFAULT '[]',
    native_language           TEXT,
    origin_country            TEXT,
    supported_categories_json TEXT NOT NULL DEFAULT '[]',
    latency_class             TEXT NOT NULL DEFAULT 'balanced'
                              CHECK (latency_class IN ('ultra_fast', 'fast', 'balanced', 'slow_reasoning', 'async_media_job')),
    enabled                   INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (provider_id, model_slug)
);

-- -----------------------------------------------------------------------------
-- 5. Квоты и лимиты (Точные и эвристические окна)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS quota_buckets (
    id               TEXT PRIMARY KEY,
    provider_id      TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_id         TEXT REFERENCES models(id) ON DELETE CASCADE,
    quota_mode       TEXT NOT NULL CHECK (quota_mode IN ('exact_api', 'heuristic_window', 'unlimited_local')),
    window_name      TEXT NOT NULL, -- например 'window_3h', 'window_24h', 'window_30d', 'rpm', 'tpm', 'daily_budget'
    window_seconds   INTEGER NOT NULL DEFAULT 0,
    limit_units      REAL NOT NULL DEFAULT 0.0,
    used_units       REAL NOT NULL DEFAULT 0.0,
    budget_currency  TEXT CHECK (budget_currency IN ('USD', 'RUB', 'NONE')),
    budget_limit     REAL NOT NULL DEFAULT 0.0,
    budget_spent     REAL NOT NULL DEFAULT 0.0,
    reset_at         TEXT,
    calibrated_at    TEXT,
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 6. Состояния Circuit Breaker
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS circuit_breakers (
    id                    TEXT PRIMARY KEY,
    provider_id           TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_id              TEXT REFERENCES models(id) ON DELETE CASCADE,
    state                 TEXT NOT NULL DEFAULT 'CLOSED' CHECK (state IN ('CLOSED', 'OPEN', 'HALF_OPEN')),
    failure_count         INTEGER NOT NULL DEFAULT 0,
    failure_threshold     INTEGER NOT NULL DEFAULT 3,
    consecutive_successes INTEGER NOT NULL DEFAULT 0,
    geo_blocked           INTEGER NOT NULL DEFAULT 0 CHECK (geo_blocked IN (0, 1)),
    last_error_code       TEXT,
    last_error_message    TEXT,
    opened_at             TEXT,
    cooldown_until        TEXT,
    updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (provider_id, model_id)
);

-- -----------------------------------------------------------------------------
-- 7. Чаты, сообщения и квитанции маршрутизации
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS conversations (
    id              TEXT PRIMARY KEY,
    project_id      TEXT REFERENCES projects(id) ON DELETE SET NULL,
    title           TEXT NOT NULL,
    cost_preference TEXT NOT NULL DEFAULT 'balanced' CHECK (cost_preference IN ('eco_first', 'balanced', 'quality_first', 'local_only')),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS messages (
    id                  TEXT PRIMARY KEY,
    conversation_id     TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role                TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content             TEXT NOT NULL,
    attachments_json    TEXT NOT NULL DEFAULT '[]',
    obsidian_refs_json  TEXT NOT NULL DEFAULT '[]',
    skills_used_json    TEXT NOT NULL DEFAULT '[]',
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS routing_receipts (
    id                        TEXT PRIMARY KEY,
    message_id                TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    conversation_id           TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    block_id                  TEXT NOT NULL CHECK (block_id IN ('I', 'II', 'III', 'IV', 'V', 'VI')),
    category_id               INTEGER NOT NULL CHECK (category_id BETWEEN 1 AND 25),
    category_slug             TEXT NOT NULL,
    complexity                INTEGER NOT NULL CHECK (complexity BETWEEN 1 AND 5),
    execution_mode            TEXT NOT NULL CHECK (execution_mode IN ('direct_chat', 'single_cli_agent', 'multi_agent_orchestrator', 'specialized_pipeline', 'web_handoff')),
    triage_source             TEXT NOT NULL DEFAULT 'llm_triage' CHECK (triage_source IN ('llm_triage', 'heuristic_fallback', 'manual_override')),
    triage_latency_ms         INTEGER NOT NULL DEFAULT 0,
    provider_id               TEXT NOT NULL REFERENCES providers(id),
    model_id                  TEXT NOT NULL REFERENCES models(id),
    contour                   TEXT NOT NULL CHECK (contour IN ('direct_api', 'local_runtime', 'cli_agent_bridge', 'web_handoff')),
    cost_tier                 TEXT NOT NULL CHECK (cost_tier IN ('local_free', 'subscription', 'cheap_api', 'flagship_api')),
    proxy_policy_applied      TEXT NOT NULL CHECK (proxy_policy_applied IN ('DIRECT', 'STATIC_PINNED_PROXY', 'PROXY_POOL')),
    egress_country            TEXT,
    activated_skills_json     TEXT NOT NULL DEFAULT '[]',
    obsidian_chunks_count     INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd        REAL NOT NULL DEFAULT 0.0,
    estimated_cost_rub        REAL NOT NULL DEFAULT 0.0,
    decision_reason           TEXT NOT NULL,
    escalation_targets_json   TEXT NOT NULL DEFAULT '[]',
    escalated_from_receipt_id TEXT REFERENCES routing_receipts(id) ON DELETE SET NULL,
    translation_applied       INTEGER NOT NULL DEFAULT 0 CHECK (translation_applied IN (0, 1)),
    translation_engine        TEXT,
    translation_provider      TEXT,
    translation_direction     TEXT,
    translation_tokens_saved  INTEGER NOT NULL DEFAULT 0,
    translation_round_trip    INTEGER NOT NULL DEFAULT 0 CHECK (translation_round_trip IN (0, 1)),
    translation_skipped_reason TEXT,
    dlp_redacted_count        INTEGER NOT NULL DEFAULT 0 CHECK (dlp_redacted_count >= 0),
    transport_used            TEXT NOT NULL DEFAULT 'api' CHECK (transport_used IN ('api', 'web_extension', 'web_playwright')),
    arbiter_reason            TEXT,
    created_at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 8. Мультиагентный Оркестратор кода (DAG, Tasks, Git Worktrees)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS orchestrator_runs (
    id                       TEXT PRIMARY KEY,
    project_id               TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    conversation_id          TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    planner_model_id         TEXT NOT NULL REFERENCES models(id),
    base_branch              TEXT NOT NULL,
    base_commit              TEXT NOT NULL,
    rollback_tag             TEXT NOT NULL,
    status                   TEXT NOT NULL DEFAULT 'PLANNING'
                             CHECK (status IN ('PLANNING', 'AWAITING_PLAN_APPROVAL', 'CONTRACT_FREEZING', 'EXECUTING', 'VERIFYING', 'AWAITING_MERGE_APPROVAL', 'MERGING', 'COMPLETED', 'FAILED', 'ROLLED_BACK', 'CANCELLED')),
    dag_plan_json            TEXT NOT NULL,
    summary_report_md        TEXT,
    total_cost_usd           REAL NOT NULL DEFAULT 0.0,
    orchestration_mode       TEXT NOT NULL DEFAULT 'strict_three_tier',
    max_review_cycles        INTEGER NOT NULL DEFAULT 4,
    budget_limit_usd         REAL NOT NULL DEFAULT 5.0,
    is_self_repo             INTEGER NOT NULL DEFAULT 0 CHECK (is_self_repo IN (0, 1)),
    risk_level               TEXT NOT NULL DEFAULT 'NORMAL' CHECK (risk_level IN ('NORMAL', 'HIGH_RISK')),
    immutable_core_hits_json TEXT NOT NULL DEFAULT '[]',
    created_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    completed_at             TEXT
);

CREATE TABLE IF NOT EXISTS dag_tasks (
    id                         TEXT PRIMARY KEY,
    run_id                     TEXT NOT NULL REFERENCES orchestrator_runs(id) ON DELETE CASCADE,
    task_key                   TEXT NOT NULL,
    title                      TEXT NOT NULL,
    description                TEXT NOT NULL,
    depends_on_json            TEXT NOT NULL DEFAULT '[]',
    assigned_provider_id       TEXT NOT NULL REFERENCES providers(id),
    assigned_model_id          TEXT REFERENCES models(id),
    allowed_paths_json         TEXT NOT NULL,
    forbidden_paths_json       TEXT NOT NULL DEFAULT '[]',
    verification_commands_json TEXT NOT NULL DEFAULT '[]',
    status                     TEXT NOT NULL DEFAULT 'PENDING'
                               CHECK (status IN ('PENDING', 'BLOCKED', 'WORKTREE_READY', 'RUNNING', 'VERIFYING', 'SELF_HEALING', 'COMPLETED', 'FAILED', 'ESCALATED', 'SKIPPED')),
    attempt_count              INTEGER NOT NULL DEFAULT 0,
    max_attempts               INTEGER NOT NULL DEFAULT 3,
    tier_role                  TEXT NOT NULL DEFAULT 'coder',
    tier_label                 TEXT NOT NULL DEFAULT 'Кодер · Eco',
    review_cycle               INTEGER NOT NULL DEFAULT 0,
    max_review_cycles          INTEGER NOT NULL DEFAULT 4,
    reviewer_verdict           TEXT,
    review_history_json        TEXT NOT NULL DEFAULT '[]',
    last_stderr                TEXT,
    report_path                TEXT,
    exit_code                  INTEGER,
    started_at                 TEXT,
    completed_at               TEXT,
    UNIQUE (run_id, task_key)
);

CREATE TABLE IF NOT EXISTS worktrees (
    id              TEXT PRIMARY KEY,
    run_id          TEXT NOT NULL REFERENCES orchestrator_runs(id) ON DELETE CASCADE,
    dag_task_id     TEXT NOT NULL REFERENCES dag_tasks(id) ON DELETE CASCADE,
    branch_name     TEXT NOT NULL,
    worktree_path   TEXT NOT NULL UNIQUE,
    base_commit     TEXT NOT NULL,
    head_commit     TEXT,
    status          TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'MERGED', 'PRUNED', 'PENDING_CLEANUP', 'FAILED')),
    pending_cleanup INTEGER NOT NULL DEFAULT 0 CHECK (pending_cleanup IN (0, 1)),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    removed_at      TEXT
);

-- -----------------------------------------------------------------------------
-- 9. Движок мультимодальных пайплайнов и Artifact Store
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id                 TEXT PRIMARY KEY,
    pipeline_id        TEXT NOT NULL,
    project_id         TEXT REFERENCES projects(id) ON DELETE SET NULL,
    conversation_id    TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    status             TEXT NOT NULL DEFAULT 'PENDING'
                       CHECK (status IN ('PENDING', 'RUNNING', 'AWAITING_HANDOFF', 'QUALITY_GATE_FAILED', 'COMPLETED', 'FAILED', 'CANCELLED')),
    current_stage      TEXT,
    inputs_json        TEXT NOT NULL DEFAULT '{}',
    stage_outputs_json TEXT NOT NULL DEFAULT '{}',
    error_message      TEXT,
    total_cost_usd     REAL NOT NULL DEFAULT 0.0,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    completed_at       TEXT
);

CREATE TABLE IF NOT EXISTS pipeline_artifacts (
    id               TEXT PRIMARY KEY,
    pipeline_run_id  TEXT REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    project_id       TEXT REFERENCES projects(id) ON DELETE SET NULL,
    artifact_type    TEXT NOT NULL CHECK (artifact_type IN ('markdown', 'html', 'audio', 'image', 'video', '3d_model', 'pdf', 'pptx', 'json', 'stems_bundle')),
    mime_type        TEXT NOT NULL,
    file_path        TEXT NOT NULL,
    size_bytes       INTEGER NOT NULL DEFAULT 0,
    sha256           TEXT NOT NULL,
    pinned           INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    metadata_json    TEXT NOT NULL DEFAULT '{}',
    expires_at       TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 10. Browser Smart-Handoff (Контур D: Pairing & Sessions)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS handoff_clients (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    pinned_extension_id TEXT NOT NULL UNIQUE,
    secret_hash         TEXT NOT NULL,
    is_revoked          INTEGER NOT NULL DEFAULT 0 CHECK (is_revoked IN (0, 1)),
    last_seen_at        TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS handoff_sessions (
    id                 TEXT PRIMARY KEY,
    client_id          TEXT REFERENCES handoff_clients(id) ON DELETE SET NULL,
    conversation_id    TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    pipeline_run_id    TEXT REFERENCES pipeline_runs(id) ON DELETE SET NULL,
    target_site        TEXT NOT NULL CHECK (target_site IN ('claude_free', 'gamma', 'alice_ai', 'suno')),
    target_url         TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'CREATED'
                       CHECK (status IN ('CREATED', 'DISPATCHED', 'INJECTED', 'AWAITING_USER_ACTION', 'CAPTURED', 'COMPLETED', 'EXPIRED', 'CANCELLED', 'FAILED')),
    payload_json       TEXT NOT NULL DEFAULT '{}',
    result_json        TEXT NOT NULL DEFAULT '{}',
    fallback_clipboard INTEGER NOT NULL DEFAULT 0 CHECK (fallback_clipboard IN (0, 1)),
    expires_at         TEXT NOT NULL,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    completed_at       TEXT
);

-- -----------------------------------------------------------------------------
-- 11. Долговременная память: Obsidian Vault + FTS5 + sqlite-vec
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS obsidian_notes (
    id                  TEXT PRIMARY KEY,
    vault_path          TEXT NOT NULL,
    rel_path            TEXT NOT NULL,
    title               TEXT NOT NULL,
    frontmatter_json    TEXT NOT NULL DEFAULT '{}',
    tags_json           TEXT NOT NULL DEFAULT '[]',
    outgoing_links_json TEXT NOT NULL DEFAULT '[]',
    content_hash        TEXT NOT NULL,
    word_count          INTEGER NOT NULL DEFAULT 0,
    sync_status         TEXT NOT NULL DEFAULT 'IDLE' CHECK (sync_status IN ('IDLE', 'SCANNING', 'EMBEDDING', 'ERROR')),
    last_indexed_at     TEXT,
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (vault_path, rel_path)
);

CREATE TABLE IF NOT EXISTS obsidian_chunks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT, -- синхронизируется с rowid в FTS5 и vec0
    note_id       TEXT NOT NULL REFERENCES obsidian_notes(id) ON DELETE CASCADE,
    chunk_index   INTEGER NOT NULL,
    heading_path  TEXT NOT NULL DEFAULT '',
    content       TEXT NOT NULL,
    token_count   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (note_id, chunk_index)
);

-- Полнотекстовый индекс BM25 (FTS5) поверх obsidian_chunks
CREATE VIRTUAL TABLE IF NOT EXISTS obsidian_chunks_fts USING fts5(
    heading_path,
    content,
    content='obsidian_chunks',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 1'
);

CREATE TRIGGER IF NOT EXISTS trg_obsidian_chunks_ai AFTER INSERT ON obsidian_chunks BEGIN
    INSERT INTO obsidian_chunks_fts(rowid, heading_path, content)
    VALUES (new.id, new.heading_path, new.content);
END;

CREATE TRIGGER IF NOT EXISTS trg_obsidian_chunks_ad AFTER DELETE ON obsidian_chunks BEGIN
    INSERT INTO obsidian_chunks_fts(obsidian_chunks_fts, rowid, heading_path, content)
    VALUES ('delete', old.id, old.heading_path, old.content);
END;

CREATE TRIGGER IF NOT EXISTS trg_obsidian_chunks_au AFTER UPDATE ON obsidian_chunks BEGIN
    INSERT INTO obsidian_chunks_fts(obsidian_chunks_fts, rowid, heading_path, content)
    VALUES ('delete', old.id, old.heading_path, old.content);
    INSERT INTO obsidian_chunks_fts(rowid, heading_path, content)
    VALUES (new.id, new.heading_path, new.content);
END;

-- Векторный индекс sqlite-vec (требует загруженного расширения sqlite-vec; размерность 1024 под bge-m3)
CREATE VIRTUAL TABLE IF NOT EXISTS obsidian_chunks_vec USING vec0(
    chunk_id INTEGER PRIMARY KEY,
    embedding float[1024]
);

-- -----------------------------------------------------------------------------
-- 12. Скиллы (.agents/skills/) и MCP-серверы
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS skills (
    id                   TEXT PRIMARY KEY,
    name                 TEXT NOT NULL UNIQUE,
    description          TEXT NOT NULL,
    version              TEXT NOT NULL,
    file_path            TEXT NOT NULL UNIQUE,
    categories_json      TEXT NOT NULL DEFAULT '[]',
    triggers_json        TEXT NOT NULL DEFAULT '[]',
    is_meta_skill        INTEGER NOT NULL DEFAULT 0 CHECK (is_meta_skill IN (0, 1)),
    composed_skills_json TEXT NOT NULL DEFAULT '[]',
    content_hash         TEXT NOT NULL,
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,
    direction           TEXT NOT NULL CHECK (direction IN ('client', 'local_server')),
    transport           TEXT NOT NULL CHECK (transport IN ('stdio', 'http', 'streamable_http', 'sse')),
    command_or_url      TEXT NOT NULL,
    args_json           TEXT NOT NULL DEFAULT '[]',
    env_refs_json       TEXT NOT NULL DEFAULT '{}',
    headers_refs_json   TEXT NOT NULL DEFAULT '{}',
    mutating_tools_json TEXT NOT NULL DEFAULT '[]',
    enabled             INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    health_status       TEXT NOT NULL DEFAULT 'DISCONNECTED' CHECK (health_status IN ('CONNECTED', 'DISCONNECTED', 'ERROR')),
    last_connected_at   TEXT,
    last_error          TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS mcp_tools (
    id                  TEXT PRIMARY KEY,
    server_id           TEXT NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    tool_name           TEXT NOT NULL,
    description         TEXT NOT NULL DEFAULT '',
    input_schema_json   TEXT NOT NULL DEFAULT '{}',
    enabled             INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    require_approval    INTEGER NOT NULL DEFAULT 0 CHECK (require_approval IN (0, 1)),
    is_mutating         INTEGER NOT NULL DEFAULT 0 CHECK (is_mutating IN (0, 1)),
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (server_id, tool_name)
);

-- -----------------------------------------------------------------------------
-- 13. Биллинг, LLMOps-журнал и HITL-подтверждения
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usage_ledger (
    id                          TEXT PRIMARY KEY,
    provider_id                 TEXT NOT NULL REFERENCES providers(id),
    model_id                    TEXT NOT NULL REFERENCES models(id),
    receipt_id                  TEXT REFERENCES routing_receipts(id) ON DELETE SET NULL,
    orchestrator_run_id         TEXT REFERENCES orchestrator_runs(id) ON DELETE SET NULL,
    pipeline_run_id             TEXT REFERENCES pipeline_runs(id) ON DELETE SET NULL,
    conversation_id             TEXT,
    conversation_title_snapshot TEXT NOT NULL DEFAULT '',
    project_id                  TEXT,
    project_name_snapshot       TEXT NOT NULL DEFAULT '',
    category_id                 INTEGER NOT NULL CHECK (category_id BETWEEN 1 AND 25),
    quota_mode                  TEXT NOT NULL CHECK (quota_mode IN ('exact_api', 'heuristic_window', 'unlimited_local')),
    prompt_tokens               INTEGER NOT NULL DEFAULT 0,
    completion_tokens           INTEGER NOT NULL DEFAULT 0,
    reasoning_tokens            INTEGER NOT NULL DEFAULT 0,
    total_tokens                INTEGER NOT NULL DEFAULT 0,
    media_units                 REAL NOT NULL DEFAULT 0.0,
    original_currency           TEXT NOT NULL CHECK (original_currency IN ('USD', 'RUB', 'NONE')),
    original_cost               REAL NOT NULL DEFAULT 0.0,
    fx_usd_rub                  REAL NOT NULL DEFAULT 100.0,
    cost_usd                    REAL NOT NULL DEFAULT 0.0,
    cost_rub                    REAL NOT NULL DEFAULT 0.0,
    latency_ms                  INTEGER NOT NULL DEFAULT 0,
    escalated                   INTEGER NOT NULL DEFAULT 0 CHECK (escalated IN (0, 1)),
    key_slot                    TEXT,
    created_at                  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS provider_limit_profiles (
    provider_id      TEXT PRIMARY KEY REFERENCES providers(id) ON DELETE CASCADE,
    limit_5h_tokens  INTEGER NOT NULL DEFAULT 0 CHECK (limit_5h_tokens >= 0),
    limit_7d_tokens  INTEGER NOT NULL DEFAULT 0 CHECK (limit_7d_tokens >= 0),
    limit_30d_tokens INTEGER NOT NULL DEFAULT 0 CHECK (limit_30d_tokens >= 0),
    rpm_limit        INTEGER NOT NULL DEFAULT 0 CHECK (rpm_limit >= 0),
    rpd_requests     INTEGER NOT NULL DEFAULT 0 CHECK (rpd_requests >= 0),
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approval_requests (
    id                  TEXT PRIMARY KEY,
    approval_type       TEXT NOT NULL CHECK (approval_type IN ('DAG_PLAN', 'GUARDRAIL_COMMAND', 'MERGE_WORKTREE', 'ESCALATION_OVERRIDE', 'HANDOFF_SUBMIT')),
    status              TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED')),
    orchestrator_run_id TEXT REFERENCES orchestrator_runs(id) ON DELETE CASCADE,
    dag_task_id         TEXT REFERENCES dag_tasks(id) ON DELETE CASCADE,
    handoff_session_id  TEXT REFERENCES handoff_sessions(id) ON DELETE CASCADE,
    mcp_server_id       TEXT REFERENCES mcp_servers(id) ON DELETE CASCADE,
    title               TEXT NOT NULL,
    description         TEXT NOT NULL,
    payload_json        TEXT NOT NULL DEFAULT '{}',
    decision_note       TEXT,
    expires_at          TEXT,
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    resolved_at         TEXT
);

-- -----------------------------------------------------------------------------
-- 14. Неизменяемый журнал аудита (Append-Only + Hash Chain)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    id          TEXT PRIMARY KEY,
    seq_no      INTEGER NOT NULL UNIQUE,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    event_type  TEXT NOT NULL,
    actor       TEXT NOT NULL,
    severity    TEXT NOT NULL CHECK (severity IN ('INFO', 'WARN', 'SECURITY_BLOCK', 'ERROR')),
    target_type TEXT,
    target_id   TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}', -- Строго после SecretRedactor
    prev_hash   TEXT NOT NULL,
    entry_hash  TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
BEFORE UPDATE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is strictly append-only: UPDATE is forbidden');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
BEFORE DELETE ON audit_logs
BEGIN
    SELECT RAISE(ABORT, 'audit_logs is strictly append-only: DELETE is forbidden');
END;

-- -----------------------------------------------------------------------------
-- 15. Профиль владельца и доверенные устройства туннеля (Этап 5B)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_profile (
    id                    TEXT PRIMARY KEY CHECK (id = 'owner'),
    display_name          TEXT NOT NULL DEFAULT 'Пользователь',
    avatar_initials       TEXT NOT NULL DEFAULT 'OH',
    node_name             TEXT NOT NULL DEFAULT 'Домашний ПК',
    remote_access_enabled INTEGER NOT NULL DEFAULT 0 CHECK (remote_access_enabled IN (0, 1)),
    updated_at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS paired_devices (
    id           TEXT PRIMARY KEY,
    device_name  TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE, -- Строго SHA-256 hex от device_token (секрет не хранится в БД)
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_seen_at TEXT,
    last_ip      TEXT,
    revoked_at   TEXT
);

-- -----------------------------------------------------------------------------
-- 16. Динамический каталог 500+ моделей и Multi-Key Pool (Этап 6A)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS discovered_models (
    id               TEXT PRIMARY KEY, -- <provider_id>/<model_slug>
    provider_id      TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model_slug       TEXT NOT NULL,
    display_name     TEXT NOT NULL,
    tier             TEXT NOT NULL CHECK (tier IN ('local_free', 'cheap_api', 'balanced', 'flagship_api')),
    is_free          INTEGER NOT NULL DEFAULT 0 CHECK (is_free IN (0, 1)),
    context_length   INTEGER NOT NULL DEFAULT 128000,
    supports_tools   INTEGER NOT NULL DEFAULT 0 CHECK (supports_tools IN (0, 1)),
    supports_vision  INTEGER NOT NULL DEFAULT 0 CHECK (supports_vision IN (0, 1)),
    origin_country   TEXT NOT NULL DEFAULT 'US' CHECK (origin_country IN ('US', 'CN', 'EU', 'RU', 'LOCAL')),
    avg_ttft_ms      REAL NOT NULL DEFAULT 0.0,
    health_score     REAL NOT NULL DEFAULT 1.0 CHECK (health_score >= 0.0 AND health_score <= 1.0),
    quality_rank     INTEGER NOT NULL DEFAULT 50,
    is_dynamic       INTEGER NOT NULL DEFAULT 0 CHECK (is_dynamic IN (0, 1)),
    last_seen_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    enabled          INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    UNIQUE (provider_id, model_slug)
);

CREATE TABLE IF NOT EXISTS provider_key_pool (
    id                 TEXT PRIMARY KEY, -- pk:<provider_id>:<key_slot>
    provider_id        TEXT NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    key_slot           TEXT NOT NULL, -- 'key_1', 'key_2', ...
    slot_index         INTEGER NOT NULL CHECK (slot_index >= 1),
    secret_ref         TEXT NOT NULL, -- keyring://OmniAIHub/provider:<provider_id>:<key_slot>
    state              TEXT NOT NULL DEFAULT 'CLOSED' CHECK (state IN ('CLOSED', 'OPEN', 'HALF_OPEN')),
    failure_count      INTEGER NOT NULL DEFAULT 0,
    last_error_code    TEXT,
    last_error_message TEXT,
    cooldown_until     TEXT,
    last_used_at       TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (provider_id, key_slot)
);

-- -----------------------------------------------------------------------------
-- 17. Гибридный Web-Chat Bridge: Site Adapters & Arbiter (Этап 6B)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS web_bridge_settings (
    id                             TEXT PRIMARY KEY CHECK (id = 'default'),
    arbiter_policy                 TEXT NOT NULL DEFAULT 'auto' CHECK (arbiter_policy IN ('auto', 'prefer_extension', 'prefer_playwright', 'api_only')),
    playwright_enabled             INTEGER NOT NULL DEFAULT 0 CHECK (playwright_enabled IN (0, 1)),
    playwright_headless            INTEGER NOT NULL DEFAULT 0 CHECK (playwright_headless IN (0, 1)),
    playwright_user_data_dir       TEXT NOT NULL DEFAULT '',
    playwright_cdp_url             TEXT,
    playwright_max_concurrent_tabs INTEGER NOT NULL DEFAULT 2 CHECK (playwright_max_concurrent_tabs BETWEEN 1 AND 8),
    updated_at                     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS web_bridge_adapters (
    id                   TEXT PRIMARY KEY,
    is_builtin           INTEGER NOT NULL DEFAULT 1 CHECK (is_builtin IN (0, 1)),
    enabled              INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    recipe_json          TEXT NOT NULL,
    cooldown_until       TEXT,
    last_error_code      TEXT,
    last_error_message   TEXT,
    requests_window_json TEXT NOT NULL DEFAULT '[]',
    last_request_at      TEXT,
    last_transport       TEXT,
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

-- -----------------------------------------------------------------------------
-- 18. OpenAI-совместимый API-шлюз: внешние ключи sk-omni-* (Этап 7A)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gateway_api_keys (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    key_prefix       TEXT NOT NULL,
    key_hash         TEXT NOT NULL UNIQUE, -- строго SHA-256 hex (сырой ключ никогда не хранится)
    default_profile  TEXT NOT NULL DEFAULT 'balanced'
                     CHECK (default_profile IN ('auto', 'eco', 'max', 'code', 'balanced', 'eco_first', 'quality_first', 'local_only')),
    rpm_limit        INTEGER NOT NULL DEFAULT 60 CHECK (rpm_limit >= 0 AND rpm_limit <= 10000),
    allow_web_bridge INTEGER NOT NULL DEFAULT 0 CHECK (allow_web_bridge IN (0, 1)),
    total_requests   INTEGER NOT NULL DEFAULT 0,
    total_tokens     INTEGER NOT NULL DEFAULT 0,
    last_used_at     TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    revoked_at       TEXT
);

-- -----------------------------------------------------------------------------
-- 19. Производительные индексы
-- -----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_gateway_api_keys_hash ON gateway_api_keys(key_hash, revoked_at);
CREATE INDEX IF NOT EXISTS idx_web_bridge_adapters_enabled ON web_bridge_adapters(enabled, is_builtin);
CREATE INDEX IF NOT EXISTS idx_discovered_models_filter ON discovered_models(provider_id, is_free, tier, enabled);
CREATE INDEX IF NOT EXISTS idx_provider_key_pool_prov ON provider_key_pool(provider_id, slot_index);
CREATE INDEX IF NOT EXISTS idx_usage_ledger_prov_key ON usage_ledger(provider_id, key_slot, created_at);
CREATE INDEX IF NOT EXISTS idx_paired_devices_hash ON paired_devices(token_hash, revoked_at);
CREATE INDEX IF NOT EXISTS idx_models_provider_tier ON models(provider_id, cost_tier, enabled);
CREATE INDEX IF NOT EXISTS idx_messages_conv_created ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_receipts_cat_created ON routing_receipts(category_id, created_at);
CREATE INDEX IF NOT EXISTS idx_dag_tasks_run_status ON dag_tasks(run_id, status);
CREATE INDEX IF NOT EXISTS idx_worktrees_cleanup ON worktrees(pending_cleanup, status);
CREATE INDEX IF NOT EXISTS idx_artifacts_run_pinned ON pipeline_artifacts(pipeline_run_id, pinned);
CREATE INDEX IF NOT EXISTS idx_handoff_status_exp ON handoff_sessions(status, expires_at);
CREATE INDEX IF NOT EXISTS idx_obsidian_chunks_note ON obsidian_chunks(note_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_usage_ledger_created ON usage_ledger(created_at, provider_id, category_id);
CREATE INDEX IF NOT EXISTS idx_usage_ledger_conv ON usage_ledger(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_usage_ledger_proj ON usage_ledger(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approval_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_logs_seq ON audit_logs(seq_no);
CREATE INDEX IF NOT EXISTS idx_mcp_tools_server_enabled ON mcp_tools(server_id, enabled);
